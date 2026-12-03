// File: mqtt-plugin/src/main/java/vn/hust/plugin/AiHandler.java
package vn.hust.plugin;

import com.google.gson.Gson;
import net.kyori.adventure.key.Key;
import net.kyori.adventure.sound.Sound;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.minimessage.MiniMessage;
import net.kyori.adventure.text.format.NamedTextColor;
import org.bukkit.Bukkit;
import org.bukkit.entity.Player;
import org.bukkit.plugin.IllegalPluginAccessException;
import org.bukkit.plugin.Plugin;

import java.util.Objects;
import java.util.UUID;
import java.util.logging.Logger;

/**
 * Luồng trợ lý ảo (Google Gemini) theo mô hình request/reply qua MQTT — cùng cơ chế với {@code /hocphan}.
 *
 * <pre>
 *  /hoidap Học phí kỳ này? ─► track(reqId) ─► publish minecraft/hust/v1/ai/req ─► ai_worker.py gọi Gemini
 *                             └─ hẹn giờ 15s                                              │
 *  người chơi ◄─ runTask ◄─ ghép reqId ◄─ handle() ◄─ minecraft/hust/v1/ai/res/{serverId} ◄┘
 * </pre>
 *
 * <p>Câu trả lời đến từ mô hình ngôn ngữ nên được coi là dữ liệu KHÔNG tin cậy: thẻ MiniMessage trong đó bị
 * escape (hiện nguyên dạng chữ) để mô hình không thể chèn click/hover hay màu mè vào khung chat.</p>
 */
public final class AiHandler implements MqttHandler {

    public static final String REQUEST_TOPIC = "minecraft/hust/v1/ai/req";
    public static final String RESPONSE_TOPIC_FILTER = "minecraft/hust/v1/ai/res/+";
    public static final int QOS = 1;
    public static final long TIMEOUT_SECONDS = 15;

    /** Tiền tố dùng chung cho mọi thông báo của tính năng này. */
    static final String PREFIX_MARKUP = "<gradient:#42A5F5:#AB47BC><bold>[HUST AI]</bold></gradient> ";
    private static final int MAX_ANSWER_LENGTH = 600;          // worker đã cắt 400; đây là chặn phòng thủ
    private static final int MAX_PAYLOAD_BYTES = 32 * 1024;
    private static final int PAYLOAD_PREVIEW_LENGTH = 200;
    private static final MiniMessage MINI_MESSAGE = MiniMessage.miniMessage();
    private static final Sound SOUND_ANSWER =
            Sound.sound(Key.key("entity.experience_orb.pickup"), Sound.Source.MASTER, 0.7f, 1.2f);
    private static final Sound SOUND_ERROR =
            Sound.sound(Key.key("block.note_block.bass"), Sound.Source.MASTER, 0.6f, 0.8f);

    private final Plugin plugin;
    private final Logger logger;
    private final Gson gson = new Gson(); // Gson thread-safe, dùng lại một instance
    private final PendingRequests pendingRequests;

    public AiHandler(Plugin plugin) {
        this.plugin = Objects.requireNonNull(plugin, "plugin");
        this.logger = plugin.getLogger();
        this.pendingRequests = new PendingRequests(plugin, TIMEOUT_SECONDS, this::expire);
    }

    @Override
    public String topicFilter() {
        return RESPONSE_TOPIC_FILTER;
    }

    @Override
    public int qos() {
        return QOS;
    }

    // ------------------------------------------------------------------
    // Phía gửi yêu cầu (main thread, gọi từ AiCommand)
    // ------------------------------------------------------------------

    /** Ghi nhận yêu cầu và hẹn giờ timeout. Phải gọi TRƯỚC khi publish. Chỉ gọi trên main thread. */
    public void track(String reqId, UUID playerUuid) {
        pendingRequests.track(reqId, playerUuid);
    }

    /** Hủy yêu cầu chưa gửi được (publish thất bại). */
    public void cancel(String reqId) {
        pendingRequests.cancel(reqId);
    }

    /** Người chơi còn câu hỏi chưa có trả lời? Dùng để chặn spam lệnh. */
    public boolean hasPending(UUID playerUuid) {
        return pendingRequests.hasPending(playerUuid);
    }

    private void expire(String reqId, UUID playerUuid) {
        Player player = Bukkit.getPlayer(playerUuid);
        logger.warning("[AI] reqId=" + reqId + " không có phản hồi sau " + TIMEOUT_SECONDS
                + " giây (" + (player == null ? playerUuid : player.getName()) + ")");
        sendError(player, "Trợ lý ảo không trả lời sau " + TIMEOUT_SECONDS
                + " giây. Worker AI có thể chưa chạy, hãy thử lại sau.");
    }

    // ------------------------------------------------------------------
    // Phía nhận phản hồi (thread MQTT của Paho)
    // ------------------------------------------------------------------

    @Override
    public void handle(Message message) {
        if (message.payload().length == 0) {
            return;
        }
        if (message.retained()) {
            logger.warning("[AI] Bỏ qua bản tin retained trên '" + message.topic()
                    + "' (phản hồi phải publish với retain=false)");
            return;
        }
        if (message.payload().length > MAX_PAYLOAD_BYTES) {
            logger.warning("[AI] Payload quá lớn (" + message.payload().length + " byte) -> bỏ qua");
            return;
        }
        String json = message.payloadAsString();
        Models.AiResponse response = parse(json);
        if (response == null) {
            return;
        }
        UUID playerUuid = pendingRequests.claim(response.reqId());
        if (playerUuid == null) {
            // Đến sau timeout, bản giao lặp của QoS 1, hoặc phản hồi của server khác
            logger.fine(() -> "[AI] Bỏ qua phản hồi không còn chờ, reqId=" + response.reqId());
            return;
        }

        Models.AiAnswer answer = response.data();
        if (!response.success() || answer == null || !answer.isValid()) {
            String error = response.errorMessage().isEmpty() ? "Trợ lý ảo không trả lời được." : response.errorMessage();
            runOnMainThread(() -> sendError(Bukkit.getPlayer(playerUuid), error));
            return;
        }
        // Dựng sẵn Component trên thread MQTT (Component bất biến nên an toàn khi chuyển thread)
        Component chat = render(answer.answer());
        runOnMainThread(() -> deliver(response.reqId(), playerUuid, chat));
    }

    /**
     * Chỉ tiền tố mới đi qua MiniMessage; câu trả lời của mô hình được dựng thẳng thành {@link Component} nên
     * mọi thẻ mà mô hình lỡ sinh ra (hoặc bị chèn qua câu hỏi) chỉ hiện thành chữ.
     *
     * <p>Không dùng {@code escapeTags} rồi ghép chuỗi: hàm đó chỉ escape tên thẻ chứ không escape dấu {@code \},
     * nên câu trả lời kết thúc bằng {@code \} (ví dụ đường dẫn {@code C:\Users\}) sẽ nuốt mất thẻ đóng
     * {@code </white>} của chính plugin và in thẻ đó ra cho người chơi.</p>
     */
    static Component render(String answer) {
        String safe = Models.shorten(Models.clean(answer), MAX_ANSWER_LENGTH);
        return MINI_MESSAGE.deserialize(PREFIX_MARKUP).append(Component.text(safe, NamedTextColor.WHITE));
    }

    private void runOnMainThread(Runnable task) {
        if (!plugin.isEnabled()) {
            return;
        }
        try {
            Bukkit.getScheduler().runTask(plugin, task);
        } catch (IllegalPluginAccessException e) {
            // Plugin vừa bị tắt giữa chừng -> bỏ qua phản hồi
        }
    }

    // ------------------------------------------------------------------
    // Main thread: gửi cho đúng người chơi đã hỏi
    // ------------------------------------------------------------------

    private void deliver(String reqId, UUID playerUuid, Component chat) {
        Player player = Bukkit.getPlayer(playerUuid);
        if (player == null) {
            logger.info("[AI] reqId=" + reqId + ": người chơi đã thoát, bỏ qua câu trả lời");
            return;
        }
        player.sendMessage(chat);
        player.playSound(SOUND_ANSWER, Sound.Emitter.self());
        logger.info("[AI] reqId=" + reqId + " -> đã trả lời " + player.getName());
    }

    private void sendError(Player player, String message) {
        if (player == null) {
            return;
        }
        player.sendMessage(MINI_MESSAGE.deserialize(PREFIX_MARKUP)
                .append(Component.text("✖ " + Models.shorten(Models.clean(message), 200), NamedTextColor.RED)));
        player.playSound(SOUND_ERROR, Sound.Emitter.self());
    }

    private Models.AiResponse parse(String json) {
        try {
            Models.AiResponse response = gson.fromJson(json, Models.AiResponse.class);
            if (response == null || response.reqId().isEmpty()) {
                logger.warning("[AI] Phản hồi thiếu 'reqId' -> bỏ qua. Payload: " + preview(json));
                return null;
            }
            return response;
        } catch (RuntimeException e) {
            logger.warning("[AI] JSON không hợp lệ (" + e.getMessage() + "). Payload: " + preview(json));
            return null;
        }
    }

    private static String preview(String text) {
        String singleLine = text.replace('\n', ' ').replace('\r', ' ');
        return singleLine.length() <= PAYLOAD_PREVIEW_LENGTH
                ? singleLine
                : singleLine.substring(0, PAYLOAD_PREVIEW_LENGTH) + "...";
    }
}

// File: mqtt-plugin/src/main/java/vn/hust/plugin/HallOfFameHandler.java
package vn.hust.plugin;

import com.google.gson.Gson;
import net.kyori.adventure.key.Key;
import net.kyori.adventure.sound.Sound;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.format.NamedTextColor;
import org.bukkit.Bukkit;
import org.bukkit.entity.Player;
import org.bukkit.inventory.ItemStack;
import org.bukkit.plugin.IllegalPluginAccessException;
import org.bukkit.plugin.Plugin;

import java.util.Base64;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;
import java.util.logging.Logger;

/**
 * Luồng "Con đường danh dự" theo mô hình request/reply qua MQTT.
 *
 * <pre>
 *  /vinhdanh 20235686 ─► track(reqId) ─► publish minecraft/hust/v1/halloffame/req ─► Worker tải ảnh, dither 128x128
 *                        └─ hẹn giờ 15s                                                    │
 *  người chơi ◄─ runTask ◄─ ghép reqId ◄─ handle() ◄─ minecraft/hust/v1/halloffame/res/{serverId} ◄───┘
 * </pre>
 *
 * <p>Thread MQTT chỉ giải mã Base64 và kiểm tra dữ liệu; việc tạo bản đồ, vẽ ảnh và đưa vật phẩm vào túi đồ
 * chạy trên main thread. Xem {@link PendingRequests} về cách chống trùng giữa phản hồi và timeout.</p>
 */
public final class HallOfFameHandler implements MqttHandler {

    public static final String REQUEST_TOPIC = "minecraft/hust/v1/halloffame/req";
    public static final String RESPONSE_TOPIC_FILTER = "minecraft/hust/v1/halloffame/res/+";
    public static final int QOS = 1;
    public static final long TIMEOUT_SECONDS = 15;

    /** Bản đồ Minecraft luôn là 128x128 chỉ số màu. */
    static final int MAP_SIZE = 128;
    static final int MAP_BYTES = MAP_SIZE * MAP_SIZE;

    static final Component PREFIX = Component.text("[Vinh danh] ", NamedTextColor.GOLD);
    private static final int MAX_PAYLOAD_BYTES = 128 * 1024;   // ảnh hợp lệ chỉ ~21,9 KB Base64
    private static final int PAYLOAD_PREVIEW_LENGTH = 200;
    private static final Sound SOUND_SUCCESS =
            Sound.sound(Key.key("entity.player.levelup"), Sound.Source.MASTER, 0.6f, 1.4f);
    private static final Sound SOUND_ERROR =
            Sound.sound(Key.key("block.note_block.bass"), Sound.Source.MASTER, 0.6f, 0.8f);

    private final Plugin plugin;
    private final Logger logger;
    private final HallOfFameMaps maps;
    private final Gson gson = new Gson(); // Gson thread-safe, dùng lại một instance
    private final PendingRequests pendingRequests;

    public HallOfFameHandler(Plugin plugin, HallOfFameMaps maps) {
        this.plugin = Objects.requireNonNull(plugin, "plugin");
        this.logger = plugin.getLogger();
        this.maps = Objects.requireNonNull(maps, "maps");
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
    // Phía gửi yêu cầu (main thread, gọi từ HallOfFameCommand)
    // ------------------------------------------------------------------

    /** Ghi nhận yêu cầu và hẹn giờ timeout. Phải gọi TRƯỚC khi publish. Chỉ gọi trên main thread. */
    public void track(String reqId, UUID playerUuid) {
        pendingRequests.track(reqId, playerUuid);
    }

    /** Hủy yêu cầu chưa gửi được (publish thất bại). */
    public void cancel(String reqId) {
        pendingRequests.cancel(reqId);
    }

    /** Người chơi còn yêu cầu chưa có kết quả? Dùng để chặn spam lệnh. */
    public boolean hasPending(UUID playerUuid) {
        return pendingRequests.hasPending(playerUuid);
    }

    private void expire(String reqId, UUID playerUuid) {
        Player player = Bukkit.getPlayer(playerUuid);
        logger.warning("[HallOfFame] reqId=" + reqId + " không có phản hồi sau " + TIMEOUT_SECONDS
                + " giây (" + (player == null ? playerUuid : player.getName()) + ")");
        sendError(player, "Không nhận được phản hồi sau " + TIMEOUT_SECONDS
                + " giây. Worker vinh danh có thể chưa chạy, hãy thử lại sau.");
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
            logger.warning("[HallOfFame] Bỏ qua bản tin retained trên '" + message.topic()
                    + "' (phản hồi phải publish với retain=false)");
            return;
        }
        if (message.payload().length > MAX_PAYLOAD_BYTES) {
            // Kiểm tra TRƯỚC khi dựng String: payload khổng lồ có thể ngốn bộ nhớ ngay ở bước giải mã UTF-8
            logger.warning("[HallOfFame] Payload quá lớn (" + message.payload().length + " byte) -> bỏ qua");
            return;
        }
        String json = message.payloadAsString();
        Models.HallOfFameResponse response = parse(json);
        if (response == null) {
            return;
        }
        UUID playerUuid = pendingRequests.claim(response.reqId());
        if (playerUuid == null) {
            // Đến sau timeout, bản giao lặp của QoS 1, hoặc phản hồi của server khác
            logger.fine(() -> "[HallOfFame] Bỏ qua phản hồi không còn chờ, reqId=" + response.reqId());
            return;
        }

        Models.HallOfFameCard card = response.data();
        if (card != null && card.isValid() && !HallOfFameMaps.STUDENT_ID.matcher(card.studentId()).matches()) {
            // Bản đồ là tài nguyên vĩnh viễn: không tạo bản đồ cho mã số lạ (worker lỗi hoặc publisher khác)
            logger.warning("[HallOfFame] Phản hồi có studentId không hợp lệ '" + card.studentId() + "' -> bỏ qua");
            runOnMainThread(() -> sendError(Bukkit.getPlayer(playerUuid), "Dữ liệu sinh viên không hợp lệ."));
            return;
        }
        if (!response.success() || card == null || !card.isValid()) {
            String error = response.errorMessage().isEmpty() ? "Không lấy được ảnh sinh viên." : response.errorMessage();
            runOnMainThread(() -> sendError(Bukkit.getPlayer(playerUuid), error));
            return;
        }
        byte[] pixels = decodePixels(card, response.reqId());
        if (pixels == null) {
            runOnMainThread(() -> sendError(Bukkit.getPlayer(playerUuid), "Dữ liệu ảnh không hợp lệ."));
            return;
        }
        runOnMainThread(() -> giveMap(response.reqId(), playerUuid, card, pixels));
    }

    /** Base64 -> đúng {@link #MAP_BYTES} byte chỉ số màu; sai kích thước thì bỏ (dữ liệu từ bên ngoài). */
    private byte[] decodePixels(Models.HallOfFameCard card, String reqId) {
        try {
            byte[] pixels = Base64.getMimeDecoder().decode(card.imageBase64());
            if (pixels.length != MAP_BYTES) {
                logger.warning("[HallOfFame] reqId=" + reqId + ": ảnh có " + pixels.length + " byte, cần đúng "
                        + MAP_BYTES + " -> bỏ qua");
                return null;
            }
            return pixels;
        } catch (IllegalArgumentException e) {
            logger.warning("[HallOfFame] reqId=" + reqId + ": Base64 không hợp lệ (" + e.getMessage() + ")");
            return null;
        }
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
    // Main thread: tạo bản đồ và trao vật phẩm
    // ------------------------------------------------------------------

    private void giveMap(String reqId, UUID playerUuid, Models.HallOfFameCard card, byte[] pixels) {
        Player player = Bukkit.getPlayer(playerUuid);
        if (player == null) {
            logger.info("[HallOfFame] reqId=" + reqId + ": người chơi đã thoát, bỏ qua kết quả");
            return;
        }
        ItemStack item = maps.createItem(card, pixels, player.getWorld());
        Map<Integer, ItemStack> leftover = player.getInventory().addItem(item);
        for (ItemStack rest : leftover.values()) {
            player.getWorld().dropItemNaturally(player.getLocation(), rest);
        }
        player.sendMessage(PREFIX.append(Component.text("Đã trao bản đồ vinh danh ", NamedTextColor.GRAY))
                .append(Component.text(card.name().isEmpty() ? card.studentId() : card.name(), NamedTextColor.WHITE))
                .append(Component.text(leftover.isEmpty() ? "." : " (túi đồ đầy nên vật phẩm rơi dưới chân bạn).",
                        NamedTextColor.GRAY)));
        player.playSound(SOUND_SUCCESS, Sound.Emitter.self());
        logger.info("[HallOfFame] reqId=" + reqId + " -> đã trao bản đồ " + card.studentId()
                + " cho " + player.getName());
    }

    private void sendError(Player player, String message) {
        if (player == null) {
            return;
        }
        player.sendMessage(PREFIX.append(Component.text("✖ " + message, NamedTextColor.RED)));
        player.playSound(SOUND_ERROR, Sound.Emitter.self());
    }

    private Models.HallOfFameResponse parse(String json) {
        try {
            Models.HallOfFameResponse response = gson.fromJson(json, Models.HallOfFameResponse.class);
            if (response == null || response.reqId().isEmpty()) {
                logger.warning("[HallOfFame] Phản hồi thiếu 'reqId' -> bỏ qua. Payload: " + preview(json));
                return null;
            }
            return response;
        } catch (RuntimeException e) {
            logger.warning("[HallOfFame] JSON không hợp lệ (" + e.getMessage() + "). Payload: " + preview(json));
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

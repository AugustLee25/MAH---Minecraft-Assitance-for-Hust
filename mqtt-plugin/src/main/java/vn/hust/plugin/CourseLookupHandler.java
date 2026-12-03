// File: mqtt-plugin/src/main/java/vn/hust/plugin/CourseLookupHandler.java
package vn.hust.plugin;

import com.google.gson.Gson;
import net.kyori.adventure.sound.Sound;
import org.bukkit.Bukkit;
import org.bukkit.entity.Player;
import org.bukkit.plugin.IllegalPluginAccessException;
import org.bukkit.plugin.Plugin;

import java.util.Objects;
import java.util.UUID;
import java.util.logging.Logger;

/**
 * Luồng tra cứu học phần theo mô hình request/reply qua MQTT.
 *
 * <pre>
 *  /hocphan IT3100 ─► track(reqId) ─► publish minecraft/hust/v1/course/req ─► Worker Python gọi API
 *                     └─ hẹn giờ 10s                                        │
 *  người chơi ◄─ runTask ◄─ ghép reqId ◄─ handle() ◄─ minecraft/hust/v1/course/res/{serverId}
 * </pre>
 *
 * <p>{@code pendingRequests} (reqId -> UUID người chơi) là nơi DUY NHẤT quyết định ai "thắng"
 * giữa phản hồi và timeout: bên nào {@code remove()} được reqId trước thì bên đó báo cho người chơi,
 * bên còn lại thấy {@code null} và bỏ qua. Nhờ vậy người chơi nhận đúng một thông báo,
 * kể cả khi phản hồi đến trễ hoặc broker giao lặp (QoS 1).</p>
 *
 * <p>Handler subscribe {@code minecraft/hust/v1/course/res/+}: phản hồi dành cho server khác dùng chung
 * broker có reqId không nằm trong map của server này nên tự bị bỏ qua.</p>
 */
public final class CourseLookupHandler implements MqttHandler {

    public static final String REQUEST_TOPIC = "minecraft/hust/v1/course/req";
    public static final String RESPONSE_TOPIC_FILTER = "minecraft/hust/v1/course/res/+";
    public static final int QOS = 1;
    public static final long TIMEOUT_SECONDS = 10;

    private static final int PAYLOAD_PREVIEW_LENGTH = 200;

    private final Plugin plugin;
    private final Logger logger;
    private final CourseRenderer renderer;
    private final Gson gson = new Gson(); // Gson thread-safe, dùng lại một instance
    private final PendingRequests pendingRequests;

    public CourseLookupHandler(Plugin plugin, CourseRenderer renderer) {
        this.plugin = Objects.requireNonNull(plugin, "plugin");
        this.logger = plugin.getLogger();
        this.renderer = Objects.requireNonNull(renderer, "renderer");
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
    // Phía gửi yêu cầu (main thread, gọi từ CourseCommand)
    // ------------------------------------------------------------------

    /**
     * Ghi nhận một yêu cầu đang chờ và hẹn giờ timeout. Phải gọi TRƯỚC khi publish để phản hồi
     * đến cực nhanh vẫn tìm thấy reqId. Chỉ gọi trên main thread.
     */
    public void track(String reqId, UUID playerUuid) {
        pendingRequests.track(reqId, playerUuid);
    }

    /** Hủy yêu cầu chưa gửi được (publish thất bại); tác vụ timeout sau đó sẽ không làm gì. */
    public void cancel(String reqId) {
        pendingRequests.cancel(reqId);
    }

    /** Người chơi còn yêu cầu chưa có kết quả? Dùng để chặn spam lệnh. */
    public boolean hasPending(UUID playerUuid) {
        return pendingRequests.hasPending(playerUuid);
    }

    /** Main thread, sau {@link #TIMEOUT_SECONDS} giây: nếu vẫn chưa có phản hồi thì báo lỗi. */
    private void expire(String reqId, UUID playerUuid) {
        Player player = Bukkit.getPlayer(playerUuid);
        logger.warning("[Course] reqId=" + reqId + " không có phản hồi sau " + TIMEOUT_SECONDS
                + " giây (" + (player == null ? playerUuid : player.getName()) + ")");
        if (player != null) {
            player.sendMessage(renderer.error("Không nhận được phản hồi sau " + TIMEOUT_SECONDS
                    + " giây. Worker tra cứu có thể chưa chạy, hãy thử lại sau."));
            player.playSound(renderer.errorSound(), Sound.Emitter.self());
        }
    }

    // ------------------------------------------------------------------
    // Phía nhận phản hồi (thread MQTT của Paho)
    // ------------------------------------------------------------------

    @Override
    public void handle(Message message) {
        if (message.payload().length == 0) {
            return; // payload rỗng = lệnh xóa bản tin retained, không phải phản hồi
        }
        if (message.retained()) {
            logger.warning("[Course] Bỏ qua bản tin retained trên '" + message.topic()
                    + "' (phản hồi phải publish với retain=false)");
            return;
        }

        String json = message.payloadAsString();
        Models.CourseResponse response = parse(json);
        if (response == null) {
            return;
        }
        UUID playerUuid = pendingRequests.claim(response.reqId());
        if (playerUuid == null) {
            // Đến sau timeout, bản giao lặp của QoS 1, hoặc phản hồi của server khác
            logger.fine(() -> "[Course] Bỏ qua phản hồi không còn chờ, reqId=" + response.reqId());
            return;
        }

        // Dựng UI ngay trên thread MQTT để phần việc trên main thread ngắn nhất có thể
        CourseRenderer.RenderedCourse view = renderer.render(response);
        if (!plugin.isEnabled()) {
            return;
        }
        try {
            Bukkit.getScheduler().runTask(plugin, () -> deliver(response.reqId(), playerUuid, view));
        } catch (IllegalPluginAccessException e) {
            // Plugin vừa bị tắt giữa chừng -> bỏ qua phản hồi
        }
    }

    /** Main thread: gửi kết quả cho đúng người chơi đã gõ lệnh (nếu vẫn online). */
    private void deliver(String reqId, UUID playerUuid, CourseRenderer.RenderedCourse view) {
        Player player = Bukkit.getPlayer(playerUuid);
        if (player == null) {
            logger.info("[Course] reqId=" + reqId + ": người chơi đã thoát, bỏ qua kết quả");
            return;
        }
        player.sendMessage(view.chat());
        player.playSound(view.sound(), Sound.Emitter.self());
        logger.info("[Course] reqId=" + reqId + " -> " + (view.success() ? "OK" : "LỖI")
                + " cho " + player.getName());
    }

    private Models.CourseResponse parse(String json) {
        try {
            Models.CourseResponse response = gson.fromJson(json, Models.CourseResponse.class);
            if (response == null || response.reqId().isEmpty()) {
                logger.warning("[Course] Phản hồi thiếu 'reqId' -> bỏ qua. Payload: " + preview(json));
                return null;
            }
            return response;
        } catch (RuntimeException e) {
            // Dữ liệu từ bên ngoài: JSON hỏng, sai kiểu dữ liệu...
            logger.warning("[Course] JSON không hợp lệ (" + e.getMessage() + "). Payload: " + preview(json));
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

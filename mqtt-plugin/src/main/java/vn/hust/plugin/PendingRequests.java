// File: mqtt-plugin/src/main/java/vn/hust/plugin/PendingRequests.java
package vn.hust.plugin;

import org.bukkit.Bukkit;
import org.bukkit.plugin.Plugin;

import java.util.Objects;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.BiConsumer;

/**
 * Sổ theo dõi các yêu cầu request/reply đang chờ Worker trả lời (dùng chung cho {@code /hocphan} và
 * {@code /vinhdanh}).
 *
 * <p>Bản đồ {@code reqId -> UUID người chơi} là nơi DUY NHẤT quyết định ai "thắng" giữa phản hồi và timeout:
 * bên nào {@link #claim(String)} được reqId trước thì bên đó báo cho người chơi, bên còn lại thấy {@code null}
 * và bỏ qua. Nhờ vậy người chơi nhận đúng một thông báo, kể cả khi phản hồi đến trễ hoặc broker giao lặp
 * (QoS 1).</p>
 *
 * <p>{@link #track(String, UUID)} gọi trên main thread (từ lệnh của người chơi); {@link #claim(String)} gọi
 * trên thread MQTT. {@code onTimeout} luôn chạy trên main thread.</p>
 */
final class PendingRequests {

    private static final long TICKS_PER_SECOND = 20;

    private final Plugin plugin;
    private final long timeoutSeconds;
    private final BiConsumer<String, UUID> onTimeout;
    private final ConcurrentHashMap<String, UUID> pending = new ConcurrentHashMap<>();

    PendingRequests(Plugin plugin, long timeoutSeconds, BiConsumer<String, UUID> onTimeout) {
        this.plugin = Objects.requireNonNull(plugin, "plugin");
        this.timeoutSeconds = timeoutSeconds;
        this.onTimeout = Objects.requireNonNull(onTimeout, "onTimeout");
    }

    long timeoutSeconds() {
        return timeoutSeconds;
    }

    /** Ghi nhận yêu cầu và hẹn giờ timeout. Phải gọi TRƯỚC khi publish để phản hồi đến cực nhanh vẫn tìm thấy reqId. */
    void track(String reqId, UUID playerUuid) {
        Objects.requireNonNull(reqId, "reqId");
        Objects.requireNonNull(playerUuid, "playerUuid");
        pending.put(reqId, playerUuid);
        Bukkit.getScheduler().runTaskLater(plugin, () -> {
            UUID timedOut = claim(reqId);
            if (timedOut != null) {
                onTimeout.accept(reqId, timedOut);
            }
        }, timeoutSeconds * TICKS_PER_SECOND);
    }

    /** Hủy yêu cầu chưa gửi được (publish thất bại); tác vụ timeout sau đó sẽ không làm gì. */
    void cancel(String reqId) {
        pending.remove(reqId);
    }

    /** Người chơi còn yêu cầu chưa có kết quả? Dùng để chặn spam lệnh (duyệt map, rất nhỏ). */
    boolean hasPending(UUID playerUuid) {
        return pending.containsValue(playerUuid);
    }

    /** Nhận quyền xử lý reqId: trả về UUID người chơi, hoặc {@code null} nếu đã timeout/hủy/không phải của server này. */
    UUID claim(String reqId) {
        return reqId == null ? null : pending.remove(reqId);
    }
}

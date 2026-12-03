// File: mqtt-plugin/src/main/java/vn/hust/plugin/BreakingNewsHandler.java
package vn.hust.plugin;

import com.google.gson.Gson;
import org.bukkit.Bukkit;
import org.bukkit.entity.Player;
import org.bukkit.plugin.IllegalPluginAccessException;
import org.bukkit.plugin.Plugin;

import java.time.Instant;
import java.util.ArrayDeque;
import java.util.HashSet;
import java.util.List;
import java.util.Objects;
import java.util.Set;
import java.util.logging.Logger;

/**
 * Handler cho topic {@code minecraft/hust/v1/news/breaking}: nhận tin nóng, lọc người nhận, hiển thị trong game.
 *
 * <pre>
 *  [Thread MQTT của Paho]                                  [Main thread của server]
 *  JSON ─► giải mã + kiểm tra ─► chống trùng ─► dựng UI ─► runTask ─► duyệt người chơi online
 *                                                                     ├─ có quyền nhận tin?
 *                                                                     ├─ đang ở đúng world?
 *                                                                     ├─ có đúng vai trò?
 *                                                                     └─ đã đăng ký chuyên mục? (tin HIGH bỏ qua)
 * </pre>
 */
public final class BreakingNewsHandler implements MqttHandler {

    public static final String PERMISSION_RECEIVE = "hust.news.receive";
    public static final String ROLE_PERMISSION_PREFIX = "hust.role.";
    private static final int PAYLOAD_PREVIEW_LENGTH = 200;

    private final Plugin plugin;
    private final Logger logger;
    private final PluginSettings.News settings;
    private final SubscriptionService subscriptions;
    private final BreakingNewsRenderer renderer;
    private final Gson gson = new Gson(); // Gson thread-safe, dùng lại một instance
    private final RecentIds recentIds;

    public BreakingNewsHandler(Plugin plugin, PluginSettings.News settings,
                               SubscriptionService subscriptions, BreakingNewsRenderer renderer) {
        this.plugin = Objects.requireNonNull(plugin, "plugin");
        this.logger = plugin.getLogger();
        this.settings = Objects.requireNonNull(settings, "settings");
        this.subscriptions = Objects.requireNonNull(subscriptions, "subscriptions");
        this.renderer = Objects.requireNonNull(renderer, "renderer");
        this.recentIds = new RecentIds(settings.dedupCacheSize());
    }

    @Override
    public String topicFilter() {
        return settings.topic();
    }

    @Override
    public int qos() {
        return settings.qos();
    }

    // ------------------------------------------------------------------
    // Bước 1 - thread MQTT: chỉ xử lý dữ liệu, TUYỆT ĐỐI không đụng tới thế giới/người chơi
    // ------------------------------------------------------------------
    @Override
    public void handle(Message message) {
        if (message.payload().length == 0) {
            return; // payload rỗng = lệnh xóa bản tin retained trên broker, không phải tin tức
        }
        if (message.retained()) {
            logger.warning("[BreakingNews] Bỏ qua bản tin retained trên '" + message.topic()
                    + "' (tin nóng phải publish với retain=false)");
            return;
        }

        Models.BreakingNews news = parse(message.payloadAsString());
        if (news == null) {
            return;
        }
        if (!recentIds.add(news.id())) {
            logger.info("[BreakingNews] Bỏ qua tin trùng id=" + news.id());
            return;
        }
        if (isExpired(news)) {
            logger.info("[BreakingNews] Bỏ qua tin quá " + settings.maxAgeMinutes() + " phút, id=" + news.id());
            return;
        }

        // Chuẩn bị sẵn mọi thứ để phần việc trên main thread ngắn nhất có thể
        BreakingNewsRenderer.RenderedNews view = renderer.render(news);
        List<String> rolePermissions = news.audience().roles().stream()
                .map(role -> ROLE_PERMISSION_PREFIX + role)
                .toList();

        // ------------------------------------------------------------------
        // Bước 2 - chuyển sang MAIN THREAD trước khi duyệt danh sách người chơi
        // ------------------------------------------------------------------
        if (!plugin.isEnabled()) {
            return;
        }
        try {
            Bukkit.getScheduler().runTask(plugin, () -> deliver(news, view, rolePermissions));
        } catch (IllegalPluginAccessException e) {
            // Plugin vừa bị tắt giữa chừng -> bỏ qua tin
        }
    }

    // ------------------------------------------------------------------
    // Bước 3 - main thread: lọc và gửi
    // ------------------------------------------------------------------
    private void deliver(Models.BreakingNews news, BreakingNewsRenderer.RenderedNews view,
                         List<String> rolePermissions) {
        int online = 0;
        int delivered = 0;
        for (Player player : Bukkit.getOnlinePlayers()) {
            online++;
            if (canReceive(player, news, rolePermissions)) {
                view.showTo(player);
                delivered++;
            }
        }
        logger.info(String.format("[BreakingNews] id=%s | %s | %s -> đã gửi %d/%d người chơi online",
                news.id(), news.priority(), news.category(), delivered, online));
    }

    /** Bộ lọc người nhận: kiểm tra lần lượt, dừng ngay ở điều kiện đầu tiên không thỏa. */
    private boolean canReceive(Player player, Models.BreakingNews news, List<String> rolePermissions) {
        // 1) Quyền cơ bản: admin có thể tước quyền nhận tin của một nhóm người chơi
        if (!player.hasPermission(PERMISSION_RECEIVE)) {
            return false;
        }
        // 2) Khu vực: tin chỉ dành cho một số world (ví dụ khu SOICT)
        Set<String> worlds = news.audience().worlds();
        if (!worlds.isEmpty() && !worlds.contains(player.getWorld().getName())) {
            return false;
        }
        // 3) Vai trò: chỉ cần có MỘT trong các vai trò được chỉ định
        if (!rolePermissions.isEmpty() && !hasAnyPermission(player, rolePermissions)) {
            return false;
        }
        // 4) Lựa chọn cá nhân: tin khẩn (HIGH) luôn được gửi, tin khác tôn trọng /hustnews
        return news.priority() == Models.Priority.HIGH
                || subscriptions.isSubscribed(player, news.category());
    }

    private static boolean hasAnyPermission(Player player, List<String> permissions) {
        for (String permission : permissions) {
            if (player.hasPermission(permission)) {
                return true;
            }
        }
        return false;
    }

    private Models.BreakingNews parse(String json) {
        try {
            Models.BreakingNews news = gson.fromJson(json, Models.BreakingNews.class);
            if (news == null || !news.isValid()) {
                logger.warning("[BreakingNews] Thiếu 'id' hoặc 'title' -> bỏ qua. Payload: " + preview(json));
                return null;
            }
            return news;
        } catch (RuntimeException e) {
            // Dữ liệu từ bên ngoài: JSON hỏng, sai kiểu dữ liệu...
            logger.warning("[BreakingNews] JSON không hợp lệ (" + e.getMessage() + "). Payload: " + preview(json));
            return null;
        }
    }

    private boolean isExpired(Models.BreakingNews news) {
        long maxAgeMinutes = settings.maxAgeMinutes();
        if (maxAgeMinutes <= 0 || news.publishedAt() <= 0) {
            return false;
        }
        long ageSeconds = Instant.now().getEpochSecond() - news.publishedAt();
        return ageSeconds > maxAgeMinutes * 60;
    }

    private static String preview(String text) {
        String singleLine = text.replace('\n', ' ').replace('\r', ' ');
        return singleLine.length() <= PAYLOAD_PREVIEW_LENGTH
                ? singleLine
                : singleLine.substring(0, PAYLOAD_PREVIEW_LENGTH) + "...";
    }

    /**
     * Nhớ N id tin gần nhất (vào trước ra trước) để chống hiển thị trùng khi broker giao lại tin QoS 1.
     * Thread-safe nhờ synchronized; thao tác O(1).
     */
    static final class RecentIds {

        private final int capacity;
        private final Set<String> ids;
        private final ArrayDeque<String> order;

        RecentIds(int capacity) {
            this.capacity = Math.max(1, capacity);
            this.ids = new HashSet<>(this.capacity * 2);
            this.order = new ArrayDeque<>(this.capacity);
        }

        /** @return true nếu id mới (đã được ghi nhớ), false nếu id đã gặp gần đây. */
        synchronized boolean add(String id) {
            if (!ids.add(id)) {
                return false;
            }
            order.addLast(id);
            if (order.size() > capacity) {
                ids.remove(order.removeFirst());
            }
            return true;
        }
    }
}

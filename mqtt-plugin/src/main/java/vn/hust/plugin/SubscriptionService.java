// File: mqtt-plugin/src/main/java/vn/hust/plugin/SubscriptionService.java
package vn.hust.plugin;

import org.bukkit.NamespacedKey;
import org.bukkit.entity.Player;
import org.bukkit.persistence.PersistentDataType;
import org.bukkit.plugin.Plugin;

import java.util.Collection;
import java.util.Collections;
import java.util.Locale;
import java.util.Set;
import java.util.TreeSet;

/**
 * Lưu và tra cứu lựa chọn nhận tin của từng người chơi bằng PersistentDataContainer (PDC).
 *
 * <p>PDC nằm ngay trong file dữ liệu người chơi ({@code world/playerdata/<uuid>.dat}):
 * không cần database, dữ liệu còn nguyên sau khi restart server.</p>
 *
 * <p>Giá trị lưu là MỘT chuỗi:</p>
 * <ul>
 *   <li>{@code "all"}  – nhận mọi chuyên mục</li>
 *   <li>{@code "none"} – tắt tin thường (vẫn nhận tin HIGH)</li>
 *   <li>{@code "daotao,hocbong"} – chỉ nhận các chuyên mục liệt kê</li>
 * </ul>
 *
 * <p><b>Chỉ gọi trên main thread</b> (PDC của entity không thread-safe).</p>
 */
public final class SubscriptionService {

    public static final String ALL = "all";
    public static final String NONE = "none";

    private final NamespacedKey key;
    private final String defaultValue;

    public SubscriptionService(Plugin plugin, String defaultSubscription) {
        this.key = new NamespacedKey(plugin, "news_subscriptions");
        this.defaultValue = NONE.equalsIgnoreCase(defaultSubscription) ? NONE : ALL;
    }

    /**
     * Người chơi có đăng ký chuyên mục này không?
     * Đây là "hot path" (gọi cho từng người chơi mỗi khi có tin) nên không tách chuỗi, không cấp phát bộ nhớ.
     */
    public boolean isSubscribed(Player player, String category) {
        String raw = read(player);
        if (ALL.equals(raw)) {
            return true;
        }
        if (NONE.equals(raw)) {
            return false;
        }
        return containsToken(raw, category);
    }

    /** Ảnh chụp lựa chọn hiện tại (dùng cho lệnh /hustnews). */
    public Subscription get(Player player) {
        String raw = read(player);
        if (ALL.equals(raw)) {
            return Subscription.ALL_CATEGORIES;
        }
        if (NONE.equals(raw)) {
            return Subscription.MUTED;
        }
        Set<String> categories = new TreeSet<>();
        for (String token : raw.split(",")) {
            if (!token.isBlank()) {
                categories.add(token.trim());
            }
        }
        return new Subscription(false, Collections.unmodifiableSet(categories));
    }

    public void subscribeAll(Player player) {
        write(player, ALL);
    }

    public void mute(Player player) {
        write(player, NONE);
    }

    /** Chỉ nhận đúng các chuyên mục cho trước; tập rỗng tương đương {@link #mute(Player)}. */
    public void setCategories(Player player, Collection<String> categories) {
        Set<String> normalized = new TreeSet<>();
        for (String category : categories) {
            if (category == null) {
                continue;
            }
            String value = category.trim().toLowerCase(Locale.ROOT);
            if (!value.isEmpty() && value.indexOf(',') < 0) {
                normalized.add(value);
            }
        }
        write(player, normalized.isEmpty() ? NONE : String.join(",", normalized));
    }

    /** Xóa lựa chọn, quay về giá trị mặc định trong config. */
    public void reset(Player player) {
        player.getPersistentDataContainer().remove(key);
    }

    private String read(Player player) {
        return player.getPersistentDataContainer().getOrDefault(key, PersistentDataType.STRING, defaultValue);
    }

    private void write(Player player, String value) {
        player.getPersistentDataContainer().set(key, PersistentDataType.STRING, value);
    }

    /** Kiểm tra {@code token} có nằm trong chuỗi "a,b,c" không mà không cần split(). */
    static boolean containsToken(String csv, String token) {
        final int length = csv.length();
        final int tokenLength = token.length();
        int start = 0;
        while (start <= length) {
            int end = csv.indexOf(',', start);
            if (end < 0) {
                end = length;
            }
            if (end - start == tokenLength && csv.startsWith(token, start)) {
                return true;
            }
            start = end + 1;
        }
        return false;
    }

    /**
     * Lựa chọn nhận tin của một người chơi.
     *
     * @param all        true = nhận mọi chuyên mục
     * @param categories các chuyên mục đã chọn (chỉ có ý nghĩa khi {@code all == false})
     */
    public record Subscription(boolean all, Set<String> categories) {

        public static final Subscription ALL_CATEGORIES = new Subscription(true, Set.of());
        public static final Subscription MUTED = new Subscription(false, Set.of());

        /** Đã tắt toàn bộ tin thường. */
        public boolean muted() {
            return !all && categories.isEmpty();
        }
    }
}

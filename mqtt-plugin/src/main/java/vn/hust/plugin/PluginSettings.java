// File: mqtt-plugin/src/main/java/vn/hust/plugin/PluginSettings.java
package vn.hust.plugin;

import org.bukkit.configuration.ConfigurationSection;
import org.bukkit.configuration.file.FileConfiguration;

import java.time.DateTimeException;
import java.time.ZoneId;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * Cấu hình đọc từ config.yml và kiểm tra hợp lệ MỘT lần lúc khởi động.
 * Record bất biến nên an toàn khi đọc từ nhiều thread; mỗi lớp chỉ nhận đúng phần
 * cấu hình mình cần (Interface Segregation).
 */
public record PluginSettings(Mqtt mqtt, News news) {

    private static final Pattern BROKER_URI = Pattern.compile("^(tcp|ssl|ws|wss)://\\S+$");
    private static final Pattern CATEGORY_KEY = Pattern.compile("^[a-z0-9_-]+$");

    /** Cấu hình kết nối broker. */
    public record Mqtt(String brokerUri, String clientIdPrefix, String username, String password,
                       int keepAliveSeconds, int connectionTimeoutSeconds,
                       long retryInitialDelaySeconds, long retryMaxDelaySeconds) {
    }

    /** Cấu hình luồng Breaking News. */
    public record News(String topic, int qos, String defaultSubscription, int maxTitleLength,
                       int dedupCacheSize, long maxAgeMinutes, ZoneId timeZone,
                       Map<String, String> categories) {

        /** Tên hiển thị của chuyên mục; chưa khai báo trong config thì dùng luôn mã chuyên mục. */
        public String categoryName(String key) {
            return categories.getOrDefault(key, key);
        }

        public boolean isKnownCategory(String key) {
            return categories.containsKey(key);
        }
    }

    /**
     * Đọc cấu hình.
     *
     * @throws IllegalArgumentException nếu có giá trị không hợp lệ (plugin sẽ tự tắt và báo lỗi rõ ràng)
     */
    public static PluginSettings from(FileConfiguration config) {
        return new PluginSettings(readMqtt(section(config, "mqtt")), readNews(section(config, "news.breaking")));
    }

    private static Mqtt readMqtt(ConfigurationSection s) {
        String brokerUri = s.getString("broker-uri", "tcp://127.0.0.1:1883").trim();
        if (!BROKER_URI.matcher(brokerUri).matches()) {
            throw new IllegalArgumentException("mqtt.broker-uri phải có dạng tcp://host:port (hiện tại: '"
                    + brokerUri + "')");
        }
        String prefix = s.getString("client-id-prefix", "vc-paper").trim();
        long initialDelay = Math.max(1, s.getLong("retry.initial-delay-seconds", 2));
        long maxDelay = Math.max(initialDelay, s.getLong("retry.max-delay-seconds", 60));
        return new Mqtt(
                brokerUri,
                prefix.isEmpty() ? "vc-paper" : prefix,
                s.getString("username", "").trim(),
                s.getString("password", ""),
                clamp(s.getInt("keep-alive-seconds", 30), 5, 3600),
                clamp(s.getInt("connection-timeout-seconds", 10), 1, 120),
                initialDelay,
                maxDelay);
    }

    private static News readNews(ConfigurationSection s) {
        String topic = s.getString("topic", "minecraft/hust/v1/news/breaking").trim();
        TopicRouter.TopicFilter.compile(topic); // kiểm tra cú pháp topic ngay từ đầu

        String defaultSubscription = s.getString("default-subscription", SubscriptionService.ALL)
                .trim().toLowerCase(Locale.ROOT);
        if (!defaultSubscription.equals(SubscriptionService.ALL)
                && !defaultSubscription.equals(SubscriptionService.NONE)) {
            throw new IllegalArgumentException("news.breaking.default-subscription chỉ nhận 'all' hoặc 'none'");
        }

        ZoneId zone;
        try {
            zone = ZoneId.of(s.getString("time-zone", "Asia/Ho_Chi_Minh").trim());
        } catch (DateTimeException e) {
            throw new IllegalArgumentException("news.breaking.time-zone không hợp lệ: " + e.getMessage(), e);
        }

        Map<String, String> categories = new LinkedHashMap<>();
        ConfigurationSection categorySection = s.getConfigurationSection("categories");
        if (categorySection != null) {
            for (String rawKey : categorySection.getKeys(false)) {
                String key = rawKey.trim().toLowerCase(Locale.ROOT);
                if (!CATEGORY_KEY.matcher(key).matches()) {
                    throw new IllegalArgumentException("Mã chuyên mục '" + rawKey
                            + "' không hợp lệ (chỉ dùng a-z, 0-9, '_' hoặc '-')");
                }
                categories.put(key, categorySection.getString(rawKey, key));
            }
        }

        return new News(
                topic,
                clamp(s.getInt("qos", 1), 0, 2),
                defaultSubscription,
                clamp(s.getInt("max-title-length", 120), 20, 500),
                clamp(s.getInt("dedup-cache-size", 500), 10, 100_000),
                Math.max(0, s.getLong("max-age-minutes", 1440)),
                zone,
                Collections.unmodifiableMap(categories)); // giữ thứ tự khai báo cho tab-complete
    }

    private static ConfigurationSection section(ConfigurationSection root, String path) {
        ConfigurationSection section = root.getConfigurationSection(path);
        if (section == null) {
            throw new IllegalArgumentException("Thiếu mục '" + path + "' trong config.yml");
        }
        return section;
    }

    private static int clamp(int value, int min, int max) {
        return Math.max(min, Math.min(max, value));
    }
}

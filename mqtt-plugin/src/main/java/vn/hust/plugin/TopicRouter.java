// File: mqtt-plugin/src/main/java/vn/hust/plugin/TopicRouter.java
package vn.hust.plugin;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.logging.Level;
import java.util.logging.Logger;

/**
 * Bộ điều hướng trung tâm: nhận MỌI bản tin từ {@link MqttService} và chuyển cho các
 * {@link MqttHandler} có topic filter khớp.
 *
 * <p>Tối ưu: mỗi filter được "biên dịch" (tách thành các cấp) đúng một lần lúc đăng ký;
 * khi có bản tin, việc so khớp chỉ duyệt chuỗi topic, không cấp phát bộ nhớ.</p>
 *
 * <p>Thread-safe: danh sách route dùng {@link CopyOnWriteArrayList} (đọc liên tục, ghi rất hiếm).</p>
 */
public final class TopicRouter {

    private final Logger logger;
    private final List<Route> routes = new CopyOnWriteArrayList<>();

    public TopicRouter(Logger logger) {
        this.logger = Objects.requireNonNull(logger, "logger");
    }

    /** Đăng ký handler. Gọi trong onEnable, TRƯỚC khi kết nối MQTT. */
    public void register(MqttHandler handler) {
        Objects.requireNonNull(handler, "handler");
        TopicFilter filter = TopicFilter.compile(handler.topicFilter());
        int qos = handler.qos();
        if (qos < 0 || qos > 2) {
            throw new IllegalArgumentException("QoS không hợp lệ (" + qos + ") cho " + nameOf(handler));
        }
        routes.add(new Route(filter, qos, handler));
        logger.info(() -> "Router: " + nameOf(handler) + " <- '" + filter.raw() + "' (QoS " + qos + ")");
    }

    /**
     * Các cặp (topic filter, QoS) cần subscribe; dùng lại sau mỗi lần kết nối/kết nối lại.
     * Nhiều handler cùng một filter chỉ subscribe một lần, lấy QoS cao nhất.
     * Lưu ý: tránh đăng ký các filter chồng lấn (ví dụ "minecraft/hust/#" và "minecraft/hust/v1/news/breaking"),
     * vì broker có thể giao cùng một bản tin nhiều lần.
     */
    public List<Subscription> subscriptions() {
        Map<String, Integer> merged = new LinkedHashMap<>();
        for (Route route : routes) {
            merged.merge(route.filter().raw(), route.qos(), Math::max);
        }
        List<Subscription> result = new ArrayList<>(merged.size());
        merged.forEach((filter, qos) -> result.add(new Subscription(filter, qos)));
        return List.copyOf(result);
    }

    /**
     * Điều hướng một bản tin tới mọi handler khớp.
     *
     * <p><b>Không bao giờ ném exception ra ngoài:</b> với Paho, exception thoát khỏi
     * {@code messageArrived()} sẽ khiến client tự NGẮT KẾT NỐI với broker.</p>
     *
     * @return số handler đã nhận bản tin
     */
    public int dispatch(MqttHandler.Message message) {
        int matched = 0;
        for (Route route : routes) {
            if (!route.filter().matches(message.topic())) {
                continue;
            }
            matched++;
            try {
                route.handler().handle(message);
            } catch (Exception | StackOverflowError e) {
                // StackOverflowError (dữ liệu lồng quá sâu) cũng không được thoát ra Paho: Paho sẽ ngắt kết nối,
                // và nếu là bản tin retained thì broker gửi lại y hệt sau khi kết nối lại -> lặp vô hạn
                logger.log(Level.WARNING, "Handler " + nameOf(route.handler())
                        + " lỗi khi xử lý topic '" + message.topic() + "'", e);
            }
        }
        if (matched == 0) {
            logger.fine(() -> "Router: không có handler cho topic '" + message.topic() + "'");
        }
        return matched;
    }

    private static String nameOf(MqttHandler handler) {
        String name = handler.getClass().getSimpleName();
        return name.isEmpty() ? handler.getClass().getName() : name; // lớp ẩn danh không có simple name
    }

    /** Cặp (topic filter, QoS) để subscribe với broker. */
    public record Subscription(String topicFilter, int qos) {
    }

    private record Route(TopicFilter filter, int qos, MqttHandler handler) {
    }

    /** Topic filter đã biên dịch sẵn, so khớp theo đặc tả MQTT 3.1.1 (mục 4.7). */
    static final class TopicFilter {

        private static final String SINGLE_LEVEL = "+";
        private static final String MULTI_LEVEL = "#";

        private final String raw;
        private final String[] levels;
        private final boolean startsWithWildcard;

        private TopicFilter(String raw, String[] levels) {
            this.raw = raw;
            this.levels = levels;
            this.startsWithWildcard = SINGLE_LEVEL.equals(levels[0]) || MULTI_LEVEL.equals(levels[0]);
        }

        static TopicFilter compile(String filter) {
            if (filter == null || filter.isEmpty()) {
                throw new IllegalArgumentException("Topic filter không được rỗng");
            }
            String[] levels = filter.split("/", -1); // -1: giữ cả cấp rỗng, ví dụ "a//b"
            for (int i = 0; i < levels.length; i++) {
                String level = levels[i];
                boolean wildcard = SINGLE_LEVEL.equals(level) || MULTI_LEVEL.equals(level);
                if (!wildcard && (level.indexOf('+') >= 0 || level.indexOf('#') >= 0)) {
                    throw new IllegalArgumentException("Wildcard phải chiếm trọn một cấp: '" + filter + "'");
                }
                if (MULTI_LEVEL.equals(level) && i != levels.length - 1) {
                    throw new IllegalArgumentException("'#' chỉ được đứng ở cấp cuối: '" + filter + "'");
                }
            }
            return new TopicFilter(filter, levels);
        }

        String raw() {
            return raw;
        }

        boolean matches(String topic) {
            if (topic == null || topic.isEmpty()) {
                return false;
            }
            // Topic hệ thống ($SYS/...) không khớp filter bắt đầu bằng wildcard
            if (startsWithWildcard && topic.charAt(0) == '$') {
                return false;
            }
            final int length = topic.length();
            int start = 0; // đầu cấp hiện tại trong topic; start == length + 1 nghĩa là topic đã hết cấp
            for (String level : levels) {
                if (MULTI_LEVEL.equals(level)) {
                    return true; // '#' khớp phần còn lại, kể cả cấp cha ("a/#" khớp "a")
                }
                if (start > length) {
                    return false; // filter còn cấp nhưng topic đã hết
                }
                int end = topic.indexOf('/', start);
                if (end < 0) {
                    end = length;
                }
                if (!SINGLE_LEVEL.equals(level)
                        && (end - start != level.length() || !topic.startsWith(level, start))) {
                    return false;
                }
                start = end + 1;
            }
            return start == length + 1; // topic cũng phải vừa hết cấp
        }
    }
}

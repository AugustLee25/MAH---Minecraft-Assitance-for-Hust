// File: mqtt-plugin/src/main/java/vn/hust/plugin/MqttHandler.java
package vn.hust.plugin;

import java.nio.charset.StandardCharsets;
import java.util.Objects;

/**
 * Hợp đồng chung cho MỌI bộ xử lý bản tin MQTT (Tin tức, Học phần, IoT, AI...).
 *
 * <p>Nguyên tắc "1 router - nhiều handler": mỗi handler tự khai báo topic filter mà nó quan tâm,
 * {@link TopicRouter} lo việc điều hướng. Thêm tính năng mới = viết thêm 1 lớp handler,
 * KHÔNG phải sửa router hay lớp kết nối (Open/Closed Principle).</p>
 *
 * <p><b>Quy ước luồng (threading):</b></p>
 * <ul>
 *   <li>{@link #handle(Message)} chạy trên thread callback của Paho, KHÔNG phải main thread.</li>
 *   <li>Không được block lâu: Paho chỉ có hàng đợi 10 bản tin cho callback, handler chậm
 *       sẽ làm nghẽn toàn bộ việc nhận tin.</li>
 *   <li>Không thao tác thế giới/người chơi tại đây; hãy chuyển sang main thread bằng
 *       {@code Bukkit.getScheduler().runTask(...)}.</li>
 * </ul>
 */
public interface MqttHandler {

    /** Topic filter chuẩn MQTT; hỗ trợ wildcard {@code +} (đúng 1 cấp) và {@code #} (nhiều cấp, đứng cuối). */
    String topicFilter();

    /** QoS dùng khi subscribe (0, 1 hoặc 2). Mặc định 1: tin đến ít nhất 1 lần. */
    default int qos() {
        return 1;
    }

    /**
     * Xử lý một bản tin đã khớp {@link #topicFilter()}.
     * Mọi exception đều được {@link TopicRouter} bắt và ghi log, không làm rớt kết nối MQTT.
     */
    void handle(Message message) throws Exception;

    /**
     * Bản tin MQTT đã tách khỏi kiểu dữ liệu của thư viện Paho, nên handler không phụ thuộc
     * vào thư viện MQTT cụ thể (Dependency Inversion) và dễ viết unit test.
     *
     * @param topic     topic thực tế của bản tin
     * @param payload   nội dung thô
     * @param qos       QoS broker dùng để giao bản tin
     * @param retained  true nếu là bản tin "giữ lại" broker gửi ngay khi vừa subscribe
     * @param duplicate true nếu broker đang gửi lại (QoS 1/2) một bản tin có thể đã tới trước đó
     */
    record Message(String topic, byte[] payload, int qos, boolean retained, boolean duplicate) {

        public Message {
            Objects.requireNonNull(topic, "topic");
            payload = payload == null ? new byte[0] : payload;
        }

        /** Giải mã payload theo UTF-8 (bảng mã chuẩn của JSON). */
        public String payloadAsString() {
            return new String(payload, StandardCharsets.UTF_8);
        }
    }
}

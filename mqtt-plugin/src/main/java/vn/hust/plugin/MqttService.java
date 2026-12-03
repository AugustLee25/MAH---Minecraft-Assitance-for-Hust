// File: mqtt-plugin/src/main/java/vn/hust/plugin/MqttService.java
package vn.hust.plugin;

import org.eclipse.paho.client.mqttv3.IMqttActionListener;
import org.eclipse.paho.client.mqttv3.IMqttDeliveryToken;
import org.eclipse.paho.client.mqttv3.IMqttToken;
import org.eclipse.paho.client.mqttv3.MqttAsyncClient;
import org.eclipse.paho.client.mqttv3.MqttCallbackExtended;
import org.eclipse.paho.client.mqttv3.MqttConnectOptions;
import org.eclipse.paho.client.mqttv3.MqttException;
import org.eclipse.paho.client.mqttv3.MqttMessage;
import org.eclipse.paho.client.mqttv3.persist.MemoryPersistence;

import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Objects;
import java.util.UUID;
import java.util.concurrent.Executors;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.logging.Level;
import java.util.logging.Logger;

/**
 * Quản lý vòng đời kết nối MQTT (Single Responsibility).
 *
 * <ul>
 *   <li>Dùng {@link MqttAsyncClient}: kết nối KHÔNG chặn main thread, server khởi động bình thường
 *       kể cả khi broker chưa chạy.</li>
 *   <li>Tự kết nối lại theo backoff lũy thừa (2s, 4s, 8s... tối đa N giây) cho CẢ lần kết nối đầu
 *       lẫn khi rớt mạng. Không dùng automaticReconnect của Paho vì nó không thử lại lần kết nối
 *       đầu tiên và để lại Timer thread (không phải daemon) khi tắt plugin.</li>
 *   <li>cleanSession = true: mỗi lần kết nối thành công sẽ subscribe lại toàn bộ topic.</li>
 *   <li>Bản tin đến được chuyển cho {@link TopicRouter}; lớp này không biết gì về nghiệp vụ.</li>
 *   <li>{@link #publish(String, String, int)} cho phép plugin gửi bản tin (luồng request/reply).</li>
 * </ul>
 */
public final class MqttService implements MqttCallbackExtended {

    private static final long DISCONNECT_QUIESCE_MS = 500;
    private static final long DISCONNECT_TIMEOUT_MS = 3_000;
    private static final int SUBACK_FAILURE = 0x80;
    /**
     * Số bản tin QoS 1/2 được chờ broker xác nhận cùng lúc. Mặc định của Paho chỉ là 10: khi nhiều người
     * chơi gõ /hocphan trong cùng một tick, publish thứ 11 trở đi bị từ chối (lỗi 32202).
     */
    private static final int MAX_INFLIGHT = 1000;

    private final PluginSettings.Mqtt settings;
    private final TopicRouter router;
    private final Logger logger;
    private final ScheduledExecutorService scheduler;
    private final AtomicBoolean running = new AtomicBoolean(false);

    private volatile MqttAsyncClient client;
    private volatile boolean everConnected;
    private long retryDelaySeconds; // được bảo vệ bởi synchronized(this)

    public MqttService(PluginSettings.Mqtt settings, TopicRouter router, Logger logger) {
        this.settings = Objects.requireNonNull(settings, "settings");
        this.router = Objects.requireNonNull(router, "router");
        this.logger = Objects.requireNonNull(logger, "logger");
        this.retryDelaySeconds = settings.retryInitialDelaySeconds();
        this.scheduler = Executors.newSingleThreadScheduledExecutor(task -> {
            Thread thread = new Thread(task, "MyMqttPlugin-MQTT-Connector");
            thread.setDaemon(true); // không giữ JVM lại khi server tắt
            return thread;
        });
    }

    /** Khởi tạo client và bắt đầu kết nối (bất đồng bộ). Gọi trong onEnable. */
    public void start() throws MqttException {
        if (!running.compareAndSet(false, true)) {
            return;
        }
        String clientId = settings.clientIdPrefix() + "-" + UUID.randomUUID().toString().substring(0, 8);
        // MemoryPersistence: không sinh thư mục "paho..." rác trong thư mục server
        MqttAsyncClient newClient = new MqttAsyncClient(settings.brokerUri(), clientId, new MemoryPersistence());
        newClient.setCallback(this);
        client = newClient;
        logger.info("MQTT: client '" + clientId + "' -> " + settings.brokerUri());
        scheduler.execute(this::connect);
    }

    /** Ngắt kết nối và giải phóng mọi thread. Gọi trong onDisable. */
    public void stop() {
        if (!running.compareAndSet(true, false)) {
            return;
        }
        scheduler.shutdownNow();
        MqttAsyncClient current = client;
        client = null;
        if (current == null) {
            return;
        }
        try {
            if (current.isConnected()) {
                current.disconnect(DISCONNECT_QUIESCE_MS).waitForCompletion(DISCONNECT_TIMEOUT_MS);
            }
        } catch (MqttException e) {
            logger.fine(() -> "MQTT: disconnect chưa trọn vẹn: " + describe(e));
        }
        try {
            current.close(true);
        } catch (MqttException e) {
            // Đang kết nối dở dang -> ép ngắt rồi đóng lại
            try {
                current.disconnectForcibly(0, DISCONNECT_TIMEOUT_MS, false);
                current.close(true);
            } catch (MqttException ex) {
                logger.log(Level.WARNING, "MQTT: không đóng được client gọn gàng", ex);
            }
        }
        logger.info("MQTT: đã ngắt kết nối.");
    }

    public boolean isConnected() {
        MqttAsyncClient current = client;
        return current != null && current.isConnected();
    }

    public String brokerUri() {
        return settings.brokerUri();
    }

    /**
     * Gửi một bản tin JSON (retain = false). Không chặn thread gọi: Paho đưa bản tin vào hàng đợi
     * rồi gửi trên thread mạng của nó, nên gọi được từ main thread (ví dụ trong lệnh của người chơi).
     *
     * <p>Chỉ báo lỗi được những gì biết ngay lúc gọi. Bản tin đã nhận vào hàng đợi vẫn có thể mất
     * nếu rớt mạng trước khi broker xác nhận (cleanSession + MemoryPersistence), vì vậy luồng
     * request/reply phải có timeout riêng.</p>
     *
     * @throws IllegalStateException    nếu chưa kết nối broker hoặc Paho từ chối bản tin
     *                                  (ví dụ quá nhiều bản tin đang chờ xác nhận)
     * @throws IllegalArgumentException nếu topic/QoS không hợp lệ
     */
    public void publish(String topic, String jsonPayload, int qos) {
        Objects.requireNonNull(topic, "topic");
        Objects.requireNonNull(jsonPayload, "jsonPayload");
        if (qos < 0 || qos > 2) {
            throw new IllegalArgumentException("QoS không hợp lệ: " + qos);
        }
        MqttAsyncClient current = client;
        if (!running.get() || current == null || !current.isConnected()) {
            throw new IllegalStateException("chưa kết nối tới broker MQTT");
        }
        MqttMessage message = new MqttMessage(jsonPayload.getBytes(StandardCharsets.UTF_8));
        message.setQos(qos);
        message.setRetained(false);
        try {
            current.publish(topic, message, null, new IMqttActionListener() {
                @Override
                public void onSuccess(IMqttToken token) {
                    // QoS 0: đã ghi ra socket; QoS 1/2: broker đã xác nhận
                }

                @Override
                public void onFailure(IMqttToken token, Throwable cause) {
                    logger.warning("MQTT: gửi tới '" + topic + "' thất bại (" + describe(cause) + ")");
                }
            });
        } catch (MqttException e) {
            throw new IllegalStateException(describe(e), e);
        } catch (IllegalArgumentException e) {
            // Paho kiểm tra cú pháp topic (không được chứa wildcard + hoặc #)
            throw new IllegalArgumentException("Topic không hợp lệ '" + topic + "': " + e.getMessage(), e);
        }
    }

    // ------------------------------------------------------------------
    // Kết nối & thử lại (connect() luôn chạy trên thread của scheduler)
    // ------------------------------------------------------------------

    private void connect() {
        MqttAsyncClient current = client;
        if (!running.get() || current == null || current.isConnected()) {
            return;
        }
        try {
            current.connect(buildOptions(), null, new IMqttActionListener() {
                @Override
                public void onSuccess(IMqttToken token) {
                    // connectComplete() sẽ được Paho gọi ngay sau đó -> subscribe tại đó
                }

                @Override
                public void onFailure(IMqttToken token, Throwable cause) {
                    scheduleReconnect("không kết nối được broker (" + describe(cause) + ")");
                }
            });
        } catch (MqttException e) {
            int reason = e.getReasonCode();
            if (reason == MqttException.REASON_CODE_CLIENT_CONNECTED
                    || reason == MqttException.REASON_CODE_CONNECT_IN_PROGRESS) {
                return; // đã/đang kết nối: không cần làm gì thêm
            }
            scheduleReconnect("lỗi khi bắt đầu kết nối (" + describe(e) + ")");
        }
    }

    private void scheduleReconnect(String reason) {
        if (!running.get()) {
            return;
        }
        long delay;
        synchronized (this) {
            delay = retryDelaySeconds;
            retryDelaySeconds = Math.min(retryDelaySeconds * 2, settings.retryMaxDelaySeconds());
        }
        logger.warning("MQTT: " + reason + " -> thử lại sau " + delay + " giây");
        try {
            scheduler.schedule(this::connect, delay, TimeUnit.SECONDS);
        } catch (RejectedExecutionException ignored) {
            // scheduler đã tắt vì plugin đang disable
        }
    }

    private MqttConnectOptions buildOptions() {
        MqttConnectOptions options = new MqttConnectOptions();
        options.setMqttVersion(MqttConnectOptions.MQTT_VERSION_3_1_1);
        options.setCleanSession(true);
        options.setAutomaticReconnect(false); // tự quản lý, xem Javadoc của lớp
        options.setMaxInflight(MAX_INFLIGHT);
        options.setKeepAliveInterval(settings.keepAliveSeconds());
        options.setConnectionTimeout(settings.connectionTimeoutSeconds());
        if (!settings.username().isEmpty()) {
            options.setUserName(settings.username());
            options.setPassword(settings.password().toCharArray());
        }
        return options;
    }

    private void subscribeAll() {
        MqttAsyncClient current = client;
        List<TopicRouter.Subscription> subscriptions = router.subscriptions();
        if (current == null || subscriptions.isEmpty()) {
            return;
        }
        String[] filters = new String[subscriptions.size()];
        int[] qos = new int[subscriptions.size()];
        for (int i = 0; i < filters.length; i++) {
            filters[i] = subscriptions.get(i).topicFilter();
            qos[i] = subscriptions.get(i).qos();
        }
        try {
            current.subscribe(filters, qos, null, new IMqttActionListener() {
                @Override
                public void onSuccess(IMqttToken token) {
                    int[] granted = token.getGrantedQos();
                    for (int i = 0; i < filters.length; i++) {
                        boolean rejected = granted != null && i < granted.length && granted[i] == SUBACK_FAILURE;
                        if (rejected) {
                            logger.severe("MQTT: broker TỪ CHỐI subscribe '" + filters[i] + "' (kiểm tra ACL)");
                        } else {
                            logger.info("MQTT: đã subscribe '" + filters[i] + "'");
                        }
                    }
                }

                @Override
                public void onFailure(IMqttToken token, Throwable cause) {
                    logger.severe("MQTT: subscribe thất bại (" + describe(cause) + ")");
                }
            });
        } catch (MqttException e) {
            logger.log(Level.SEVERE, "MQTT: không gửi được yêu cầu subscribe", e);
        }
    }

    // ------------------------------------------------------------------
    // Callback của Paho (chạy trên thread nội bộ của Paho)
    // ------------------------------------------------------------------

    @Override
    public void connectComplete(boolean reconnect, String serverURI) {
        synchronized (this) {
            retryDelaySeconds = settings.retryInitialDelaySeconds();
        }
        logger.info("MQTT: " + (everConnected ? "đã KẾT NỐI LẠI tới " : "đã kết nối tới ") + serverURI);
        everConnected = true;
        subscribeAll();
    }

    @Override
    public void connectionLost(Throwable cause) {
        scheduleReconnect("mất kết nối (" + describe(cause) + ")");
    }

    @Override
    public void messageArrived(String topic, MqttMessage message) {
        try {
            router.dispatch(new MqttHandler.Message(topic, message.getPayload(), message.getQos(),
                    message.isRetained(), message.isDuplicate()));
        } catch (RuntimeException e) {
            // Phòng thủ thêm một lớp: exception thoát ra khỏi đây sẽ làm Paho ngắt kết nối
            logger.log(Level.SEVERE, "MQTT: lỗi không mong đợi khi điều hướng topic '" + topic + "'", e);
        }
    }

    @Override
    public void deliveryComplete(IMqttDeliveryToken token) {
        // Kết quả gửi của từng bản tin đã được xử lý trong listener của publish()
    }

    private static String describe(Throwable error) {
        if (error == null) {
            return "không rõ nguyên nhân";
        }
        Throwable root = error;
        while (root.getCause() != null && root.getCause() != root) {
            root = root.getCause();
        }
        String message = error.getMessage();
        if (root != error && root.getMessage() != null) {
            message = (message == null ? "" : message + ": ") + root.getMessage();
        }
        return message == null ? error.getClass().getSimpleName() : message;
    }
}

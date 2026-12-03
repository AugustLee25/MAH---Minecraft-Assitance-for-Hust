// File: mqtt-plugin/src/main/java/vn/hust/plugin/MyMqttPlugin.java
package vn.hust.plugin;

import org.bukkit.command.PluginCommand;
import org.bukkit.command.TabExecutor;
import org.bukkit.plugin.java.JavaPlugin;

import java.util.logging.Level;

/**
 * Lớp chính (composition root): chỉ khởi tạo và "lắp ráp" các thành phần, không chứa nghiệp vụ.
 *
 * <pre>
 * Worker Python ──publish──► Mosquitto ──► MqttService ──► TopicRouter ──► BreakingNewsHandler ──► người chơi
 *       ▲                                      │                     ├──► CourseLookupHandler ──► người chơi
 *       │                                      │                     ├──► BoardHandler ──► TextDisplay (bảng tin)
 *       │                                      │                     ├──► HallOfFameHandler ──► bản đồ ảnh
 *       │                                      │                     └──► AiHandler ──► câu trả lời trong chat
 *       └──── .../course/req, .../halloffame/req, .../ai/req ◄── publish ──┘ ◄── /hocphan, /vinhdanh, /hoidap
 * </pre>
 */
public final class MyMqttPlugin extends JavaPlugin {

    /** Định danh server này; Worker trả kết quả tra cứu vào {@code minecraft/hust/v1/course/res/<SERVER_ID>}. */
    public static final String SERVER_ID = "server-paper-1";

    private MqttService mqttService;

    @Override
    public void onEnable() {
        // 1) Cấu hình: tạo plugins/MyMqttPlugin/config.yml nếu chưa có, rồi kiểm tra hợp lệ
        saveDefaultConfig();
        PluginSettings settings;
        try {
            settings = PluginSettings.from(getConfig());
        } catch (IllegalArgumentException e) {
            getLogger().severe("config.yml không hợp lệ: " + e.getMessage());
            getServer().getPluginManager().disablePlugin(this);
            return;
        }

        // 2) Dịch vụ nghiệp vụ
        SubscriptionService subscriptions =
                new SubscriptionService(this, settings.news().defaultSubscription());
        BreakingNewsRenderer renderer = new BreakingNewsRenderer(settings.news());
        CourseRenderer courseRenderer = new CourseRenderer();
        CourseLookupHandler courseLookup = new CourseLookupHandler(this, courseRenderer);
        BoardHandler board = new BoardHandler(this);
        HallOfFameMaps halloffameMaps = new HallOfFameMaps(this);
        halloffameMaps.restoreRenderers();      // bản đồ đã cấp trước đây vẫn hiện ảnh sau khi khởi động lại
        HallOfFameHandler halloffame = new HallOfFameHandler(this, halloffameMaps);
        AiHandler ai = new AiHandler(this);

        // 3) Router + handler. Thêm tính năng mới = thêm một dòng register(...)
        TopicRouter router = new TopicRouter(getLogger());
        router.register(new BreakingNewsHandler(this, settings.news(), subscriptions, renderer));
        router.register(courseLookup);
        router.register(board);
        router.register(halloffame);
        router.register(ai);
        // Dọn bảng thừa khi chunk chứa nó được nạp (bảng đã xóa / đã dời chỗ)
        getServer().getPluginManager().registerEvents(board, this);

        // 4) Kết nối MQTT (bất đồng bộ, không làm chậm quá trình khởi động server)
        mqttService = new MqttService(settings.mqtt(), router, getLogger());
        try {
            mqttService.start();
        } catch (Exception e) {
            getLogger().log(Level.SEVERE, "Không khởi tạo được MQTT client", e);
            getServer().getPluginManager().disablePlugin(this);
            return;
        }

        // 5) Lệnh cho người chơi
        registerCommand("hustnews", new NewsCommand(subscriptions, settings.news(), mqttService));
        registerCommand("hocphan", new CourseCommand(courseLookup, courseRenderer, mqttService, SERVER_ID,
                getLogger()));
        registerCommand("vinhdanh", new HallOfFameCommand(halloffame, mqttService, SERVER_ID, getLogger()));
        registerCommand("hoidap", new AiCommand(ai, mqttService, SERVER_ID, getLogger()));

        getLogger().info("MyMqttPlugin đã sẵn sàng (serverId=" + SERVER_ID + ").");
    }

    @Override
    public void onDisable() {
        if (mqttService != null) {
            mqttService.stop();
            mqttService = null;
        }
    }

    private void registerCommand(String name, TabExecutor executor) {
        PluginCommand command = getCommand(name);
        if (command == null) {
            getLogger().severe("Thiếu khai báo lệnh '" + name + "' trong plugin.yml");
            return;
        }
        command.setExecutor(executor);
        command.setTabCompleter(executor);
    }
}

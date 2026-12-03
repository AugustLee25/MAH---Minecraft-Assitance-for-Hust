// File: mqtt-plugin/src/main/java/vn/hust/plugin/CourseCommand.java
package vn.hust.plugin;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.format.NamedTextColor;
import org.bukkit.command.Command;
import org.bukkit.command.CommandSender;
import org.bukkit.command.TabExecutor;
import org.bukkit.entity.Player;

import java.util.List;
import java.util.Objects;
import java.util.UUID;
import java.util.logging.Logger;

/**
 * Lệnh {@code /hocphan <mã môn>}: gửi yêu cầu tra cứu tới Worker qua MQTT.
 *
 * <pre>
 * /hocphan IT3100          tra theo mã học phần (ưu tiên khớp đúng mã)
 * /hocphan lập trình       tìm gần đúng theo chuỗi bất kỳ (API tìm trên mọi cột), lấy kết quả đầu tiên
 * </pre>
 *
 * <p>Lệnh chỉ gửi yêu cầu rồi trả về ngay; kết quả do {@link CourseLookupHandler} hiển thị khi
 * Worker trả lời (hoặc báo lỗi sau {@link CourseLookupHandler#TIMEOUT_SECONDS} giây).</p>
 */
public final class CourseCommand implements TabExecutor {

    private static final int MIN_QUERY_LENGTH = 2;
    private static final int MAX_QUERY_LENGTH = 40;

    private final CourseLookupHandler lookup;
    private final CourseRenderer renderer;
    private final MqttService mqtt;
    private final String serverId;
    private final Logger logger;
    // disableHtmlEscaping: giữ nguyên ký tự như '=' '<' trong JSON cho dễ đọc log
    private final Gson gson = new GsonBuilder().disableHtmlEscaping().create();

    public CourseCommand(CourseLookupHandler lookup, CourseRenderer renderer, MqttService mqtt,
                         String serverId, Logger logger) {
        this.lookup = Objects.requireNonNull(lookup, "lookup");
        this.renderer = Objects.requireNonNull(renderer, "renderer");
        this.mqtt = Objects.requireNonNull(mqtt, "mqtt");
        this.serverId = Objects.requireNonNull(serverId, "serverId");
        this.logger = Objects.requireNonNull(logger, "logger");
    }

    @Override
    public boolean onCommand(CommandSender sender, Command command, String label, String[] args) {
        if (!(sender instanceof Player player)) {
            // Kết quả được gửi theo UUID người chơi, console không nhận được
            sender.sendMessage(renderer.error("Lệnh này chỉ dành cho người chơi."));
            return true;
        }
        if (args.length == 0) {
            sendUsage(player, label);
            return true;
        }

        // Chuẩn hóa (bỏ ký tự vô hình, NBSP -> ' ', NFC) TRƯỚC khi đếm độ dài; dùng chung với /hoidap
        String query = Models.normalizeQuery(String.join(" ", args));
        if (query.length() < MIN_QUERY_LENGTH || query.length() > MAX_QUERY_LENGTH) {
            player.sendMessage(renderer.error("Từ khóa phải dài từ " + MIN_QUERY_LENGTH + " đến "
                    + MAX_QUERY_LENGTH + " ký tự."));
            return true;
        }
        if (!mqtt.isConnected()) {
            player.sendMessage(renderer.error("Hệ thống tra cứu đang mất kết nối, hãy thử lại sau."));
            return true;
        }
        UUID playerUuid = player.getUniqueId();
        if (lookup.hasPending(playerUuid)) {
            player.sendMessage(renderer.error("Bạn còn một yêu cầu đang chờ kết quả, hãy đợi giây lát."));
            return true;
        }

        String reqId = UUID.randomUUID().toString();
        String json = gson.toJson(new Models.CourseRequest(reqId, playerUuid.toString(), query, serverId));

        lookup.track(reqId, playerUuid); // lưu vào pendingRequests TRƯỚC khi publish
        try {
            mqtt.publish(CourseLookupHandler.REQUEST_TOPIC, json, CourseLookupHandler.QOS);
        } catch (RuntimeException e) {
            lookup.cancel(reqId);
            logger.warning("[Course] Không gửi được yêu cầu reqId=" + reqId + ": " + e.getMessage());
            player.sendMessage(renderer.error("Không gửi được yêu cầu tra cứu, hãy thử lại sau."));
            return true;
        }
        logger.info("[Course] " + player.getName() + " tra cứu \"" + query + "\" (reqId=" + reqId + ")");
        player.sendMessage(renderer.loading(query));
        return true;
    }

    private void sendUsage(Player player, String label) {
        player.sendMessage(CourseRenderer.PREFIX.append(Component.text("Cách dùng:", NamedTextColor.YELLOW)));
        player.sendMessage(Component.text(" /" + label + " <mã học phần>  - ví dụ: /" + label + " IT3100",
                NamedTextColor.GRAY));
        player.sendMessage(Component.text(" /" + label + " <từ khóa>  - tìm gần đúng, hiện kết quả đầu tiên",
                NamedTextColor.GRAY));
    }

    @Override
    public List<String> onTabComplete(CommandSender sender, Command command, String alias, String[] args) {
        return List.of(); // không gợi ý tên người chơi như mặc định của Bukkit
    }
}

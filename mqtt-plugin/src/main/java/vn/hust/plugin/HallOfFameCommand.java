// File: mqtt-plugin/src/main/java/vn/hust/plugin/HallOfFameCommand.java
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
import java.util.Locale;
import java.util.Objects;
import java.util.UUID;
import java.util.logging.Logger;

/**
 * Lệnh {@code /vinhdanh <mssv>}: xin ảnh sinh viên từ Worker và nhận về một bản đồ ảnh.
 *
 * <p>Lệnh chỉ gửi yêu cầu rồi trả về ngay; bản đồ do {@link HallOfFameHandler} trao khi Worker trả lời
 * (hoặc báo lỗi sau {@link HallOfFameHandler#TIMEOUT_SECONDS} giây).</p>
 */
public final class HallOfFameCommand implements TabExecutor {

    private final HallOfFameHandler handler;
    private final MqttService mqtt;
    private final String serverId;
    private final Logger logger;
    // disableHtmlEscaping: giữ nguyên ký tự như '=' '<' trong JSON cho dễ đọc log
    private final Gson gson = new GsonBuilder().disableHtmlEscaping().create();

    public HallOfFameCommand(HallOfFameHandler handler, MqttService mqtt, String serverId, Logger logger) {
        this.handler = Objects.requireNonNull(handler, "handler");
        this.mqtt = Objects.requireNonNull(mqtt, "mqtt");
        this.serverId = Objects.requireNonNull(serverId, "serverId");
        this.logger = Objects.requireNonNull(logger, "logger");
    }

    @Override
    public boolean onCommand(CommandSender sender, Command command, String label, String[] args) {
        if (!(sender instanceof Player player)) {
            // Bản đồ được trao theo UUID người chơi, console không nhận được
            sender.sendMessage(error("Lệnh này chỉ dành cho người chơi."));
            return true;
        }
        if (args.length != 1) {
            player.sendMessage(HallOfFameHandler.PREFIX
                    .append(Component.text("Cách dùng: /" + label + " <mã số sinh viên>", NamedTextColor.YELLOW)));
            player.sendMessage(Component.text(" ví dụ: /" + label + " 20235686", NamedTextColor.GRAY));
            return true;
        }

        String mssv = Models.clean(args[0]).toUpperCase(Locale.ROOT);
        if (!HallOfFameMaps.STUDENT_ID.matcher(mssv).matches()) {
            player.sendMessage(error("Mã số sinh viên chỉ gồm chữ và số, dài 4-15 ký tự."));
            return true;
        }
        if (!mqtt.isConnected()) {
            player.sendMessage(error("Hệ thống vinh danh đang mất kết nối, hãy thử lại sau."));
            return true;
        }
        UUID playerUuid = player.getUniqueId();
        if (handler.hasPending(playerUuid)) {
            player.sendMessage(error("Bạn còn một yêu cầu đang chờ kết quả, hãy đợi giây lát."));
            return true;
        }

        String reqId = UUID.randomUUID().toString();
        String json = gson.toJson(new Models.HallOfFameRequest(reqId, playerUuid.toString(), mssv, serverId));

        handler.track(reqId, playerUuid);   // ghi nhận TRƯỚC khi publish
        try {
            mqtt.publish(HallOfFameHandler.REQUEST_TOPIC, json, HallOfFameHandler.QOS);
        } catch (RuntimeException e) {
            handler.cancel(reqId);
            logger.warning("[HallOfFame] Không gửi được yêu cầu reqId=" + reqId + ": " + e.getMessage());
            player.sendMessage(error("Không gửi được yêu cầu vinh danh, hãy thử lại sau."));
            return true;
        }
        logger.info("[HallOfFame] " + player.getName() + " vinh danh " + mssv + " (reqId=" + reqId + ")");
        player.sendMessage(HallOfFameHandler.PREFIX
                .append(Component.text("⌛ Đang lấy ảnh của " + mssv + "...", NamedTextColor.GRAY)));
        return true;
    }

    private static Component error(String message) {
        return HallOfFameHandler.PREFIX.append(Component.text("✖ " + message, NamedTextColor.RED));
    }

    @Override
    public List<String> onTabComplete(CommandSender sender, Command command, String alias, String[] args) {
        return List.of(); // không gợi ý tên người chơi như mặc định của Bukkit
    }
}

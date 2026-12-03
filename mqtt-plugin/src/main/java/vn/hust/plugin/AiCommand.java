// File: mqtt-plugin/src/main/java/vn/hust/plugin/AiCommand.java
package vn.hust.plugin;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.minimessage.MiniMessage;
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
 * Lệnh {@code /hoidap <câu hỏi>}: hỏi trợ lý ảo HUST (Google Gemini) qua MQTT.
 *
 * <p>Lệnh chỉ gửi yêu cầu rồi trả về ngay; câu trả lời do {@link AiHandler} in ra khi Worker trả lời
 * (hoặc báo lỗi sau {@link AiHandler#TIMEOUT_SECONDS} giây). Cơ chế chờ/timeout dùng chung
 * {@link PendingRequests} giống {@code /hocphan}.</p>
 */
public final class AiCommand implements TabExecutor {

    private static final int MIN_QUERY_LENGTH = 3;
    private static final int MAX_QUERY_LENGTH = 200;
    private static final MiniMessage MINI_MESSAGE = MiniMessage.miniMessage();

    private final AiHandler handler;
    private final MqttService mqtt;
    private final String serverId;
    private final Logger logger;
    // disableHtmlEscaping: giữ nguyên ký tự như '=' '<' trong JSON cho dễ đọc log
    private final Gson gson = new GsonBuilder().disableHtmlEscaping().create();

    public AiCommand(AiHandler handler, MqttService mqtt, String serverId, Logger logger) {
        this.handler = Objects.requireNonNull(handler, "handler");
        this.mqtt = Objects.requireNonNull(mqtt, "mqtt");
        this.serverId = Objects.requireNonNull(serverId, "serverId");
        this.logger = Objects.requireNonNull(logger, "logger");
    }

    @Override
    public boolean onCommand(CommandSender sender, Command command, String label, String[] args) {
        if (!(sender instanceof Player player)) {
            // Câu trả lời được gửi theo UUID người chơi, console không nhận được
            sender.sendMessage(error("Lệnh này chỉ dành cho người chơi."));
            return true;
        }
        if (args.length == 0) {
            player.sendMessage(prefix().append(Component.text("Cách dùng: /" + label + " <câu hỏi>",
                    NamedTextColor.YELLOW)));
            player.sendMessage(Component.text(" ví dụ: /" + label + " Học phần IT3100 học những gì?",
                    NamedTextColor.GRAY));
            return true;
        }

        // Chuẩn hóa (bỏ ký tự vô hình, NBSP -> ' ', NFC) TRƯỚC khi đếm độ dài, giống /hocphan và worker:
        // bộ gõ "Unicode tổ hợp" gửi dạng NFD nên mỗi chữ có dấu chiếm 2-3 char, đếm thẳng sẽ từ chối nhầm
        String query = Models.normalizeQuery(String.join(" ", args));
        if (query.length() < MIN_QUERY_LENGTH || query.length() > MAX_QUERY_LENGTH) {
            player.sendMessage(error("Câu hỏi phải dài từ " + MIN_QUERY_LENGTH + " đến " + MAX_QUERY_LENGTH
                    + " ký tự."));
            return true;
        }
        if (!mqtt.isConnected()) {
            player.sendMessage(error("Trợ lý ảo đang mất kết nối, hãy thử lại sau."));
            return true;
        }
        UUID playerUuid = player.getUniqueId();
        if (handler.hasPending(playerUuid)) {
            player.sendMessage(error("Bạn còn một câu hỏi đang chờ trả lời, hãy đợi giây lát."));
            return true;
        }

        String reqId = UUID.randomUUID().toString();
        String json = gson.toJson(new Models.AiRequest(reqId, playerUuid.toString(), query, serverId));

        handler.track(reqId, playerUuid);   // ghi nhận TRƯỚC khi publish
        try {
            mqtt.publish(AiHandler.REQUEST_TOPIC, json, AiHandler.QOS);
        } catch (RuntimeException e) {
            handler.cancel(reqId);
            logger.warning("[AI] Không gửi được câu hỏi reqId=" + reqId + ": " + e.getMessage());
            player.sendMessage(error("Không gửi được câu hỏi, hãy thử lại sau."));
            return true;
        }
        logger.info("[AI] " + player.getName() + " hỏi \"" + query + "\" (reqId=" + reqId + ")");
        player.sendMessage(prefix().append(Component.text("⌛ Đang hỏi trợ lý ảo...", NamedTextColor.GRAY)));
        return true;
    }

    private static Component prefix() {
        return MINI_MESSAGE.deserialize(AiHandler.PREFIX_MARKUP);
    }

    private static Component error(String message) {
        return prefix().append(Component.text("✖ " + message, NamedTextColor.RED));
    }

    @Override
    public List<String> onTabComplete(CommandSender sender, Command command, String alias, String[] args) {
        return List.of(); // không gợi ý tên người chơi như mặc định của Bukkit
    }
}

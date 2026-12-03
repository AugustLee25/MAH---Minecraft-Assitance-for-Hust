// File: mqtt-plugin/src/main/java/vn/hust/plugin/NewsCommand.java
package vn.hust.plugin;

import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.format.NamedTextColor;
import org.bukkit.command.Command;
import org.bukkit.command.CommandSender;
import org.bukkit.command.TabExecutor;
import org.bukkit.entity.Player;

import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Objects;
import java.util.Set;
import java.util.TreeSet;
import java.util.stream.Collectors;

/**
 * Lệnh {@code /hustnews} (alias {@code /news}, {@code /tintuc}) để người chơi tự lọc tin tức.
 *
 * <pre>
 * /hustnews                     xem đang nhận chuyên mục nào
 * /hustnews all                 nhận mọi chuyên mục
 * /hustnews off                 tắt tin thường (vẫn nhận TIN KHẨN)
 * /hustnews only hocbong daotao chỉ nhận các chuyên mục liệt kê
 * /hustnews add sukien          thêm chuyên mục
 * /hustnews remove sukien       bớt chuyên mục
 * </pre>
 */
public final class NewsCommand implements TabExecutor {

    private static final String PERMISSION_ADMIN = "hust.news.admin";
    private static final List<String> ACTIONS = List.of("status", "all", "off", "only", "add", "remove");
    private static final Component PREFIX = Component.text("[Tin tức HUST] ", NamedTextColor.GOLD);

    private final SubscriptionService subscriptions;
    private final PluginSettings.News settings;
    private final MqttService mqtt;

    public NewsCommand(SubscriptionService subscriptions, PluginSettings.News settings, MqttService mqtt) {
        this.subscriptions = Objects.requireNonNull(subscriptions, "subscriptions");
        this.settings = Objects.requireNonNull(settings, "settings");
        this.mqtt = Objects.requireNonNull(mqtt, "mqtt");
    }

    @Override
    public boolean onCommand(CommandSender sender, Command command, String label, String[] args) {
        String action = args.length == 0 ? "status" : args[0].toLowerCase(Locale.ROOT);

        if (!(sender instanceof Player player)) {
            // Console chỉ xem được trạng thái kết nối MQTT
            if (action.equals("status")) {
                sendMqttStatus(sender);
            } else {
                sender.sendMessage(error("Lệnh này chỉ dành cho người chơi."));
            }
            return true;
        }

        List<String> categoryArgs = args.length > 1 ? List.of(args).subList(1, args.length) : List.of();
        switch (action) {
            case "status" -> showStatus(player);
            case "all" -> {
                subscriptions.subscribeAll(player);
                showStatus(player);
            }
            case "off" -> {
                subscriptions.mute(player);
                showStatus(player);
            }
            case "only", "add", "remove" -> updateCategories(player, action, categoryArgs, label);
            default -> sendUsage(player, label);
        }
        return true;
    }

    private void updateCategories(Player player, String action, List<String> input, String label) {
        if (input.isEmpty()) {
            player.sendMessage(error("Thiếu chuyên mục. Ví dụ: /" + label + " " + action + " hocbong daotao"));
            return;
        }
        Set<String> requested = new LinkedHashSet<>();
        for (String argument : input) {
            for (String part : argument.split(",")) { // cho phép gõ "hocbong,daotao"
                String key = part.trim().toLowerCase(Locale.ROOT);
                if (key.isEmpty()) {
                    continue;
                }
                if (!settings.isKnownCategory(key)) {
                    player.sendMessage(error("Không có chuyên mục '" + key + "'. Hợp lệ: "
                            + String.join(", ", settings.categories().keySet())));
                    return;
                }
                requested.add(key);
            }
        }

        SubscriptionService.Subscription current = subscriptions.get(player);
        Set<String> result;
        switch (action) {
            case "only" -> result = requested;
            case "add" -> {
                if (current.all()) {
                    player.sendMessage(PREFIX.append(Component.text("Bạn đang nhận MỌI chuyên mục rồi.",
                            NamedTextColor.YELLOW)));
                    return;
                }
                result = new TreeSet<>(current.categories());
                result.addAll(requested);
            }
            default -> { // remove
                Collection<String> base = current.all() ? settings.categories().keySet() : current.categories();
                result = new TreeSet<>(base);
                result.removeAll(requested);
            }
        }
        subscriptions.setCategories(player, result);
        showStatus(player);
    }

    private void showStatus(Player player) {
        SubscriptionService.Subscription subscription = subscriptions.get(player);
        Component state;
        if (subscription.all()) {
            state = Component.text("TẤT CẢ chuyên mục", NamedTextColor.GREEN);
        } else if (subscription.muted()) {
            state = Component.text("ĐÃ TẮT (chỉ nhận TIN KHẨN)", NamedTextColor.RED);
        } else {
            state = Component.text(subscription.categories().stream()
                    .map(settings::categoryName)
                    .collect(Collectors.joining(", ")), NamedTextColor.AQUA);
        }
        player.sendMessage(PREFIX.append(Component.text("Đang nhận: ", NamedTextColor.GRAY)).append(state));

        String available = settings.categories().entrySet().stream()
                .map(entry -> entry.getKey() + " (" + entry.getValue() + ")")
                .collect(Collectors.joining(", "));
        player.sendMessage(Component.text("Chuyên mục: " + available, NamedTextColor.DARK_GRAY));

        if (player.hasPermission(PERMISSION_ADMIN)) {
            sendMqttStatus(player);
        }
    }

    private void sendMqttStatus(CommandSender sender) {
        boolean connected = mqtt.isConnected();
        sender.sendMessage(PREFIX
                .append(Component.text("MQTT " + mqtt.brokerUri() + ": ", NamedTextColor.GRAY))
                .append(connected
                        ? Component.text("ĐÃ KẾT NỐI", NamedTextColor.GREEN)
                        : Component.text("MẤT KẾT NỐI", NamedTextColor.RED)));
    }

    private void sendUsage(Player player, String label) {
        player.sendMessage(PREFIX.append(Component.text("Cách dùng:", NamedTextColor.YELLOW)));
        player.sendMessage(Component.text(" /" + label + "  - xem trạng thái", NamedTextColor.GRAY));
        player.sendMessage(Component.text(" /" + label + " all  - nhận mọi chuyên mục", NamedTextColor.GRAY));
        player.sendMessage(Component.text(" /" + label + " off  - chỉ nhận tin khẩn", NamedTextColor.GRAY));
        player.sendMessage(Component.text(" /" + label + " only|add|remove <chuyên mục...>", NamedTextColor.GRAY));
    }

    private static Component error(String message) {
        return PREFIX.append(Component.text(message, NamedTextColor.RED));
    }

    @Override
    public List<String> onTabComplete(CommandSender sender, Command command, String alias, String[] args) {
        if (args.length == 1) {
            return startingWith(ACTIONS, args[0]);
        }
        String action = args[0].toLowerCase(Locale.ROOT);
        if (action.equals("only") || action.equals("add") || action.equals("remove")) {
            return startingWith(settings.categories().keySet(), args[args.length - 1]);
        }
        return List.of();
    }

    private static List<String> startingWith(Collection<String> options, String prefix) {
        String lower = prefix.toLowerCase(Locale.ROOT);
        List<String> result = new ArrayList<>();
        for (String option : options) {
            if (option.startsWith(lower)) {
                result.add(option);
            }
        }
        return result;
    }
}

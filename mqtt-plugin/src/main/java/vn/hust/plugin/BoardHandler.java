// File: mqtt-plugin/src/main/java/vn/hust/plugin/BoardHandler.java
package vn.hust.plugin;

import com.google.gson.Gson;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.minimessage.MiniMessage;
import net.kyori.adventure.text.minimessage.tag.resolver.TagResolver;
import net.kyori.adventure.text.minimessage.tag.standard.StandardTags;
import net.kyori.adventure.text.serializer.gson.GsonComponentSerializer;
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer;
import org.bukkit.Bukkit;
import org.bukkit.Color;
import org.bukkit.Location;
import org.bukkit.NamespacedKey;
import org.bukkit.World;
import org.bukkit.entity.Display;
import org.bukkit.entity.Entity;
import org.bukkit.entity.TextDisplay;
import org.bukkit.event.EventHandler;
import org.bukkit.event.Listener;
import org.bukkit.event.world.EntitiesLoadEvent;
import org.bukkit.persistence.PersistentDataContainer;
import org.bukkit.persistence.PersistentDataType;
import org.bukkit.plugin.IllegalPluginAccessException;
import org.bukkit.plugin.Plugin;

import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.UUID;
import java.util.function.Predicate;
import java.util.logging.Logger;

import static vn.hust.plugin.BreakingNewsRenderer.truncate;

/**
 * Handler cho topic {@code minecraft/hust/v1/news/board} (retained): MỘT bảng tin {@link TextDisplay} trong thế giới.
 *
 * <pre>
 *  [Thread MQTT]                                     [Main thread]
 *  payload rỗng ─────────────────────── runTask ──► xóa mọi TextDisplay có tag "hust_board"
 *  JSON ─► BoardMessage ─► dựng Component ─ runTask ──► tìm bảng quanh (x, y, z) bán kính 1.5
 *                                                       ├─ có: cập nhật chữ + kiểu
 *                                                       └─ chưa có: spawn TextDisplay mới
 *                                                     gỡ bảng do plugin tạo ở vị trí cũ (bảng đã được dời đi)
 * </pre>
 *
 * <p>Broker giữ bản tin retained và gửi lại sau mỗi lần plugin (kết nối lại và) subscribe, nên xử lý phải
 * idempotent: cùng một bản tin áp dụng nhiều lần vẫn chỉ có một bảng.</p>
 *
 * <p>Chỉ entity trong chunk đã nạp mới thấy được. Vì vậy trạng thái bảng mà broker yêu cầu ({@link BoardState})
 * được lưu vào PDC của world chính (còn sau khi khởi động lại), và {@link #onEntitiesLoad(EntitiesLoadEvent)}
 * dọn nốt bảng thừa khi chunk chứa nó nạp lên: bảng đã bị xóa, bảng ở vị trí cũ, bản trùng.</p>
 */
public final class BoardHandler implements MqttHandler, Listener {

    public static final String TOPIC = "minecraft/hust/v1/news/board";
    /** Scoreboard tag, trùng với script RCON cũ: {@code @e[type=text_display,tag=hust_board]}. */
    public static final String BOARD_TAG = "hust_board";

    private static final double SEARCH_RADIUS = 1.5;
    private static final int MAX_TITLE_LENGTH = 100;     // tính theo chữ hiển thị, không tính thẻ MiniMessage
    private static final int MAX_LINES = 20;
    private static final int MAX_LINE_LENGTH = 200;
    private static final int MAX_COMPONENT_JSON = 30_000; // text của TextDisplay (1.21.1) lưu thành chuỗi NBT < 64 KB
    // Giới hạn markup THÔ trước khi đưa vào MiniMessage: ~3000 thẻ lồng nhau (15 KB) đã làm tràn stack
    private static final int MAX_RAW_TITLE = 1_024;
    private static final int MAX_RAW_LINE = 2_048;
    private static final int MAX_PAYLOAD_CHARS = 65_536;
    private static final int LINE_WIDTH_PX = 250;         // mặc định 200: chữ dài xuống dòng sớm
    private static final int PAYLOAD_PREVIEW_LENGTH = 200;
    private static final Color GLASS_BACKGROUND = Color.fromARGB(150, 0, 0, 0);

    /**
     * MiniMessage cho dữ liệu từ bên ngoài: chỉ thẻ định dạng (màu, đậm/nghiêng..., gradient, rainbow, reset).
     * Thẻ khác (font, click, hover, selector, nbt...) và cả {@code <br>} được giữ nguyên dạng chữ,
     * nên một dòng không thể tự đẻ thêm dòng hay chèn hành động.
     */
    private static final MiniMessage CONTENT_MINI_MESSAGE = MiniMessage.builder()
            .tags(TagResolver.resolver(StandardTags.color(), StandardTags.decorations(), StandardTags.gradient(),
                    StandardTags.rainbow(), StandardTags.reset()))
            .build();
    /** MiniMessage cho chuỗi cuối cùng do plugin ghép: như trên + {@code <br>} (plugin tự chèn giữa các dòng). */
    private static final MiniMessage BOARD_MINI_MESSAGE = MiniMessage.builder()
            .tags(TagResolver.resolver(StandardTags.color(), StandardTags.decorations(), StandardTags.gradient(),
                    StandardTags.rainbow(), StandardTags.reset(), StandardTags.newline()))
            .build();
    private static final PlainTextComponentSerializer PLAIN = PlainTextComponentSerializer.plainText();

    private final Plugin plugin;
    private final Logger logger;
    private final NamespacedKey managedKey;              // PDC của entity: bảng do plugin tạo (được phép dời/gỡ)
    private final NamespacedKey stateKey;                // PDC của world chính: trạng thái bảng
    private final Gson gson = new Gson();

    /** Trạng thái bảng mà broker yêu cầu. Chỉ đọc/ghi trên main thread; null = chưa từng biết. */
    private BoardState state;

    /** Gọi trong onEnable (các world đã nạp): khôi phục trạng thái đã lưu và dọn bảng thừa đang nạp sẵn. */
    public BoardHandler(Plugin plugin) {
        this.plugin = Objects.requireNonNull(plugin, "plugin");
        this.logger = plugin.getLogger();
        this.managedKey = new NamespacedKey(plugin, "board");
        this.stateKey = new NamespacedKey(plugin, "board_state");
        this.state = loadState();
        if (state != null) {
            removeBoards(display -> isStale(display, state));
        }
    }

    @Override
    public String topicFilter() {
        return TOPIC;
    }

    // ------------------------------------------------------------------
    // Thread MQTT: chỉ parse và dựng Component (bất biến), không đụng tới thế giới
    // ------------------------------------------------------------------
    @Override
    public void handle(Message message) {
        String json = message.payloadAsString();
        if (json.isBlank()) {
            // Payload rỗng = bản tin retained đã bị xóa trên broker -> gỡ bảng
            runOnMainThread(this::clearBoards);
            return;
        }
        if (json.length() > MAX_PAYLOAD_CHARS) {
            logger.warning("[Board] Payload quá lớn (" + json.length() + " ký tự) -> bỏ qua");
            return;
        }
        Models.BoardMessage board = parse(json);
        if (board == null) {
            return;
        }
        Component text;
        try {
            text = render(board);
        } catch (StackOverflowError e) {
            // Không để Error thoát ra Paho: Paho sẽ ngắt kết nối, rồi broker gửi lại đúng bản tin retained này
            logger.warning("[Board] Nội dung lồng thẻ quá sâu, không dựng được bảng -> bỏ qua");
            return;
        }
        runOnMainThread(() -> showBoard(board, text));
    }

    private Models.BoardMessage parse(String json) {
        try {
            JsonElement root = JsonParser.parseString(json);
            // Tọa độ là bắt buộc: thiếu "y" mà để Gson gán 0 sẽ chôn bảng xuống đất và gỡ bảng đang hiển thị
            if (!root.isJsonObject() || !hasNumber(root.getAsJsonObject(), "x")
                    || !hasNumber(root.getAsJsonObject(), "y") || !hasNumber(root.getAsJsonObject(), "z")) {
                logger.warning("[Board] Thiếu tọa độ x/y/z dạng số -> bỏ qua. Payload: " + preview(json));
                return null;
            }
            Models.BoardMessage board = gson.fromJson(root, Models.BoardMessage.class);
            if (board == null || !board.isValid()) {
                logger.warning("[Board] Thiếu 'world', tọa độ không hợp lệ hoặc không có nội dung -> bỏ qua. Payload: "
                        + preview(json));
                return null;
            }
            return board;
        } catch (RuntimeException e) {
            logger.warning("[Board] JSON không hợp lệ (" + e.getMessage() + "). Payload: " + preview(json));
            return null;
        }
    }

    private static boolean hasNumber(JsonObject object, String key) {
        JsonElement value = object.get(key);
        return value != null && value.isJsonPrimitive() && value.getAsJsonPrimitive().isNumber();
    }

    /**
     * Tiêu đề bọc {@code <red><bold>}, các dòng nối bằng {@code <br><reset>} rồi deserialize bằng MiniMessage.
     * Từng đoạn (tiêu đề, mỗi dòng) được chuẩn hóa TRƯỚC khi ghép: parse riêng rồi serialize lại thành markup
     * cân bằng, nên dấu {@code \} ở cuối, thẻ chưa đóng hay dấu nháy lẻ không thể nuốt/dính sang dòng khác.
     */
    static Component render(Models.BoardMessage board) {
        List<String> parts = new ArrayList<>();
        if (!board.title().isEmpty()) {
            parts.add("<red><bold>" + normalize(board.title(), MAX_TITLE_LENGTH, MAX_RAW_TITLE) + "</bold></red>");
        }
        List<String> lines = board.lines();
        for (String line : lines.subList(0, Math.min(lines.size(), MAX_LINES))) {
            parts.add("<reset>" + normalize(line, MAX_LINE_LENGTH, MAX_RAW_LINE));
        }
        if (lines.size() > MAX_LINES) {
            parts.add("<reset><gray><italic>(+" + (lines.size() - MAX_LINES) + " dòng)</italic></gray>");
        }
        Component text = BOARD_MINI_MESSAGE.deserialize(String.join("<br>", parts));
        if (GsonComponentSerializer.gson().serialize(text).length() <= MAX_COMPONENT_JSON) {
            return text;
        }
        // Quá nhiều gradient/rainbow: giữ chữ, bỏ màu (bản lưu NBT của 1.21.1 giới hạn 64 KB)
        List<String> plain = new ArrayList<>();
        for (String part : parts) {
            plain.add(literal(PLAIN.serialize(CONTENT_MINI_MESSAGE.deserialize(part))));
        }
        return BOARD_MINI_MESSAGE.deserialize(String.join("<br>", plain));
    }

    /**
     * Markup cân bằng của một đoạn. Quá dài (markup thô, hoặc chữ hiển thị) thì cắt và hiển thị nguyên văn,
     * bỏ định dạng của riêng đoạn đó; mọi ký tự đặc biệt đều được escape nên không thể ảnh hưởng đoạn khác.
     */
    private static String normalize(String markup, int maxVisibleLength, int maxRawLength) {
        if (markup.length() > maxRawLength) {
            return literal(truncate(markup, maxVisibleLength));    // không parse: tránh tràn stack
        }
        Component parsed = CONTENT_MINI_MESSAGE.deserialize(markup);
        String visible = PLAIN.serialize(parsed);
        if (visible.length() > maxVisibleLength) {
            return literal(truncate(visible, maxVisibleLength));
        }
        return CONTENT_MINI_MESSAGE.serialize(parsed);
    }

    /** Markup hiển thị đúng nguyên văn chuỗi (serializer escape mọi '<' và '\'). */
    private static String literal(String text) {
        return CONTENT_MINI_MESSAGE.serialize(Component.text(text));
    }

    private void runOnMainThread(Runnable task) {
        if (!plugin.isEnabled()) {
            return;
        }
        try {
            Bukkit.getScheduler().runTask(plugin, task);
        } catch (IllegalPluginAccessException e) {
            // Plugin vừa bị tắt giữa chừng -> bỏ qua
        }
    }

    // ------------------------------------------------------------------
    // Main thread: thao tác với entity
    // ------------------------------------------------------------------

    private void showBoard(Models.BoardMessage board, Component text) {
        World world = Bukkit.getWorld(board.world());
        if (world == null) {
            logger.warning("[Board] Không có world '" + board.world() + "' -> không hiển thị bảng tin");
            return;
        }
        Location location = new Location(world, board.x(), board.y(), board.z());
        int chunkX = location.getBlockX() >> 4;
        int chunkZ = location.getBlockZ() >> 4;
        if (!world.isChunkGenerated(chunkX, chunkZ)) {
            // Sinh chunk mới trên main thread gây giật lag (thường do gõ nhầm tọa độ)
            logger.warning(String.format("[Board] Vị trí (%.1f, %.1f, %.1f) thuộc vùng chưa được tạo trong world %s"
                    + " -> bỏ qua (hãy đặt bảng ở nơi đã có người đi qua)", board.x(), board.y(), board.z(),
                    world.getName()));
            return;
        }
        // Nạp chunk (đọc từ đĩa nếu cần). Việc này có thể phát EntitiesLoadEvent ngay tại đây; phần gỡ bảng
        // thừa ở onEntitiesLoad sẽ xét lại theo trạng thái MỚI nên không gỡ nhầm bảng được chọn bên dưới.
        world.getChunkAt(chunkX, chunkZ);

        List<TextDisplay> existing = new ArrayList<>();
        for (TextDisplay display : world.getNearbyEntitiesByType(TextDisplay.class, location, SEARCH_RADIUS)) {
            if (isBoard(display)) {
                existing.add(display);
            }
        }
        TextDisplay display;
        boolean created = existing.isEmpty();
        if (created) {
            // Cấu hình trong Consumer: entity xuất hiện với đúng giao diện ngay từ tick đầu tiên
            display = world.spawn(location, TextDisplay.class, spawned -> {
                spawned.addScoreboardTag(BOARD_TAG);
                applyStyle(spawned, text);
            });
            if (!display.isValid()) {
                logger.warning("[Board] Không spawn được TextDisplay (EntitySpawnEvent bị plugin khác hủy?)"
                        + " -> giữ nguyên bảng cũ");
                return;
            }
        } else {
            display = existing.get(0);
            existing.subList(1, existing.size()).forEach(Entity::remove);   // bản trùng
            display.teleport(location);
            applyStyle(display, text);
        }
        display.getPersistentDataContainer().set(managedKey, PersistentDataType.BYTE, (byte) 1);
        setState(BoardState.at(location, display.getUniqueId()));

        BoardState current = state;
        int moved = removeBoards(other -> isManaged(other) && isStale(other, current));
        logger.info(String.format("[Board] %s bảng tin tại %s (%.1f, %.1f, %.1f): %d dòng%s",
                created ? "Đã tạo" : "Đã cập nhật", world.getName(), board.x(), board.y(), board.z(),
                board.lines().size(), moved > 0 ? ", gỡ " + moved + " bảng ở vị trí cũ" : ""));
    }

    private void clearBoards() {
        setState(BoardState.CLEARED);
        int removed = removeBoards(display -> true);
        logger.info("[Board] Đã xóa " + removed + " bảng tin đang hiển thị (bản tin retained đã bị xóa);"
                + " bảng ở vùng chưa nạp sẽ được gỡ khi vùng đó nạp lên");
    }

    /** Gỡ các bảng (có tag hust_board) đang nạp ở mọi world thỏa điều kiện. */
    private int removeBoards(Predicate<TextDisplay> condition) {
        int removed = 0;
        for (World world : Bukkit.getWorlds()) {
            for (TextDisplay display : world.getEntitiesByClass(TextDisplay.class)) {
                if (isBoard(display) && condition.test(display)) {
                    display.remove();
                    removed++;
                }
            }
        }
        return removed;
    }

    /** Chunk vừa nạp entity: dọn bảng không còn đúng với trạng thái hiện tại (gỡ ở tick sau cho an toàn). */
    @EventHandler
    public void onEntitiesLoad(EntitiesLoadEvent event) {
        BoardState current = state;
        if (current == null) {
            return; // chưa từng nhận bản tin nào: chưa biết bảng nào là thừa
        }
        List<TextDisplay> candidates = new ArrayList<>();
        for (Entity entity : event.getEntities()) {
            if (entity instanceof TextDisplay display && isBoard(display) && isStale(display, current)) {
                candidates.add(display);
            }
        }
        if (!candidates.isEmpty()) {
            // Xét lại theo trạng thái LÚC GỠ: event có thể phát ngay trong showBoard (getChunkAt), trước khi
            // showBoard chọn chính entity này làm bảng hiện tại
            runOnMainThread(() -> {
                BoardState now = state;
                candidates.stream()
                        .filter(Entity::isValid)
                        .filter(display -> now != null && isStale(display, now))
                        .forEach(Entity::remove);
            });
        }
    }

    /** Bảng thừa so với trạng thái: đã xóa bảng, hoặc không phải bảng hiện tại mà là bảng của plugin / bản trùng. */
    private boolean isStale(TextDisplay display, BoardState current) {
        if (current.cleared()) {
            return true;
        }
        return !display.getUniqueId().equals(current.displayId())
                && (isManaged(display) || current.isNear(display.getLocation()));
    }

    private static void applyStyle(TextDisplay display, Component text) {
        display.text(text);
        display.setBillboard(Display.Billboard.CENTER);     // luôn quay mặt về phía người chơi
        display.setDefaultBackground(false);
        display.setBackgroundColor(GLASS_BACKGROUND);       // kính mờ đen
        display.setShadowed(true);
        display.setSeeThrough(false);
        display.setAlignment(TextDisplay.TextAlignment.CENTER);
        display.setLineWidth(LINE_WIDTH_PX);
    }

    private static boolean isBoard(Entity entity) {
        return entity.getScoreboardTags().contains(BOARD_TAG);
    }

    private boolean isManaged(Entity entity) {
        return entity.getPersistentDataContainer().has(managedKey, PersistentDataType.BYTE);
    }

    // ------------------------------------------------------------------
    // Lưu trạng thái vào PDC của world chính (lưu cùng dữ liệu world khi world được save: level.dat trên 1.21.1,
    // data/ của world trên Paper 26.x), để sau khi khởi động lại vẫn biết bảng nào là thừa, kể cả khi broker
    // không còn bản tin retained (đã bị xóa).
    // ------------------------------------------------------------------

    private void setState(BoardState newState) {
        state = newState;
        PersistentDataContainer container = mainWorldContainer();
        if (container != null) {
            container.set(stateKey, PersistentDataType.STRING, newState.encode());
        }
    }

    private BoardState loadState() {
        PersistentDataContainer container = mainWorldContainer();
        String saved = container == null ? null : container.get(stateKey, PersistentDataType.STRING);
        BoardState restored = BoardState.decode(saved);
        if (saved != null && restored == null) {
            logger.warning("[Board] Trạng thái bảng đã lưu không đọc được, bỏ qua: " + saved);
        }
        return restored;
    }

    private static PersistentDataContainer mainWorldContainer() {
        List<World> worlds = Bukkit.getWorlds();
        return worlds.isEmpty() ? null : worlds.get(0).getPersistentDataContainer();
    }

    private static String preview(String text) {
        String singleLine = text.replace('\n', ' ').replace('\r', ' ');
        return singleLine.length() <= PAYLOAD_PREVIEW_LENGTH
                ? singleLine
                : singleLine.substring(0, PAYLOAD_PREVIEW_LENGTH) + "...";
    }

    /**
     * Bảng mà broker đang yêu cầu.
     *
     * @param world     tên world; null = đã xóa bảng
     * @param displayId UUID của entity đang làm bảng
     */
    private record BoardState(String world, double x, double y, double z, UUID displayId) {

        static final BoardState CLEARED = new BoardState(null, 0, 0, 0, null);
        private static final String CLEARED_TEXT = "cleared";

        static BoardState at(Location location, UUID displayId) {
            return new BoardState(location.getWorld().getName(), location.getX(), location.getY(), location.getZ(),
                    displayId);
        }

        boolean cleared() {
            return world == null;
        }

        /** Cùng world và nằm trong hộp bán kính 1.5 block quanh vị trí bảng (giống phép tìm khi hiển thị). */
        boolean isNear(Location location) {
            return location.getWorld() != null && location.getWorld().getName().equals(world)
                    && Math.abs(location.getX() - x) <= SEARCH_RADIUS
                    && Math.abs(location.getY() - y) <= SEARCH_RADIUS
                    && Math.abs(location.getZ() - z) <= SEARCH_RADIUS;
        }

        /** "cleared" hoặc "world\tx\ty\tz\tuuid" (tên world không chứa tab). */
        String encode() {
            return cleared() ? CLEARED_TEXT : String.join("\t", world, Double.toString(x), Double.toString(y),
                    Double.toString(z), displayId.toString());
        }

        static BoardState decode(String text) {
            if (text == null) {
                return null;
            }
            if (text.equals(CLEARED_TEXT)) {
                return CLEARED;
            }
            String[] parts = text.split("\t");
            if (parts.length != 5) {
                return null;
            }
            try {
                return new BoardState(parts[0], Double.parseDouble(parts[1]), Double.parseDouble(parts[2]),
                        Double.parseDouble(parts[3]), UUID.fromString(parts[4]));
            } catch (IllegalArgumentException e) {
                return null;
            }
        }
    }
}

// File: mqtt-plugin/src/main/java/vn/hust/plugin/HallOfFameMaps.java
package vn.hust.plugin;

import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.format.NamedTextColor;
import net.kyori.adventure.text.format.TextDecoration;
import org.bukkit.Bukkit;
import org.bukkit.Material;
import org.bukkit.World;
import org.bukkit.configuration.ConfigurationSection;
import org.bukkit.configuration.file.YamlConfiguration;
import org.bukkit.entity.Player;
import org.bukkit.inventory.ItemStack;
import org.bukkit.inventory.meta.MapMeta;
import org.bukkit.map.MapCanvas;
import org.bukkit.map.MapRenderer;
import org.bukkit.map.MapView;
import org.bukkit.plugin.Plugin;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Objects;
import java.util.logging.Level;
import java.util.logging.Logger;
import java.util.regex.Pattern;

/**
 * Quản lý bản đồ ảnh của "Con đường danh dự": tạo/tái sử dụng {@link MapView}, vẽ ảnh, dựng vật phẩm.
 *
 * <p>Mỗi {@code Bukkit.createMap()} sinh một mã bản đồ MỚI và một file {@code world/data/map_<id>.dat} vĩnh
 * viễn. Vì vậy ánh xạ {@code mssv -> mapId} được lưu trong {@code plugins/MyMqttPlugin/halloffame/maps.yml}
 * và dùng lại cho những lần vinh danh sau: cập nhật ảnh mới cũng không đẻ thêm bản đồ rác.</p>
 *
 * <p>Renderer KHÔNG được server lưu lại, còn bản tin phản hồi thì {@code retain=false} nên sau khi khởi động
 * lại sẽ không có ai gửi ảnh nữa. Do đó 16.384 byte chỉ số màu của mỗi sinh viên cũng được lưu ra file
 * ({@code <mssv>.map}) và gắn lại renderer trong {@code onEnable} — bản đồ cũ trong rương vẫn hiện ảnh.</p>
 *
 * <p>Chỉ gọi trên main thread.</p>
 */
final class HallOfFameMaps {

    /** Mã số sinh viên hợp lệ: dùng làm khóa YAML và tên file, nên chỉ cho phép chữ và số. */
    static final Pattern STUDENT_ID = Pattern.compile("^[A-Za-z0-9]{4,15}$");

    private static final String MAPPING_SECTION = "maps";
    private static final int MAX_LORE_LINES = 6;
    /** Giữ lại nhiều nhất ngần này bản đồ trong cache; cũ hơn thì bỏ khỏi maps.yml và xóa file ảnh. */
    private static final int MAX_CACHED_MAPS = 200;

    private final Plugin plugin;
    private final Logger logger;
    private final File folder;
    private final File mappingFile;
    private final YamlConfiguration mapping;

    HallOfFameMaps(Plugin plugin) {
        this.plugin = Objects.requireNonNull(plugin, "plugin");
        this.logger = plugin.getLogger();
        this.folder = new File(plugin.getDataFolder(), "halloffame");
        this.mappingFile = new File(folder, "maps.yml");
        if (!folder.isDirectory() && !folder.mkdirs()) {
            logger.warning("[HallOfFame] Không tạo được thư mục " + folder + ", sẽ không nhớ được mã bản đồ");
        }
        this.mapping = YamlConfiguration.loadConfiguration(mappingFile);
    }

    /** onEnable: gắn lại renderer cho các bản đồ đã cấp trước đây (ảnh đọc từ file cache). */
    void restoreRenderers() {
        ConfigurationSection section = mapping.getConfigurationSection(MAPPING_SECTION);
        if (section == null) {
            return;
        }
        int restored = 0;
        for (String studentId : section.getKeys(false)) {
            byte[] pixels = readPixels(studentId);
            MapView view = savedView(studentId);
            if (pixels != null && view != null) {
                applyImage(view, pixels);
                restored++;
            }
        }
        if (restored > 0) {
            logger.info("[HallOfFame] Đã khôi phục ảnh cho " + restored + " bản đồ đã cấp trước đó");
        }
    }

    /**
     * Tạo vật phẩm bản đồ cho một thẻ vinh danh: dùng lại mã bản đồ cũ của sinh viên nếu có, vẽ ảnh mới,
     * đặt tên và mô tả.
     *
     * @param pixels đúng {@link HallOfFameHandler#MAP_BYTES} byte chỉ số màu (đã kiểm tra trước khi gọi)
     */
    ItemStack createItem(Models.HallOfFameCard card, byte[] pixels, World world) {
        MapView view = viewFor(card.studentId(), world);
        applyImage(view, pixels);
        writePixels(card.studentId(), pixels);

        ItemStack item = new ItemStack(Material.FILLED_MAP);
        if (item.getItemMeta() instanceof MapMeta meta) {
            meta.setMapView(view);
            meta.displayName(Component.text(displayName(card), NamedTextColor.GOLD)
                    .decoration(TextDecoration.ITALIC, false));
            meta.lore(lore(card));
            item.setItemMeta(meta);
        } else {
            logger.warning("[HallOfFame] Không đặt được thông tin cho vật phẩm bản đồ (MapMeta null?)");
        }
        return item;
    }

    private static String displayName(Models.HallOfFameCard card) {
        return card.name().isEmpty() ? "Sinh viên " + card.studentId() : card.name();
    }

    private static List<Component> lore(Models.HallOfFameCard card) {
        List<Component> lines = new ArrayList<>();
        lines.add(Component.text("MSSV: " + card.studentId(), NamedTextColor.GRAY)
                .decoration(TextDecoration.ITALIC, false));
        for (String achievement : card.achievements().subList(0, Math.min(card.achievements().size(), MAX_LORE_LINES))) {
            lines.add(Component.text("• " + achievement, NamedTextColor.YELLOW)
                    .decoration(TextDecoration.ITALIC, false));
        }
        lines.add(Component.text("Con đường danh dự — Virtual Campus HUST", NamedTextColor.DARK_GRAY)
                .decoration(TextDecoration.ITALIC, true));
        return lines;
    }

    /** Bản đồ của sinh viên: lấy lại theo mã đã lưu, không còn (hoặc thuộc world khác) thì tạo mới và ghi nhớ. */
    private MapView viewFor(String studentId, World world) {
        MapView saved = savedView(studentId);
        if (saved != null) {
            return saved;
        }
        MapView view = Bukkit.createMap(world);
        if (STUDENT_ID.matcher(studentId).matches()) {
            mapping.set(MAPPING_SECTION + "." + studentId + ".id", view.getId());
            mapping.set(MAPPING_SECTION + "." + studentId + ".world", world.getUID().toString());
            evictOldest();
            saveMapping();
        }
        return view;
    }

    /**
     * Bản đồ đã lưu cho mã số này, hoặc {@code null} nếu chưa có / không còn / thuộc world khác.
     *
     * <p>Kiểm tra world rất quan trọng: {@code maps.yml} nằm ngoài thư mục world, nên khi tạo lại world,
     * mã bản đồ cũ có thể đang thuộc về bản đồ của một người chơi khác — vẽ đè lên đó là mất dữ liệu của họ.</p>
     */
    private MapView savedView(String studentId) {
        int savedId = mapping.getInt(MAPPING_SECTION + "." + studentId + ".id", -1);
        if (savedId < 0) {
            return null;
        }
        MapView view = Bukkit.getMap(savedId);
        if (view == null) {
            logger.warning("[HallOfFame] Bản đồ #" + savedId + " của " + studentId + " không còn");
            return null;
        }
        String savedWorld = mapping.getString(MAPPING_SECTION + "." + studentId + ".world", "");
        World mapWorld = view.getWorld();
        if (mapWorld == null || !mapWorld.getUID().toString().equals(savedWorld)) {
            logger.warning("[HallOfFame] Bản đồ #" + savedId + " của " + studentId
                    + " thuộc world khác với lúc tạo -> không dùng lại");
            return null;
        }
        return view;
    }

    /** Cache chỉ giữ {@link #MAX_CACHED_MAPS} mục gần nhất (mục cũ nhất đứng đầu vì YAML giữ thứ tự thêm vào). */
    private void evictOldest() {
        ConfigurationSection section = mapping.getConfigurationSection(MAPPING_SECTION);
        if (section == null) {
            return;
        }
        List<String> keys = new ArrayList<>(section.getKeys(false));
        for (int i = 0; i < keys.size() - MAX_CACHED_MAPS; i++) {
            String oldest = keys.get(i);
            section.set(oldest, null);
            try {
                Files.deleteIfExists(pixelFile(oldest));
            } catch (IOException e) {
                logger.fine(() -> "[HallOfFame] Không xóa được ảnh cache của " + oldest + ": " + e.getMessage());
            }
            // Lưu ý: file world/data/map_<id>.dat của bản đồ cũ vẫn còn, Bukkit không có API xóa
            logger.info("[HallOfFame] Cache đầy (" + MAX_CACHED_MAPS + "): bỏ bản đồ đã lưu của " + oldest);
        }
    }

    /** Gỡ mọi renderer sẵn có (kể cả renderer địa hình mặc định) rồi vẽ ảnh. */
    private void applyImage(MapView view, byte[] pixels) {
        for (MapRenderer renderer : List.copyOf(view.getRenderers())) {
            view.removeRenderer(renderer);
        }
        view.addRenderer(new PortraitRenderer(pixels));
        view.setScale(MapView.Scale.NORMAL);
        view.setTrackingPosition(false);     // không hiện mũi tên vị trí người chơi
        view.setUnlimitedTracking(false);
        view.setLocked(true);                // khóa để server không vẽ đè địa hình
    }

    private void saveMapping() {
        try {
            mapping.save(mappingFile);
        } catch (IOException e) {
            logger.log(Level.WARNING, "[HallOfFame] Không ghi được " + mappingFile
                    + " -> lần sau có thể tạo bản đồ mới thay vì dùng lại", e);
        }
    }

    private void writePixels(String studentId, byte[] pixels) {
        if (!STUDENT_ID.matcher(studentId).matches()) {
            return;
        }
        try {
            Files.write(pixelFile(studentId), pixels);
        } catch (IOException e) {
            logger.log(Level.WARNING, "[HallOfFame] Không lưu được ảnh của " + studentId
                    + " -> bản đồ sẽ trắng sau khi khởi động lại server", e);
        }
    }

    private byte[] readPixels(String studentId) {
        if (!STUDENT_ID.matcher(studentId).matches()) {
            return null;
        }
        try {
            byte[] pixels = Files.readAllBytes(pixelFile(studentId));
            return pixels.length == HallOfFameHandler.MAP_BYTES ? pixels : null;
        } catch (IOException e) {
            return null;
        }
    }

    private Path pixelFile(String studentId) {
        return folder.toPath().resolve(studentId.toLowerCase(Locale.ROOT) + ".map");
    }

    /**
     * Vẽ 16.384 chỉ số màu lên bản đồ đúng MỘT lần (render() được gọi liên tục cho từng người xem).
     *
     * <p>{@code setPixel(x, y, byte)} tuy đã deprecated nhưng là cách duy nhất ghi thẳng chỉ số màu mà Worker
     * đã dither sẵn; {@code setPixelColor()} sẽ khớp màu lại một lần nữa, vừa chậm vừa làm hỏng kết quả dither.</p>
     */
    private static final class PortraitRenderer extends MapRenderer {

        private final byte[] pixels;
        private boolean drawn;

        private PortraitRenderer(byte[] pixels) {
            super(false);            // không phụ thuộc người xem: server chỉ vẽ một canvas dùng chung
            this.pixels = pixels;
        }

        @Override
        @SuppressWarnings("deprecation")
        public void render(MapView view, MapCanvas canvas, Player player) {
            if (drawn) {
                return;
            }
            for (int y = 0; y < HallOfFameHandler.MAP_SIZE; y++) {
                for (int x = 0; x < HallOfFameHandler.MAP_SIZE; x++) {
                    canvas.setPixel(x, y, pixels[y * HallOfFameHandler.MAP_SIZE + x]);
                }
            }
            drawn = true;
        }
    }
}

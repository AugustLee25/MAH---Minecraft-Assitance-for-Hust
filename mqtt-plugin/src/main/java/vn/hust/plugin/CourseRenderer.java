// File: mqtt-plugin/src/main/java/vn/hust/plugin/CourseRenderer.java
package vn.hust.plugin;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import net.kyori.adventure.key.Key;
import net.kyori.adventure.sound.Sound;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.JoinConfiguration;
import net.kyori.adventure.text.TextComponent;
import net.kyori.adventure.text.event.ClickEvent;
import net.kyori.adventure.text.event.HoverEvent;
import net.kyori.adventure.text.format.NamedTextColor;
import net.kyori.adventure.text.format.TextColor;
import net.kyori.adventure.text.format.TextDecoration;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import static vn.hust.plugin.BreakingNewsRenderer.truncate;
import static vn.hust.plugin.BreakingNewsRenderer.wrap;

/**
 * Dựng giao diện kết quả tra cứu học phần bằng Adventure API.
 *
 * <p>Đọc {@code data} của {@link Models.CourseResponse} một cách phòng thủ: trường thiếu hoặc sai kiểu
 * chỉ bị bỏ qua, không ném exception. Component bất biến nên dựng được trên thread MQTT.</p>
 *
 * <pre>
 * ▌ ✦ HỌC PHẦN IT3100  •  TCNTT
 * ▌ Lập trình hướng đối tượng                  (rê chuột: thẻ chi tiết | bấm: chép mã)
 * ▌ Object-Oriented Programming
 * ▌ Tín chỉ: 2  •  Học phí: 3 TC  •  2(2-1-0-4)
 * ▌ Điều kiện: IT1110E/IT3210                  (bấm vào mã để tra tiếp)
 * ▌ [Mục tiêu]  [Nội dung]  [Cây học phần ➜]  [Chép mã]
 * ▌ Kết quả khác: BIT3100  IT3100E  IT3100Q  IT3120  IT4082E  IT4100  (+9)
 * </pre>
 */
public final class CourseRenderer {

    public static final Component PREFIX = Component.text("[Học phần] ", NamedTextColor.GOLD);

    /** Lệnh tra cứu, dùng cho các mã bấm được trong khung chat. */
    private static final String LOOKUP_COMMAND = "/hocphan ";

    /** Mã học phần HUST trong chuỗi điều kiện, ví dụ IT3100, MI1111, SSH1111, IT3100E. */
    private static final Pattern COURSE_CODE_IN_TEXT = Pattern.compile("\\b[A-Z]{2,4}\\d{4}[A-Z]?\\b");
    /** Chỉ cho phép chữ và số khi ghép mã vào lệnh/clipboard (dữ liệu đến từ bên ngoài). */
    private static final Pattern SAFE_CODE = Pattern.compile("^[A-Za-z0-9]{2,15}$");

    private static final int NAME_MAX_LENGTH = 80;
    private static final int LINE_MAX_LENGTH = 120;
    private static final int LONG_TEXT_MAX_LENGTH = 300;
    private static final int ERROR_MAX_LENGTH = 200;
    private static final int HOVER_WRAP_WIDTH = 42;
    private static final int MAX_OTHER_MATCHES = 6;

    private static final TextColor ACCENT = TextColor.color(0x42A5F5);
    private static final TextColor ERROR = TextColor.color(0xEF5350);
    private static final Component BAR = Component.text("▌ ", ACCENT);
    private static final Component ERROR_BAR = Component.text("▌ ", ERROR);
    private static final Component SEPARATOR = Component.text("  •  ", NamedTextColor.DARK_GRAY);

    private static final Sound SOUND_SUCCESS =
            Sound.sound(Key.key("block.note_block.chime"), Sound.Source.MASTER, 0.6f, 1.4f);
    private static final Sound SOUND_ERROR =
            Sound.sound(Key.key("block.note_block.bass"), Sound.Source.MASTER, 0.6f, 0.8f);

    /** Thông báo "đang tra cứu" hiện ngay sau khi gõ lệnh. */
    public Component loading(String query) {
        return PREFIX.append(Component.text("⌛ Đang tra cứu ", NamedTextColor.GRAY, TextDecoration.ITALIC))
                .append(Component.text(truncate(query, 40), NamedTextColor.WHITE))
                .append(Component.text("...", NamedTextColor.GRAY, TextDecoration.ITALIC));
    }

    /** Thông báo lỗi ngắn gọn một dòng (lỗi nhập lệnh, mất kết nối, timeout...). */
    public Component error(String message) {
        return PREFIX.append(Component.text("✖ " + message, ERROR));
    }

    /** Âm thanh cho các lỗi phía plugin (timeout...). */
    public Sound errorSound() {
        return SOUND_ERROR;
    }

    /** Dựng kết quả cho một phản hồi của Worker, thành công hay thất bại. */
    public RenderedCourse render(Models.CourseResponse response) {
        JsonObject data = response.dataObject();
        if (!response.success() || data == null) {
            String message = response.errorMessage().isEmpty()
                    ? (response.success() ? "Phản hồi không có dữ liệu học phần." : "Tra cứu thất bại.")
                    : response.errorMessage();
            return new RenderedCourse(renderFailure(message), SOUND_ERROR, false);
        }
        return new RenderedCourse(renderCourse(data), SOUND_SUCCESS, true);
    }

    // ------------------------------------------------------------------
    // Kết quả thành công
    // ------------------------------------------------------------------

    private Component renderCourse(JsonObject data) {
        String code = text(data, "code");
        String name = truncate(text(data, "name"), NAME_MAX_LENGTH);
        String englishName = truncate(text(data, "englishName"), NAME_MAX_LENGTH);
        String department = text(data, "department");
        String objectives = truncate(text(data, "objectives"), LONG_TEXT_MAX_LENGTH);
        String content = truncate(text(data, "content"), LONG_TEXT_MAX_LENGTH);
        String treeUrl = text(data, "treeUrl");
        boolean safeCode = SAFE_CODE.matcher(code).matches();

        List<Component> lines = new ArrayList<>(9);
        lines.add(Component.empty()); // dòng trống ngăn cách với chat cũ

        // Dòng 1: nhãn + mã + viện quản lý
        TextComponent.Builder header = Component.text()
                .append(BAR)
                .append(Component.text("✦ HỌC PHẦN " + truncate(code, 20), ACCENT, TextDecoration.BOLD));
        if (!department.isEmpty()) {
            header.append(SEPARATOR)
                    .append(Component.text(truncate(department, 30), NamedTextColor.AQUA)
                            .hoverEvent(HoverEvent.showText(Component.text("Viện/Trường quản lý", NamedTextColor.GRAY))));
        }
        lines.add(header.build());

        // Dòng 2: tên học phần (rê chuột xem thẻ chi tiết, bấm để chép mã)
        Component title = Component.text(name.isEmpty() ? "(chưa có tên)" : name, NamedTextColor.WHITE, TextDecoration.BOLD)
                .hoverEvent(HoverEvent.showText(buildDetailCard(data, code, name, englishName, objectives, content)))
                .clickEvent(safeCode ? ClickEvent.copyToClipboard(code) : null);
        lines.add(line(title));

        // Dòng 3: tên tiếng Anh (bỏ qua nếu trùng tên tiếng Việt)
        if (!englishName.isEmpty() && !englishName.equalsIgnoreCase(name)) {
            lines.add(line(Component.text(englishName, NamedTextColor.GRAY, TextDecoration.ITALIC)));
        }

        // Dòng 4: tín chỉ, học phí, thời lượng
        List<Component> stats = new ArrayList<>(3);
        addStat(stats, "Tín chỉ: ", number(data, "credits"), "");
        addStat(stats, "Học phí: ", number(data, "tuitionCredits"), " TC");
        String duration = text(data, "duration");
        if (!duration.isEmpty()) {
            stats.add(Component.text(truncate(duration, 30), NamedTextColor.YELLOW)
                    .hoverEvent(HoverEvent.showText(Component.text(
                            "Thời lượng: tín chỉ (lý thuyết - bài tập - thí nghiệm - tự học)",
                            NamedTextColor.GRAY))));
        }
        if (!stats.isEmpty()) {
            lines.add(line(Component.join(JoinConfiguration.separator(SEPARATOR), stats)));
        }

        // Dòng 5: học phần điều kiện, mỗi mã bấm được để tra tiếp
        lines.add(line(Component.text("Điều kiện: ", NamedTextColor.GRAY)
                .append(prerequisites(truncate(text(data, "prerequisites"), LINE_MAX_LENGTH)))));

        // Dòng 6 (tùy chọn): không có mã trùng đúng chuỗi người chơi gõ -> đang hiện kết quả đầu tiên.
        // Bỏ qua khi người chơi gõ đúng tên của học phần DUY NHẤT mang tên đó.
        String rawQuery = text(data, "query");
        int nameMatches = integer(data, "nameMatches");
        boolean uniqueNameMatch = nameMatches <= 1 && text(data, "name").equalsIgnoreCase(rawQuery);
        if (data.has("exactMatch") && !bool(data, "exactMatch") && !uniqueNameMatch) {
            String query = truncate(rawQuery, 40);
            String total = number(data, "totalMatches");
            String warning = nameMatches > 1
                    ? "⚠ Có " + nameMatches + " học phần tên \"" + query + "\", đang hiện kết quả đầu tiên."
                    : "⚠ Không có mã \"" + query + "\", đang hiện kết quả đầu tiên"
                            + (total.isEmpty() ? "" : " / " + total) + ".";
            lines.add(line(Component.text(warning, NamedTextColor.YELLOW)));
        }

        // Dòng 7: các nút bấm
        List<Component> buttons = new ArrayList<>(4);
        if (!objectives.isEmpty()) {
            buttons.add(hoverButton("[Mục tiêu]", NamedTextColor.GREEN, "Mục tiêu học phần", objectives));
        }
        if (!content.isEmpty()) {
            buttons.add(hoverButton("[Nội dung]", NamedTextColor.GREEN, "Nội dung học phần", content));
        }
        if (Models.isWebUrl(treeUrl)) {
            buttons.add(button("[Cây học phần ➜]", NamedTextColor.LIGHT_PURPLE,
                    "Mở sơ đồ học phần điều kiện trên trình duyệt:\n" + treeUrl, ClickEvent.openUrl(treeUrl)));
        }
        if (safeCode) {
            buttons.add(button("[Chép mã]", NamedTextColor.GOLD,
                    "Chép \"" + code + "\" vào clipboard", ClickEvent.copyToClipboard(code)));
        }
        if (!buttons.isEmpty()) {
            lines.add(line(Component.join(JoinConfiguration.separator(Component.text("  ")), buttons)));
        }

        // Dòng 8 (tùy chọn): các học phần khác cũng chứa chuỗi tìm kiếm (ở mã, tên hoặc điều kiện)
        Component others = otherMatches(data, code);
        if (others != null) {
            lines.add(line(others));
        }

        return Component.join(JoinConfiguration.newlines(), lines);
    }

    private Component buildDetailCard(JsonObject data, String code, String name, String englishName,
                                      String objectives, String content) {
        TextComponent.Builder card = Component.text()
                .append(Component.text(code, ACCENT, TextDecoration.BOLD))
                .append(Component.newline())
                .append(Component.text(wrap(name, HOVER_WRAP_WIDTH), NamedTextColor.WHITE, TextDecoration.BOLD));
        if (!englishName.isEmpty() && !englishName.equalsIgnoreCase(name)) {
            card.append(Component.newline())
                    .append(Component.text(wrap(englishName, HOVER_WRAP_WIDTH), NamedTextColor.GRAY,
                            TextDecoration.ITALIC));
        }
        card.append(Component.newline());
        appendField(card, "Tín chỉ", number(data, "credits"));
        appendField(card, "TC học phí", number(data, "tuitionCredits"));
        appendField(card, "Thời lượng", text(data, "duration"));
        appendField(card, "Trọng số", number(data, "weight"));
        appendField(card, "Viện quản lý", text(data, "department"));
        appendField(card, "Điều kiện", truncate(text(data, "prerequisites"), LINE_MAX_LENGTH));
        if (!objectives.isEmpty()) {
            card.append(Component.newline())
                    .append(Component.text("Mục tiêu: ", NamedTextColor.GREEN))
                    .append(Component.text(wrap(objectives, HOVER_WRAP_WIDTH), NamedTextColor.GRAY));
        }
        if (!content.isEmpty()) {
            card.append(Component.newline())
                    .append(Component.text("Nội dung: ", NamedTextColor.GREEN))
                    .append(Component.text(wrap(content, HOVER_WRAP_WIDTH), NamedTextColor.GRAY));
        }
        if (SAFE_CODE.matcher(code).matches()) {
            card.append(Component.newline())
                    .append(Component.newline())
                    .append(Component.text("» Bấm để chép mã học phần", NamedTextColor.GOLD));
        }
        return card.build();
    }

    private static void appendField(TextComponent.Builder card, String label, String value) {
        if (value.isEmpty()) {
            return;
        }
        card.append(Component.newline())
                .append(Component.text(label + ": ", NamedTextColor.DARK_GRAY))
                .append(Component.text(wrap(value, HOVER_WRAP_WIDTH), NamedTextColor.WHITE));
    }

    /** Chuỗi điều kiện, ví dụ "(IT1110E/IT3210),IT3312E": mã học phần thành link tra cứu. */
    private static Component prerequisites(String raw) {
        if (raw.isEmpty()) {
            return Component.text("không có", NamedTextColor.DARK_GRAY, TextDecoration.ITALIC);
        }
        TextComponent.Builder out = Component.text();
        Matcher matcher = COURSE_CODE_IN_TEXT.matcher(raw);
        int last = 0;
        while (matcher.find()) {
            if (matcher.start() > last) {
                out.append(Component.text(raw.substring(last, matcher.start()), NamedTextColor.GRAY));
            }
            out.append(lookupLink(matcher.group()));
            last = matcher.end();
        }
        if (last < raw.length()) {
            out.append(Component.text(raw.substring(last), NamedTextColor.GRAY));
        }
        return out.build();
    }

    /**
     * "Kết quả khác: A  B  C  (+N)" từ mảng {@code otherMatches}; {@code null} nếu không có mã nào hợp lệ.
     * API tìm chuỗi con trên mọi cột, nên danh sách gồm cả học phần chỉ nhắc tới mã này trong phần điều kiện.
     */
    private static Component otherMatches(JsonObject data, String currentCode) {
        JsonElement element = data.get("otherMatches");
        if (element == null || !element.isJsonArray()) {
            return null;
        }
        JsonArray array = element.getAsJsonArray();
        List<Component> links = new ArrayList<>(MAX_OTHER_MATCHES);
        int valid = 0;
        for (JsonElement item : array) {
            String code = item.isJsonPrimitive() ? Models.clean(item.getAsString()) : "";
            if (!SAFE_CODE.matcher(code).matches() || code.equalsIgnoreCase(currentCode)) {
                continue;
            }
            valid++;
            if (links.size() < MAX_OTHER_MATCHES) {
                links.add(lookupLink(code));
            }
        }
        if (links.isEmpty()) {
            return null;
        }
        // Worker chỉ gửi vài mã đầu; số còn ẩn tính theo tổng kết quả (trừ học phần đang hiển thị)
        int hidden = Math.max(valid, integer(data, "totalMatches") - 1) - links.size();
        TextComponent.Builder out = Component.text()
                .append(Component.text("Kết quả khác: ", NamedTextColor.GRAY))
                .append(Component.join(JoinConfiguration.separator(Component.text("  ")), links));
        if (hidden > 0) {
            out.append(Component.text("  (+" + hidden + ")", NamedTextColor.DARK_GRAY));
        }
        return out.build();
    }

    private static Component lookupLink(String code) {
        return Component.text(code, NamedTextColor.AQUA, TextDecoration.UNDERLINED)
                .hoverEvent(HoverEvent.showText(Component.text("Bấm để tra cứu " + code, NamedTextColor.GRAY)))
                .clickEvent(ClickEvent.runCommand(LOOKUP_COMMAND + code));
    }

    // ------------------------------------------------------------------
    // Kết quả thất bại
    // ------------------------------------------------------------------

    private static Component renderFailure(String message) {
        return Component.text()
                .append(ERROR_BAR)
                .append(Component.text("✖ HỌC PHẦN", ERROR, TextDecoration.BOLD))
                .append(SEPARATOR)
                .append(Component.text(truncate(message, ERROR_MAX_LENGTH), NamedTextColor.WHITE))
                .build();
    }

    // ------------------------------------------------------------------
    // Tiện ích
    // ------------------------------------------------------------------

    private static Component line(Component content) {
        return Component.text().append(BAR).append(content).build();
    }

    private static void addStat(List<Component> stats, String label, String value, String unit) {
        if (!value.isEmpty()) {
            stats.add(Component.text(label, NamedTextColor.GRAY)
                    .append(Component.text(value + unit, NamedTextColor.YELLOW)));
        }
    }

    private static Component button(String label, NamedTextColor color, String hoverText, ClickEvent click) {
        return Component.text(label, color, TextDecoration.BOLD)
                .hoverEvent(HoverEvent.showText(Component.text(hoverText, NamedTextColor.GRAY)))
                .clickEvent(click);
    }

    private static Component hoverButton(String label, NamedTextColor color, String heading, String body) {
        Component hover = Component.text()
                .append(Component.text(heading, color, TextDecoration.BOLD))
                .append(Component.newline())
                .append(Component.text(wrap(body, HOVER_WRAP_WIDTH), NamedTextColor.GRAY))
                .build();
        return Component.text(label, color, TextDecoration.BOLD).hoverEvent(HoverEvent.showText(hover));
    }

    /** Đọc một trường chuỗi/số đã chuẩn hóa; thiếu hoặc không phải giá trị đơn thì trả về "". */
    private static String text(JsonObject data, String key) {
        JsonElement element = data.get(key);
        if (element == null || !element.isJsonPrimitive()) {
            return "";
        }
        return Models.clean(element.getAsString());
    }

    /** Số hiển thị gọn: 3.0 -> "3", 4.5 -> "4.5"; không phải số thì trả về "". */
    private static String number(JsonObject data, String key) {
        JsonElement element = data.get(key);
        if (element == null || !element.isJsonPrimitive()) {
            return "";
        }
        JsonPrimitive primitive = element.getAsJsonPrimitive();
        if (!primitive.isNumber()) {
            return "";
        }
        String value = primitive.getAsString();
        return value.endsWith(".0") ? value.substring(0, value.length() - 2) : value;
    }

    /** Số nguyên không âm; thiếu, sai kiểu hoặc quá lớn thì trả về 0. */
    private static int integer(JsonObject data, String key) {
        try {
            String value = number(data, key);
            return value.isEmpty() ? 0 : Math.max(0, Integer.parseInt(value));
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    private static boolean bool(JsonObject data, String key) {
        JsonElement element = data.get(key);
        return element != null && element.isJsonPrimitive() && element.getAsJsonPrimitive().isBoolean()
                && element.getAsBoolean();
    }

    /**
     * Kết quả đã dựng sẵn cho một phản hồi.
     *
     * @param chat    nội dung gửi vào khung chat
     * @param sound   âm thanh báo kết quả
     * @param success true nếu là thông tin học phần, false nếu là thông báo lỗi
     */
    public record RenderedCourse(Component chat, Sound sound, boolean success) {
    }
}

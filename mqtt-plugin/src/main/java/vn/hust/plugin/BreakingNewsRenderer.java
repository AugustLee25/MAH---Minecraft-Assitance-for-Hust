// File: mqtt-plugin/src/main/java/vn/hust/plugin/BreakingNewsRenderer.java
package vn.hust.plugin;

import net.kyori.adventure.audience.Audience;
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
import net.kyori.adventure.title.Title;

import java.time.Duration;
import java.time.Instant;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;

/**
 * Biến {@link Models.BreakingNews} thành giao diện trong game bằng Adventure API.
 *
 * <p>Tách khỏi handler để đổi giao diện mà không đụng tới logic lọc (Single Responsibility).
 * Component của Adventure là bất biến: dựng MỘT lần trên thread MQTT rồi gửi cho mọi người nhận.</p>
 *
 * <pre>
 * ▌ ⚡ TIN KHẨN HUST  •  Học bổng  •  14:25 15/09/2026
 * ▌ Thông báo học bổng ABC cho sinh viên K69          (rê chuột: tóm tắt | bấm: mở bài)
 * ▌ Tóm tắt ngắn gọn của bài viết...
 * ▌ [Đọc chi tiết ➜]  [Tắt mục Học bổng]
 * </pre>
 */
public final class BreakingNewsRenderer {

    private static final int SUMMARY_MAX_LENGTH = 140;
    private static final int SUBTITLE_MAX_LENGTH = 60;
    private static final int ACTION_BAR_MAX_LENGTH = 70;
    private static final int HOVER_WRAP_WIDTH = 42;

    private static final Title.Times TITLE_TIMES =
            Title.Times.times(Duration.ofMillis(250), Duration.ofSeconds(4), Duration.ofMillis(750));
    private static final Sound SOUND_HIGH =
            Sound.sound(Key.key("block.bell.use"), Sound.Source.MASTER, 1.0f, 1.0f);
    private static final Sound SOUND_NORMAL =
            Sound.sound(Key.key("block.note_block.pling"), Sound.Source.MASTER, 0.6f, 1.6f);

    private static final TextColor ACCENT_HIGH = TextColor.color(0xE53935);
    private static final TextColor ACCENT_NORMAL = TextColor.color(0xFFB300);
    private static final TextColor ACCENT_LOW = TextColor.color(0x4FC3F7);
    private static final Component SEPARATOR = Component.text("  •  ", NamedTextColor.DARK_GRAY);

    private final PluginSettings.News settings;
    private final DateTimeFormatter timeFormat;

    public BreakingNewsRenderer(PluginSettings.News settings) {
        this.settings = Objects.requireNonNull(settings, "settings");
        this.timeFormat = DateTimeFormatter.ofPattern("HH:mm dd/MM/yyyy").withZone(settings.timeZone());
    }

    /** Dựng toàn bộ giao diện cho một tin. An toàn khi gọi ngoài main thread. */
    public RenderedNews render(Models.BreakingNews news) {
        Models.Priority priority = news.priority();
        TextColor accent = accentOf(priority);
        String categoryName = settings.categoryName(news.category());
        Component bar = Component.text("▌ ", accent);

        List<Component> lines = new ArrayList<>(5);
        lines.add(Component.empty()); // dòng trống ngăn cách với chat cũ

        // Dòng 1: nhãn + chuyên mục + thời gian
        TextComponent.Builder header = Component.text()
                .append(bar)
                .append(Component.text("⚡ " + labelOf(priority) + " HUST", accent, TextDecoration.BOLD))
                .append(SEPARATOR)
                .append(Component.text(categoryName, NamedTextColor.AQUA));
        if (news.publishedAt() > 0) {
            header.append(SEPARATOR)
                    .append(Component.text(timeFormat.format(Instant.ofEpochSecond(news.publishedAt())),
                            NamedTextColor.GRAY));
        }
        lines.add(header.build());

        // Dòng 2: tiêu đề (rê chuột xem chi tiết, bấm để mở bài)
        Component titleText = Component.text(truncate(news.title(), settings.maxTitleLength()),
                        NamedTextColor.WHITE, TextDecoration.BOLD)
                .hoverEvent(HoverEvent.showText(buildHover(news, categoryName)))
                .clickEvent(news.hasWebUrl() ? ClickEvent.openUrl(news.url()) : null);
        lines.add(Component.text().append(bar).append(titleText).build());

        // Dòng 3 (tùy chọn): tóm tắt
        if (!news.summary().isEmpty()) {
            lines.add(Component.text()
                    .append(bar)
                    .append(Component.text(truncate(news.summary(), SUMMARY_MAX_LENGTH),
                            NamedTextColor.GRAY, TextDecoration.ITALIC))
                    .build());
        }

        // Dòng 4 (tùy chọn): các nút bấm
        List<Component> buttons = new ArrayList<>(2);
        if (news.hasWebUrl()) {
            buttons.add(button("[Đọc chi tiết ➜]", NamedTextColor.GREEN,
                    "Mở trình duyệt:\n" + news.url(), ClickEvent.openUrl(news.url())));
        }
        if (priority != Models.Priority.HIGH) {
            String command = "/hustnews remove " + news.category();
            buttons.add(button("[Tắt mục " + categoryName + "]", NamedTextColor.RED,
                    "Ngừng nhận tin chuyên mục này\n" + command, ClickEvent.runCommand(command)));
        }
        if (!buttons.isEmpty()) {
            lines.add(Component.text()
                    .append(bar)
                    .append(Component.join(JoinConfiguration.separator(Component.text("  ")), buttons))
                    .build());
        }

        Component chat = Component.join(JoinConfiguration.newlines(), lines);

        return switch (priority) {
            case HIGH -> new RenderedNews(chat,
                    Title.title(
                            Component.text("⚡ TIN KHẨN HUST ⚡", accent, TextDecoration.BOLD),
                            Component.text(truncate(news.title(), SUBTITLE_MAX_LENGTH), NamedTextColor.YELLOW),
                            TITLE_TIMES),
                    null,
                    SOUND_HIGH);
            case NORMAL -> new RenderedNews(chat,
                    null,
                    Component.text()
                            .append(Component.text("⚡ Tin mới ", accent, TextDecoration.BOLD))
                            .append(Component.text("[" + categoryName + "] ", NamedTextColor.AQUA))
                            .append(Component.text(truncate(news.title(), ACTION_BAR_MAX_LENGTH),
                                    NamedTextColor.WHITE))
                            .build(),
                    SOUND_NORMAL);
            case LOW -> new RenderedNews(chat, null, null, null); // chỉ chat, không làm phiền
        };
    }

    private Component buildHover(Models.BreakingNews news, String categoryName) {
        TextComponent.Builder hover = Component.text()
                .append(Component.text(wrap(news.title(), HOVER_WRAP_WIDTH), NamedTextColor.WHITE,
                        TextDecoration.BOLD));
        if (!news.summary().isEmpty()) {
            hover.append(Component.newline())
                    .append(Component.text(wrap(truncate(news.summary(), 400), HOVER_WRAP_WIDTH),
                            NamedTextColor.GRAY));
        }
        hover.append(Component.newline())
                .append(Component.newline())
                .append(Component.text("Chuyên mục: ", NamedTextColor.DARK_GRAY))
                .append(Component.text(categoryName, NamedTextColor.AQUA))
                .append(Component.newline())
                .append(Component.text("Mã tin: " + news.id(), NamedTextColor.DARK_GRAY));
        if (news.hasWebUrl()) {
            hover.append(Component.newline())
                    .append(Component.text("» Bấm để mở bài viết", NamedTextColor.GREEN));
        }
        return hover.build();
    }

    private static Component button(String label, NamedTextColor color, String hoverText, ClickEvent click) {
        return Component.text(label, color, TextDecoration.BOLD)
                .hoverEvent(HoverEvent.showText(Component.text(hoverText, NamedTextColor.GRAY)))
                .clickEvent(click);
    }

    private static TextColor accentOf(Models.Priority priority) {
        return switch (priority) {
            case HIGH -> ACCENT_HIGH;
            case NORMAL -> ACCENT_NORMAL;
            case LOW -> ACCENT_LOW;
        };
    }

    private static String labelOf(Models.Priority priority) {
        return switch (priority) {
            case HIGH -> "TIN KHẨN";
            case NORMAL -> "TIN MỚI";
            case LOW -> "TIN TỨC";
        };
    }

    /** Cắt chuỗi theo số ký tự, không cắt đôi cặp surrogate (emoji). */
    static String truncate(String text, int maxLength) {
        if (text.length() <= maxLength) {
            return text;
        }
        int end = maxLength - 1;
        if (end > 0 && Character.isHighSurrogate(text.charAt(end - 1))) {
            end--;
        }
        return text.substring(0, end).stripTrailing() + "…";
    }

    /** Ngắt dòng theo từ cho tooltip (tooltip của Minecraft không tự xuống dòng). */
    static String wrap(String text, int width) {
        StringBuilder out = new StringBuilder(text.length() + 8);
        int lineLength = 0;
        for (String word : text.split(" ")) {
            if (word.isEmpty()) {
                continue;
            }
            if (lineLength > 0 && lineLength + 1 + word.length() > width) {
                out.append('\n');
                lineLength = 0;
            } else if (lineLength > 0) {
                out.append(' ');
                lineLength++;
            }
            out.append(word);
            lineLength += word.length();
        }
        return out.toString();
    }

    /**
     * Giao diện đã dựng sẵn của một tin.
     *
     * @param chat      nội dung khung chat (luôn có)
     * @param title     title giữa màn hình, {@code null} nếu không dùng
     * @param actionBar dòng chữ trên thanh hotbar, {@code null} nếu không dùng
     * @param sound     âm thanh thông báo, {@code null} nếu không dùng
     */
    public record RenderedNews(Component chat, Title title, Component actionBar, Sound sound) {

        /** Hiển thị cho một người nhận ({@code Player} cũng là một Adventure Audience). Gọi trên main thread. */
        public void showTo(Audience viewer) {
            viewer.sendMessage(chat);
            if (title != null) {
                viewer.showTitle(title);
            }
            if (actionBar != null) {
                viewer.sendActionBar(actionBar);
            }
            if (sound != null) {
                viewer.playSound(sound, Sound.Emitter.self());
            }
        }
    }
}

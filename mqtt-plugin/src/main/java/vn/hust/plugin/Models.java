// File: mqtt-plugin/src/main/java/vn/hust/plugin/Models.java
package vn.hust.plugin;

import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import com.google.gson.annotations.SerializedName;

import java.text.Normalizer;
import java.util.Collection;
import java.util.List;
import java.util.Locale;
import java.util.Objects;
import java.util.Set;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

/**
 * DTO (Data Transfer Object) cho hợp đồng dữ liệu JSON giữa Worker Python và Plugin.
 *
 * <p>Dùng Java 21 record: bất biến (immutable) nên an toàn khi chuyển từ thread MQTT sang
 * main thread. Gson (>= 2.10) tạo record qua canonical constructor, vì vậy các
 * "compact constructor" bên dưới là nơi chuẩn hóa dữ liệu đầu vào (null -> mặc định...).</p>
 */
public final class Models {

    /** Ký tự vô hình bộ gõ/trình duyệt hay chèn: zero-width, soft hyphen, BOM. */
    private static final Pattern INVISIBLE_CHARS = Pattern.compile("[\\u200B-\\u200D\\u2060\\u00AD\\uFEFF]");
    /** Mọi loại dấu cách Unicode mà {@code Character.isWhitespace} bỏ sót (NBSP U+00A0, U+202F...). */
    private static final Pattern UNICODE_SPACES = Pattern.compile("[\\p{Zs}\\u2028\\u2029\\u0085]");

    private Models() {
    }

    /** Mức độ ưu tiên của tin. JSON chấp nhận cả chữ hoa lẫn chữ thường. */
    public enum Priority {
        /** Chỉ hiện trong khung chat, không âm thanh. */
        @SerializedName(value = "LOW", alternate = {"low", "Low"})
        LOW,
        /** Chat + action bar + âm thanh nhẹ. */
        @SerializedName(value = "NORMAL", alternate = {"normal", "Normal"})
        NORMAL,
        /** Tin khẩn: chat + title giữa màn hình + chuông; bỏ qua lựa chọn tắt tin của người chơi. */
        @SerializedName(value = "HIGH", alternate = {"high", "High"})
        HIGH
    }

    /**
     * Đối tượng nhận tin. Tập rỗng = không giới hạn theo tiêu chí đó.
     *
     * @param roles  vai trò được nhận, so với permission {@code hust.role.<role>}; chỉ cần khớp 1 vai trò
     * @param worlds tên world được nhận (phân biệt hoa/thường như trên server)
     */
    public record Audience(Set<String> roles, Set<String> worlds) {

        public static final Audience EVERYONE = new Audience(Set.of(), Set.of());

        public Audience {
            roles = normalize(roles, true);
            worlds = normalize(worlds, false);
        }

        public boolean isEveryone() {
            return roles.isEmpty() && worlds.isEmpty();
        }

        private static Set<String> normalize(Collection<String> values, boolean lowerCase) {
            if (values == null || values.isEmpty()) {
                return Set.of();
            }
            return values.stream()
                    .filter(Objects::nonNull)
                    .map(String::trim)
                    .filter(value -> !value.isEmpty())
                    .map(value -> lowerCase ? value.toLowerCase(Locale.ROOT) : value)
                    .collect(Collectors.toUnmodifiableSet());
        }
    }

    /**
     * Một tin nóng Worker đẩy vào topic {@code minecraft/hust/v1/news/breaking}.
     *
     * @param id          mã tin duy nhất (bắt buộc, dùng để chống trùng)
     * @param title       tiêu đề (bắt buộc)
     * @param summary     tóm tắt ngắn (tùy chọn, hiện khi rê chuột)
     * @param url         liên kết bài viết (chỉ mở được nếu là http/https)
     * @param category    mã chuyên mục, ví dụ "hocbong" (mặc định "thongbao")
     * @param priority    LOW | NORMAL | HIGH (mặc định NORMAL)
     * @param audience    đối tượng nhận (mặc định: tất cả)
     * @param publishedAt thời điểm đăng, epoch giây (0 = không rõ)
     */
    public record BreakingNews(String id, String title, String summary, String url, String category,
                               Priority priority, Audience audience, long publishedAt) {

        public static final String DEFAULT_CATEGORY = "thongbao";
        private static final long EPOCH_MILLIS_THRESHOLD = 100_000_000_000L;

        public BreakingNews {
            id = clean(id);
            title = clean(title);
            summary = clean(summary);
            url = clean(url);
            category = clean(category).toLowerCase(Locale.ROOT);
            if (category.isEmpty()) {
                category = DEFAULT_CATEGORY;
            }
            priority = priority == null ? Priority.NORMAL : priority;
            audience = audience == null ? Audience.EVERYONE : audience;
            if (publishedAt > EPOCH_MILLIS_THRESHOLD) {
                publishedAt /= 1000; // Worker gửi nhầm mili-giây
            }
            if (publishedAt < 0) {
                publishedAt = 0;
            }
        }

        /** Tin hợp lệ khi có đủ id và tiêu đề. */
        public boolean isValid() {
            return !id.isEmpty() && !title.isEmpty();
        }

        /** Chỉ cho phép mở liên kết http/https (chặn các scheme lạ). */
        public boolean hasWebUrl() {
            return isWebUrl(url);
        }
    }

    /**
     * Yêu cầu tra cứu học phần, plugin publish lên {@code minecraft/hust/v1/course/req}.
     *
     * @param reqId      mã yêu cầu duy nhất (UUID), dùng để ghép với phản hồi
     * @param playerUuid UUID người chơi đã gõ lệnh
     * @param query      chuỗi người chơi muốn tra (thường là mã học phần, ví dụ "IT3100")
     * @param serverId   định danh server; worker trả lời vào {@code minecraft/hust/v1/course/res/<serverId>}
     */
    public record CourseRequest(String reqId, String playerUuid, String query, String serverId) {

        public CourseRequest {
            reqId = clean(reqId);
            playerUuid = clean(playerUuid);
            query = clean(query);
            serverId = clean(serverId);
        }
    }

    /**
     * Phản hồi của Worker trên {@code minecraft/hust/v1/course/res/<serverId>}.
     *
     * @param reqId        mã yêu cầu gốc (bắt buộc)
     * @param success      true nếu tìm được học phần
     * @param data         thông tin học phần (JSON object) khi thành công; {@link JsonNull} nếu không có
     * @param errorMessage thông báo lỗi hiển thị cho người chơi khi {@code success == false}
     */
    public record CourseResponse(String reqId, boolean success, JsonElement data, String errorMessage) {

        public CourseResponse {
            reqId = clean(reqId);
            data = data == null ? JsonNull.INSTANCE : data;
            errorMessage = clean(errorMessage);
        }

        /** Dữ liệu học phần, hoặc {@code null} nếu {@code data} không phải JSON object. */
        public JsonObject dataObject() {
            return data.isJsonObject() ? data.getAsJsonObject() : null;
        }
    }

    /**
     * Bảng tin {@code text_display} Worker đẩy vào topic {@code minecraft/hust/v1/news/board} (retained).
     * Chỉ có MỘT bảng: bản tin retained mới nhất quyết định nội dung và vị trí của bảng.
     *
     * @param title tiêu đề bảng (plugin tô đỏ, in đậm)
     * @param lines các dòng nội dung; chuỗi rỗng = dòng trống. Được dùng thẻ MiniMessage an toàn (màu, định dạng)
     * @param world tên world đặt bảng, ví dụ "world" (bắt buộc)
     * @param x     tọa độ đặt bảng (bắt buộc là số JSON: BoardHandler bỏ qua bản tin thiếu x/y/z)
     * @param y     tọa độ đặt bảng
     * @param z     tọa độ đặt bảng
     */
    public record BoardMessage(String title, List<String> lines, String world, double x, double y, double z) {

        public BoardMessage {
            title = clean(title);
            lines = lines == null ? List.of() : lines.stream().map(Models::clean).toList();
            world = clean(world);
        }

        /** Có tên world, tọa độ là số hữu hạn trong giới hạn bản đồ, và có ít nhất tiêu đề hoặc một dòng. */
        public boolean isValid() {
            return !world.isEmpty()
                    && isCoordinate(x) && isCoordinate(y) && isCoordinate(z)
                    && (!title.isEmpty() || lines.stream().anyMatch(line -> !line.isEmpty()));
        }

        private static boolean isCoordinate(double value) {
            return Double.isFinite(value) && Math.abs(value) <= 30_000_000;
        }
    }

    /**
     * Yêu cầu vinh danh, plugin publish lên {@code minecraft/hust/v1/halloffame/req}.
     *
     * @param reqId      mã yêu cầu duy nhất (UUID), dùng để ghép với phản hồi
     * @param playerUuid UUID người chơi đã gõ lệnh; bản đồ được trao cho đúng người này
     * @param mssv       mã số sinh viên cần vinh danh
     * @param serverId   định danh server; worker trả lời vào {@code minecraft/hust/v1/halloffame/res/<serverId>}
     */
    public record HallOfFameRequest(String reqId, String playerUuid, String mssv, String serverId) {

        public HallOfFameRequest {
            reqId = clean(reqId);
            playerUuid = clean(playerUuid);
            mssv = clean(mssv);
            serverId = clean(serverId);
        }
    }

    /**
     * Phản hồi của Worker trên {@code minecraft/hust/v1/halloffame/res/<serverId>}.
     *
     * @param reqId        mã yêu cầu gốc (bắt buộc)
     * @param success      true nếu có ảnh
     * @param data         thẻ vinh danh khi thành công
     * @param errorMessage thông báo lỗi hiển thị cho người chơi khi {@code success == false}
     */
    public record HallOfFameResponse(String reqId, boolean success, HallOfFameCard data, String errorMessage) {

        public HallOfFameResponse {
            reqId = clean(reqId);
            errorMessage = clean(errorMessage);
        }
    }

    /**
     * Nội dung một thẻ vinh danh.
     *
     * @param studentId    mã số sinh viên (dùng làm khóa cache mã bản đồ)
     * @param name         tên sinh viên, có thể rỗng nếu chưa khai trong danh sách của worker
     * @param achievements các dòng thành tích, hiện trong phần mô tả (lore) của vật phẩm
     * @param imageBase64  Base64 của ĐÚNG 16.384 byte chỉ số màu bản đồ (ảnh 128x128 đã dither)
     */
    public record HallOfFameCard(String studentId, String name, List<String> achievements, String imageBase64) {

        /** Tên và thành tích đi thẳng vào NBT của vật phẩm nên phải cắt ngắn ngay tại đây (mọi nguồn publish). */
        public static final int MAX_NAME_LENGTH = 64;
        public static final int MAX_ACHIEVEMENT_LENGTH = 128;
        public static final int MAX_ACHIEVEMENTS = 6;

        public HallOfFameCard {
            studentId = clean(studentId);
            name = shorten(clean(name), MAX_NAME_LENGTH);
            achievements = achievements == null ? List.of() : achievements.stream()
                    .map(line -> shorten(clean(line), MAX_ACHIEVEMENT_LENGTH))
                    .filter(line -> !line.isEmpty())
                    .limit(MAX_ACHIEVEMENTS)
                    .toList();
            imageBase64 = imageBase64 == null ? "" : imageBase64.trim();
        }

        /** Có mã số sinh viên hợp lệ và có dữ liệu ảnh. */
        public boolean isValid() {
            return !studentId.isEmpty() && !imageBase64.isEmpty();
        }
    }

    /**
     * Câu hỏi cho trợ lý ảo, plugin publish lên {@code minecraft/hust/v1/ai/req}.
     *
     * @param reqId      mã yêu cầu duy nhất (UUID), dùng để ghép với phản hồi
     * @param playerUuid UUID người chơi đã hỏi; câu trả lời chỉ gửi cho người này
     * @param query      câu hỏi của người chơi (3–200 ký tự)
     * @param serverId   định danh server; worker trả lời vào {@code minecraft/hust/v1/ai/res/<serverId>}
     */
    public record AiRequest(String reqId, String playerUuid, String query, String serverId) {

        public AiRequest {
            reqId = clean(reqId);
            playerUuid = clean(playerUuid);
            query = clean(query);
            serverId = clean(serverId);
        }
    }

    /**
     * Phản hồi của Worker AI trên {@code minecraft/hust/v1/ai/res/<serverId>}.
     *
     * @param reqId        mã yêu cầu gốc (bắt buộc)
     * @param success      true nếu mô hình trả lời được
     * @param data         nội dung câu trả lời
     * @param errorMessage thông báo lỗi hiển thị cho người chơi khi {@code success == false}
     */
    public record AiResponse(String reqId, boolean success, AiAnswer data, String errorMessage) {

        public AiResponse {
            reqId = clean(reqId);
            errorMessage = clean(errorMessage);
        }
    }

    /**
     * Câu trả lời của mô hình. Đây là dữ liệu KHÔNG tin cậy: {@link AiHandler} escape thẻ MiniMessage
     * trước khi hiển thị, còn {@code clean} ở đây bỏ ký tự điều khiển và mã màu cũ '§'.
     *
     * @param answer nội dung trả lời (đã cắt còn tối đa {@link #MAX_ANSWER_LENGTH} ký tự)
     */
    public record AiAnswer(String answer) {

        public static final int MAX_ANSWER_LENGTH = 600;

        public AiAnswer {
            answer = shorten(clean(answer), MAX_ANSWER_LENGTH);
        }

        /** Có nội dung để hiển thị. */
        public boolean isValid() {
            return !answer.isEmpty();
        }
    }

    /** Cắt chuỗi theo số ký tự, không cắt đôi cặp surrogate (emoji). */
    static String shorten(String value, int maxLength) {
        if (value.length() <= maxLength) {
            return value;
        }
        int end = maxLength - 1;
        if (end > 0 && Character.isHighSurrogate(value.charAt(end - 1))) {
            end--;
        }
        return value.substring(0, end).stripTrailing() + "…";
    }

    /** Chỉ cho phép mở liên kết http/https (chặn các scheme lạ như javascript:, file:). */
    static boolean isWebUrl(String url) {
        String lower = url.toLowerCase(Locale.ROOT);
        return lower.startsWith("https://") || lower.startsWith("http://");
    }

    /**
     * Chuẩn hóa chuỗi từ bên ngoài: null -> "", bỏ ký tự điều khiển và mã màu cũ '§',
     * gộp khoảng trắng liên tiếp (tiêu đề RSS hay có xuống dòng thừa).
     */
    static String clean(String value) {
        if (value == null || value.isEmpty()) {
            return "";
        }
        StringBuilder out = new StringBuilder(value.length());
        boolean pendingSpace = false;
        for (int i = 0; i < value.length(); i++) {
            char ch = value.charAt(i);
            if (Character.isWhitespace(ch) || Character.isISOControl(ch) || ch == '§') {
                pendingSpace = out.length() > 0;
                continue;
            }
            if (pendingSpace) {
                out.append(' ');
                pendingSpace = false;
            }
            out.append(ch);
        }
        return out.toString();
    }

    /**
     * Chuẩn hóa câu người chơi gõ, giống {@code clean_text} của worker Python: bỏ ký tự vô hình như U+200B
     * (trước NFC, để không chặn việc ghép dấu), đổi mọi loại dấu cách Unicode (NBSP...) thành ' ', dựng sẵn
     * dấu tiếng Việt (NFC) rồi gộp khoảng trắng bằng {@link #clean(String)}.
     *
     * <p>Phải chuẩn hóa TRƯỚC khi đếm độ dài: bộ gõ "Unicode tổ hợp" gửi dạng NFD nên mỗi chữ có dấu chiếm
     * 2–3 char, khiến cùng một câu lúc thì qua lúc thì bị từ chối. Dùng chung cho {@code /hocphan} và
     * {@code /hoidap} để hai lệnh đo độ dài giống nhau và giống worker.</p>
     */
    static String normalizeQuery(String raw) {
        String visible = INVISIBLE_CHARS.matcher(raw).replaceAll("");
        String spaced = UNICODE_SPACES.matcher(visible).replaceAll(" ");
        return clean(Normalizer.normalize(spaced, Normalizer.Form.NFC));
    }
}

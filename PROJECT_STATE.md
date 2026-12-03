<!-- File: PROJECT_STATE.md -->
# PROJECT_STATE — Virtual Campus (HUST)

> Nhật ký trạng thái dự án, đọc file này đầu mỗi phiên làm việc.
> Cập nhật lần cuối: **23/09/2026** (thêm trợ lý ảo Gemini `/hoidap`; đã chuyển sang broker production của thầy)
> Sinh viên: Lê Minh Dũng (IT-E6, ĐHBK Hà Nội). GVHD: ThS. Nguyễn Đức Tiến.
> Đề tài: Nghiên cứu và xây dựng hệ thống tự động hóa phân phối dữ liệu đa phương tiện trong môi trường thực tế ảo (Virtual Campus).

---

## 1. Kiến trúc hiện tại

```
rss_worker.py ──publish JSON (QoS 1)──► Broker MQTT ──► VirtualCampus_DungLM (Paper, Java 21)
(RSS HUST, 60s/lần)          tcp://mqtt.toolhub.app:1883       MqttService → TopicRouter → Handler
                                                                                  │ runTask (main thread)
                                                                                  ▼
                                                                  Người chơi online (đã lọc)

Bảng tin (retained): worker ──minecraft/hust/v1/news/board──► BoardHandler ──runTask──► 1 TextDisplay (tag hust_board)

Con đường danh dự (request/reply):
/vinhdanh 20235686 ─► HallOfFameCommand ─► minecraft/hust/v1/halloffame/req ─► halloffame_worker.py ─► API ảnh + dither
người chơi ◄─ bản đồ trong túi đồ ◄─ HallOfFameHandler ◄── minecraft/hust/v1/halloffame/res/{serverId} ◄────────────┘

Request/Reply (tra cứu học phần):
/hocphan IT3100 ─► CourseCommand ─► publish minecraft/hust/v1/course/req ─► course_worker.py ─► API toolhub (cache)
                     │ track(reqId) + hẹn giờ 10s                                          │
người chơi ◄─ runTask ◄─ CourseLookupHandler (ghép reqId) ◄── minecraft/hust/v1/course/res/{serverId} ◄┘

Trợ lý ảo (request/reply):
/hoidap Học phí kỳ này? ─► AiCommand ─► minecraft/hust/v1/ai/req ─► ai_worker.py ─► Google Gemini (gemini-1.5-flash)
                     │ track(reqId) + hẹn giờ 15s                                          │
người chơi ◄─ runTask ◄─ AiHandler (ghép reqId, escape thẻ) ◄── minecraft/hust/v1/ai/res/{serverId} ◄────┘
```

**Nguyên tắc chính**
- Worker lo toàn bộ I/O bên ngoài (cào RSS, gọi API, làm sạch dữ liệu). Plugin chỉ biết MQTT và Paper API.
- "1 router, nhiều handler": `TopicRouter` so khớp topic (hỗ trợ `+`/`#`), mỗi `MqttHandler` xử lý một nhóm topic.
- Callback của Paho chạy ngoài main thread: chỉ parse/validate/dựng UI ở đó, rồi dùng `Bukkit.getScheduler().runTask()` để thao tác với người chơi.
- Router không bao giờ ném exception ra ngoài, vì exception thoát khỏi `messageArrived()` sẽ làm Paho tự ngắt kết nối.
- `MqttService` tự kết nối lại (backoff 2s → 60s), dùng cho cả lần kết nối đầu. Plugin **không** dùng `automaticReconnect` của Paho.
- Plugin gửi bản tin bằng `MqttService.publish(topic, json, qos)` (bất đồng bộ, không chặn main thread; `maxInflight = 1000`).

## 2. Cấu trúc thư mục

```
Đồ Án Tốt Nghiệp/
├── PROJECT_STATE.md          ← file này
├── .gitignore
├── docs/                     ← slide thiết kế (SMP_Minecraft 1.pptx), thiet-ke-api-du-lieu.md
├── mqtt-plugin/              ← Maven project của plugin (package vn.hust.plugin)
│   ├── pom.xml, mvnw, mvnw.cmd, .mvn/
│   └── src/main/java/vn/hust/plugin/
│       ├── MyMqttPlugin.java          lớp chính, lắp ráp các thành phần, hằng SERVER_ID
│       ├── MqttService.java           vòng đời kết nối, subscribe, reconnect, publish
│       ├── MqttHandler.java           interface handler + record Message
│       ├── TopicRouter.java           điều hướng topic (wildcard + / #)
│       ├── PluginSettings.java        đọc & kiểm tra config.yml
│       ├── Models.java                DTO: BreakingNews, Priority, Audience, CourseRequest/Response, BoardMessage, HallOfFame*, Ai*
│       │                              + helper dùng chung: clean, shorten, normalizeQuery (NFC), isWebUrl
│       ├── SubscriptionService.java   lựa chọn nhận tin (PDC)
│       ├── BreakingNewsHandler.java   parse → chống trùng → lọc → gửi
│       ├── BreakingNewsRenderer.java  giao diện Adventure (chat/title/actionbar/âm thanh)
│       ├── NewsCommand.java           lệnh /hustnews
│       ├── CourseCommand.java         lệnh /hocphan: sinh reqId, publish request
│       ├── CourseLookupHandler.java   pendingRequests, timeout 10s, nhận phản hồi, gửi đúng người chơi
│       ├── CourseRenderer.java        giao diện kết quả học phần (hover/click)
│       ├── BoardHandler.java          bảng tin TextDisplay (minecraft/hust/v1/news/board, retained)
│       ├── PendingRequests.java      sổ theo dõi request/reply + timeout (dùng chung /hocphan, /vinhdanh, /hoidap)
│       ├── HallOfFameCommand.java    lệnh /vinhdanh: gửi yêu cầu vinh danh
│       ├── HallOfFameHandler.java    nhận ảnh Base64, trao bản đồ cho người chơi
│       ├── HallOfFameMaps.java       tạo/tái dùng MapView, renderer, cache mssv -> mapId
│       ├── AiCommand.java            lệnh /hoidap: gửi câu hỏi cho trợ lý ảo
│       └── AiHandler.java            timeout 15s, nhận câu trả lời, escape thẻ MiniMessage rồi gửi đúng người chơi
├── python-worker/
│   ├── requirements.txt
│   ├── course_worker.py               worker tra cứu học phần (request/reply)
│   ├── rss_worker.py                  worker tin nóng: RSS HUST → phân loại → minecraft/hust/v1/news/breaking
│   ├── halloffame_worker.py           worker vinh danh: ảnh sinh viên → dither 128x128 → Base64
│   ├── ai_worker.py                   worker trợ lý ảo: câu hỏi → Google Gemini → câu trả lời gọn (request/reply)
│   ├── halloffame_students.json       tên + thành tích của sinh viên được vinh danh (API chỉ có ảnh)
│   ├── sent_news.json (+ .lock)       (tự sinh khi chạy, không commit) GUID/URL các tin đã xử lý
│   └── tests/
│       ├── test_breaking_news.py (+ .ipynb)   worker mô phỏng để test tin nóng
│       ├── test_course_lookup.py              plugin mô phỏng để test course_worker.py
│       ├── test_board.py                      gửi bảng tin mẫu (retained) / xóa bảng
│       ├── test_halloffame.py                 plugin mô phỏng để test halloffame_worker.py
│       └── test_rss_worker.py                 feed RSS mẫu để test rss_worker.py
└── paper-server/             ← server PaperMC local (26.1.2) + start.bat
```

## 3. Danh sách topic MQTT

| Topic | Chiều | QoS | Retain | Trạng thái |
|---|---|---|---|---|
| `minecraft/hust/v1/news/breaking` | Worker → Plugin | 1 | **false** | ✅ Hoàn thành |
| `minecraft/hust/v1/news/board` | Worker → Plugin | 1 | **true** | ✅ Hoàn thành (thay RCON cho bảng `text_display`; payload rỗng = xóa bảng) |
| `minecraft/hust/v1/course/req` | Plugin → Worker | 1 | **false** | ✅ Hoàn thành |
| `minecraft/hust/v1/course/res/{serverId}` | Worker → Plugin | 1 | **false** | ✅ Hoàn thành (plugin subscribe `minecraft/hust/v1/course/res/+`) |
| `minecraft/hust/v1/halloffame/req` | Plugin → Worker | 1 | **false** | ✅ Hoàn thành |
| `minecraft/hust/v1/halloffame/res/{serverId}` | Worker → Plugin | 1 | **false** | ✅ Hoàn thành (plugin subscribe `minecraft/hust/v1/halloffame/res/+`) |
| `minecraft/hust/v1/ai/req` | Plugin → Worker | 1 | **false** | ✅ Hoàn thành |
| `minecraft/hust/v1/ai/res/{serverId}` | Worker → Plugin | 1 | **false** | ✅ Hoàn thành (plugin subscribe `minecraft/hust/v1/ai/res/+`) |

Quy ước: `minecraft/hust/v1/<nhóm>/<tính năng>`. Khi đổi schema không tương thích thì tăng lên `v2`.

## 4. Data Schema: Tin tức (`minecraft/hust/v1/news/*`)

BreakingNews (`minecraft/hust/v1/news/breaking`):

```json
{
  "id": "rss-2026-09-15-001",
  "title": "Thông báo học bổng KOVA 2026",
  "summary": "Hạn nộp hồ sơ 30/09",
  "url": "https://hust.edu.vn/vi/news/...",
  "category": "hocbong",
  "priority": "NORMAL",
  "audience": { "roles": ["sinhvien"], "worlds": [] },
  "publishedAt": 1789482000
}
```

| Trường | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `id` | string | ✅ | Duy nhất; plugin nhớ 500 id gần nhất để chống trùng |
| `title` | string | ✅ | Plugin tự bỏ ký tự điều khiển và `§`, cắt còn 120 ký tự |
| `summary` | string | | Hiện dưới tiêu đề và trong tooltip |
| `url` | string | | Chỉ mở được nếu là `http://` hoặc `https://` |
| `category` | string | | Mã trong `config.yml`, mặc định `thongbao` |
| `priority` | `LOW` \| `NORMAL` \| `HIGH` | | Mặc định `NORMAL`; nhận cả chữ thường |
| `audience.roles` | string[] | | Rỗng = mọi vai trò; so với permission `hust.role.<role>` |
| `audience.worlds` | string[] | | Rỗng = mọi world; phân biệt hoa/thường |
| `publishedAt` | number | | Epoch **giây** (nếu gửi mili-giây, plugin tự đổi); tin cũ hơn 1440 phút bị bỏ qua |

Mã chuyên mục có sẵn trong config: `thongbao`, `daotao`, `hocbong`, `tuyensinh`, `sukien`, `nghiencuu`.

### 4.1. Nguồn tin: `rss_worker.py`

- Quét `https://hust.edu.vn/vi/news/rss/` mỗi 60 giây (GET có điều kiện `If-Modified-Since`/`ETag`; nhận 304 thì dùng lại nội dung lần trước), đọc bằng `feedparser`, bỏ thẻ HTML bằng BeautifulSoup (chỉ khi feedparser báo nội dung là HTML).
- `id` = `rss-<GUID>` (ví dụ `rss-news_656049`); bài không có GUID dùng `rss-<sha1(URL)[:16]>`. Ổn định qua các lần khởi động lại.
- `priority`: tiêu đề chứa **"khẩn"**, **"nghỉ học"** hoặc **"bão"** → `HIGH`, còn lại `NORMAL`. So khớp nguyên từ, có dấu, không phân biệt hoa thường ("báo" không phải "bão").
- `category`: xét từ khóa trong **tiêu đề** trước (luật đầu tiên khớp thắng), không có thì xét **mục trong URL**, cuối cùng mặc định `thongbao`. Trước khi so khớp, tiêu đề và từ khóa được đưa về một dạng: chữ thường, NFC, bỏ dấu kiểu mới ("khoá" = "khóa", "hoà" = "hòa"), "kì/kí/kỉ" = "kỳ/ký/kỷ".

  | Thứ tự | Mã | Từ khóa tiêu đề | Loại trừ |
  |---|---|---|---|
  | 1 | `hocbong` | học bổng | |
  | 2 | `tuyensinh` | tuyển sinh, xét tuyển, nhập học, tân sinh viên, thí sinh, điểm chuẩn, điểm sàn, trúng tuyển, ngưỡng đầu vào | "tuyển sinh viên" (tin việc làm) |
  | 3 | `daotao` | đào tạo, lịch thi, đăng ký học, học phần, học kỳ, tốt nghiệp, thời khóa biểu, chương trình học, khóa luận | |
  | 4 | `nghiencuu` | nghiên cứu, khoa học, đề tài, công bố khoa học, công bố quốc tế, sáng chế, phòng thí nghiệm | |
  | 5 | `thongbao` | nghỉ lễ, nghỉ tết, lịch nghỉ | |
  | 6 | `sukien` | sự kiện, hội thảo, hội nghị, cuộc thi, ngày hội, lễ, giải thưởng, đạt giải, giành giải, chào đón, kỷ niệm, triển lãm | |
  | 7 | `thongbao` | thông báo | |

  Mục trong URL (chỉ xét các cấp thư mục, không xét slug bài viết): `khoa-hoc-cong-nghe-dmst` → `nghiencuu`, `tuyen-sinh-dao-tao-cong-tac-sinh-vien` → `daotao`. Các mục chung của HUST (`tin-tuc-su-kien`, `hoat-dong-chung`, `hop-tac-doi-ngoai-truyen-thong`, `kiem-dinh-xep-hang`) không suy ra chuyên mục. Mục lạ (feed khác thêm bằng `--feed`) được đoán theo slug (`hoc-bong`, `tuyen-sinh`, `dao-tao`, `nghien-cuu`, `su-kien`, `thong-bao`...).
- Chống gửi lặp: mọi bài đã xử lý được ghi vào `python-worker/sent_news.json` (GUID + URL, tối đa 2000 bản ghi, ghi file tạm rồi thay thế) và nạp lại khi khởi động. Một bài coi là đã gặp nếu trùng GUID **hoặc** URL. File khóa `sent_news.json.lock` ngăn chạy 2 worker cùng lúc.
- File state được đọc được cả UTF-8 có BOM và UTF-16 (khi sửa tay bằng PowerShell). File hỏng (JSON sai, sai cấu trúc, không phải file sent_news) được đổi tên thành `sent_news.json.corrupt-<thời điểm>` rồi bắt đầu danh sách mới. Không **đọc** được file (bị khóa, là thư mục...) thì worker dừng, vì bắt đầu với danh sách rỗng sẽ gửi lại mọi tin trong 24 giờ.
- Bài cũ hơn 24 giờ (khớp `max-age-minutes = 1440` của plugin) chỉ được ghi nhận `skipped-old`, không gửi. Giờ trong RSS có thể sai tới 1 giờ (xem mục 12), nên bộ lọc ban đầu cộng thêm 1 giờ dung sai; sau khi lấy được giờ chính xác từ trang bài viết thì lọc lại. Lần chạy đầu (chưa có state, hoặc state hỏng vừa bị đổi tên), bài không có giờ đăng ở lần đầu tải được mỗi nguồn cũng coi là cũ. Tin gửi đi luôn được kiểm tra lại đúng 24 giờ theo `publishedAt` thực gửi (plugin cũng xét như vậy). Nhờ vậy lần chạy đầu không làm tràn khung chat.
- Tối đa 5 tin mỗi chu kỳ, gửi theo thứ tự thời gian (cũ trước; cùng giờ thì bài đứng sau trong feed trước). Tin chỉ được đánh dấu đã gửi khi broker xác nhận PUBACK; mất kết nối thì giữ lại cho chu kỳ sau.
- Với bài sắp gửi, worker đọc thêm trang bài viết (tối đa 30 giây mỗi chu kỳ) để lấy `summary` (đoạn đầu `#news-bodyhtml`, ≤ 300 ký tự) và giờ đăng chính xác (`article:published_time`). Lỗi thì vẫn gửi bằng dữ liệu RSS.
- Phần body của mọi lần tải có hạn tổng (feed 20 giây, trang bài viết 10 giây) và giới hạn 5 MB; pha kết nối/chờ header bị giới hạn bởi timeout từng lần đọc (feed 5 + 10 giây, trang 5 + 8 giây). Một nguồn lỗi (mạng, XML hỏng, ký tự `&#55357;` không hợp lệ...) không chặn các nguồn khác.
- Hạn chế: GUID của NukeViet (`news_<số>`) chỉ duy nhất trong một site. Nếu thêm feed của **site NukeViet khác** bằng `--feed`, bài trùng GUID sẽ bị coi là đã gửi.

### 4.2. BoardMessage — bảng tin `text_display` (`minecraft/hust/v1/news/board`, retained)

```json
{
  "title": "TIN NÓNG HUST",
  "lines": [
    "<yellow>•</yellow> Lịch thi cuối kỳ 2026.1",
    "<yellow>•</yellow> <green>Học bổng KOVA 2026</green>",
    "",
    "<gray><italic>cập nhật 19:15 22/09/2026</italic></gray>"
  ],
  "world": "world",
  "x": 0, "y": 100, "z": 0
}
```

| Trường | Kiểu | Bắt buộc | Ghi chú |
|---|---|---|---|
| `title` | string | ✅* | Plugin tô `<red><bold>`; tối đa 100 ký tự hiển thị (không tính thẻ) |
| `lines` | string[] | ✅* | `""` = dòng trống. Tối đa 20 dòng (thừa hiện "(+N dòng)"), mỗi dòng ≤ 200 ký tự hiển thị. Được dùng thẻ MiniMessage an toàn |
| `world` | string | ✅ | Tên world trên server; không có world đó → bỏ qua, log WARNING |
| `x`, `y`, `z` | number | ✅ | **Bắt buộc là số JSON** (thiếu hoặc dạng chuỗi → bỏ qua cả bản tin, log WARNING). Hữu hạn, trị tuyệt đối ≤ 30.000.000. Vị trí phải thuộc vùng **đã được tạo** (đã có người đi qua), plugin không tự sinh địa hình |

\* Cần ít nhất tiêu đề hoặc một dòng không rỗng.

- **Xóa bảng**: publish payload **rỗng** với `retain=true` lên `minecraft/hust/v1/news/board`. Broker xóa bản tin retained, plugin gỡ mọi `TextDisplay` có tag `hust_board`.
- **Chỉ một bảng**: bản tin retained mới nhất quyết định nội dung và vị trí. Broker gửi lại bản tin retained mỗi lần plugin (kết nối lại và) subscribe, nên việc xử lý là idempotent.
- **Tìm/tạo**: plugin tìm `TextDisplay` có scoreboard tag `hust_board` (giữ quy ước của script RCON giai đoạn 1, script đó đã được xóa khỏi mã nguồn) trong hộp ±1.5 block quanh `(x, y, z)`. Có thì cập nhật chữ, kiểu và gỡ bản trùng; chưa có thì spawn mới (cấu hình ngay trong lúc spawn; nếu plugin khác hủy việc spawn thì giữ nguyên bảng cũ). Bảng được đánh dấu PDC `virtualcampus_dunglm:board`. Khi tọa độ đổi, bảng do plugin tạo ở vị trí cũ tự bị gỡ. Bảng gắn tag thủ công ở chỗ khác được giữ, chỉ bị gỡ khi xóa bảng.
- **Lưu trạng thái**: vị trí + UUID của bảng hiện tại (hoặc "đã xóa") được lưu trong PDC của world chính (`virtualcampus_dunglm:board_state`), ghi ra đĩa khi world được save (`level.dat` trên 1.21.1, thư mục `data/` của world trên Paper 26.x). Nhờ vậy sau khi khởi động lại, plugin vẫn dọn được bảng thừa ngay cả khi broker không còn bản tin retained.
- **Giao diện**: `Billboard.CENTER` (luôn quay về người chơi), nền kính mờ đen `ARGB(150, 0, 0, 0)`, chữ đổ bóng, căn giữa, rộng 250 px. Tiêu đề và các dòng nối bằng `<br>`, chuyển thành Component bằng MiniMessage.
- **MiniMessage an toàn**: nội dung từ worker chỉ được dùng thẻ màu, kiểu chữ (bold, italic, underlined, strikethrough, obfuscated), `gradient`, `rainbow`, `reset`. Thẻ khác (`click`, `hover`, `font`, `selector`, `nbt`...) và cả `<br>`/`<newline>` hiện nguyên dạng chữ, nên một dòng không thể tự đẻ thêm dòng. Tiêu đề và từng dòng được chuẩn hóa riêng (parse rồi serialize lại) trước khi nối bằng `<br><reset>`, nên thẻ chưa đóng, dấu `\` cuối dòng hay dấu nháy lẻ không làm dính/mất dòng khác. Dòng dài quá giới hạn (chữ hiển thị, hoặc markup thô > 1 KB với tiêu đề / 2 KB với mỗi dòng) bị cắt và hiện nguyên văn, mất định dạng của riêng dòng đó. Payload > 64 KB bị bỏ qua. Giới hạn markup thô chặn các chuỗi lồng hàng nghìn thẻ gây tràn stack (`StackOverflowError`) trên thread MQTT. Nếu component quá lớn (JSON > 30.000 ký tự, thường do quá nhiều gradient/rainbow) thì bỏ màu, giữ chữ, vì Paper 1.21.1 lưu `text` thành chuỗi NBT tối đa 64 KB. Ký tự `§` và ký tự điều khiển bị bỏ.
- **Chunk chưa nạp**: plugin tự nạp chunk (đã được tạo) tại vị trí bảng. Bảng thừa (đã xóa, ở vị trí cũ, bản trùng) nằm ở chunk chưa nạp được dọn khi chunk đó nạp lên (`EntitiesLoadEvent`). Việc gỡ chạy ở tick sau và xét lại theo trạng thái lúc gỡ, vì sự kiện có thể phát ngay trong lúc plugin đang chọn bảng.
- **Hạn chế**: MQTT không phát lại lệnh xóa. Nếu `--clear` được gửi khi plugin **không kết nối** (server tắt, đang kết nối lại), plugin không biết và bảng cũ vẫn hiện. Khi đó hãy gửi lại bảng mới hoặc `--clear` khi server đang chạy.
- Mọi thao tác với entity chạy trên main thread (`runTask`); thread MQTT chỉ parse JSON và dựng Component.

### 4.3. Hall of Fame — "Con đường danh dự" (request/reply, `minecraft/hust/v1/halloffame/*`)

Người chơi gõ `/vinhdanh <mssv>`; Worker tải ảnh đại diện, dither về bảng màu bản đồ Minecraft rồi gửi về;
plugin vẽ lên `MapView` và đưa thẳng bản đồ vào túi đồ của người gõ lệnh.

```
/vinhdanh 20235686 ─► HallOfFameCommand ─► publish minecraft/hust/v1/halloffame/req
                       │ track(reqId) + hẹn giờ 15s                    │
                       │                            halloffame_worker.py: GET anhdaidien?mssv=...
                       │                            → cắt vuông → 128x128 → Floyd-Steinberg → Base64
người chơi ◄─ runTask ◄─ HallOfFameHandler (ghép reqId) ◄── minecraft/hust/v1/halloffame/res/{serverId} ◄┘
```

#### 4.3.1. HallOfFameRequest — Plugin → Worker (`minecraft/hust/v1/halloffame/req`)

```json
{
  "reqId": "7f0c2a64-3b1e-4c1a-9d5e-2f8b6a0e9c11",
  "playerUuid": "069a79f4-44e9-4726-a5be-fca90e38aaf5",
  "mssv": "20235686",
  "serverId": "server-paper-1"
}
```

| Trường | Kiểu | Ghi chú |
|---|---|---|
| `reqId` | string (UUID) | Mã tương quan, duy nhất mỗi lần gõ lệnh |
| `playerUuid` | string (UUID) | Người nhận bản đồ; worker không dùng, chỉ để truy vết |
| `mssv` | string | Mã số sinh viên; cả hai phía kiểm tra `^[A-Za-z0-9]{4,15}$`, plugin tự viết hoa |
| `serverId` | string | `MyMqttPlugin.SERVER_ID`; worker chỉ trả lời nếu khớp `^[A-Za-z0-9._-]{1,64}$` |

#### 4.3.2. HallOfFameResponse — Worker → Plugin (`minecraft/hust/v1/halloffame/res/{serverId}`)

```json
{
  "reqId": "7f0c2a64-3b1e-4c1a-9d5e-2f8b6a0e9c11",
  "success": true,
  "data": {
    "studentId": "20235686",
    "name": "Lê Minh Dũng",
    "achievements": ["Sinh viên IT-E6, Đại học Bách khoa Hà Nội", "Đồ án: Virtual Campus"],
    "imageBase64": "..."
  },
  "errorMessage": ""
}
```

Khi thất bại: `{"reqId": "...", "success": false, "data": null, "errorMessage": "Không tìm thấy ảnh của mã số sinh viên 99999999."}`

| Trường | Kiểu | Ghi chú |
|---|---|---|
| `reqId` | string | Bắt buộc; plugin bỏ qua phản hồi có reqId không còn chờ (trễ, trùng QoS 1, của server khác) |
| `success` | boolean | `true` = có `data` |
| `data.studentId` | string | Khóa để tái sử dụng mã bản đồ và đặt tên file cache |
| `data.name` | string | Tên hiển thị của vật phẩm; rỗng thì plugin hiện "Sinh viên `<mssv>`". Cả hai phía cắt còn 64 ký tự |
| `data.achievements` | string[] | Mỗi dòng là một dòng mô tả (lore); tối đa 6 dòng, mỗi dòng 128 ký tự (cắt ở cả worker lẫn plugin, vì chuỗi này đi thẳng vào NBT của vật phẩm) |
| `data.imageBase64` | string | Base64 của **đúng 16.384 byte** chỉ số màu bản đồ (128×128), dài 21.848 ký tự |
| `errorMessage` | string | Thông báo tiếng Việt hiển thị thẳng cho người chơi |

#### 4.3.3. Hành vi hai phía

- **Plugin** (`HallOfFameCommand` + `HallOfFameHandler` + `HallOfFameMaps`):
  1. Kiểm tra: chỉ người chơi, quyền `hust.halloffame.use`, mã số hợp lệ, MQTT đang kết nối, mỗi người chơi tối đa **1** yêu cầu đang chờ.
  2. `track(reqId)` (lớp dùng chung `PendingRequests`) và hẹn giờ **15 giây** trước khi publish; publish lỗi thì hủy và báo ngay.
  3. Thread MQTT chỉ giải mã Base64 và kiểm tra đúng 16.384 byte; payload > 128 KB (đo theo **byte**, trước khi dựng chuỗi) bị bỏ. Phản hồi có `studentId` không khớp `^[A-Za-z0-9]{4,15}$` cũng bị bỏ, vì bản đồ là tài nguyên vĩnh viễn. Mọi thao tác bản đồ/vật phẩm chạy trên main thread.
  4. Bản đồ: dùng lại `mapId` đã lưu cho mã số đó (`plugins/VirtualCampus_DungLM/halloffame/maps.yml`, lưu kèm UID của world — world tạo lại thì không dùng lại mã cũ để khỏi vẽ đè bản đồ của người chơi khác), không có thì `Bukkit.createMap()`. Cache giữ tối đa 200 mục gần nhất, quá thì bỏ mục cũ nhất và xóa file ảnh (file `world/data/map_<id>.dat` thì Bukkit không có API xóa). Gỡ hết renderer cũ (kể cả renderer địa hình), gắn renderer vẽ ảnh **một lần**, `setLocked(true)`, tắt hiển thị vị trí người chơi.
  5. Ảnh cũng được lưu ra `plugins/VirtualCampus_DungLM/halloffame/<mssv>.map` (16 KB) và gắn lại renderer trong `onEnable`: bản đồ đã phát vẫn hiện ảnh sau khi khởi động lại server (renderer không được server lưu, và phản hồi thì không retained).
  6. Vật phẩm `FILLED_MAP` có tên = tên sinh viên, mô tả = MSSV + thành tích; túi đồ đầy thì rơi dưới chân người chơi.
- **Worker** (`halloffame_worker.py`):
  1. `GET https://api.toolhub.app/hust/anhdaidien?mssv=<mssv>` (JPEG ~399×599; 404 → "Không tìm thấy ảnh...").
  2. Cắt vuông lệch lên trên 10% (ảnh chân dung 2:3, tránh cắt mất mặt) → resize 128×128 (LANCZOS) → `Image.quantize(palette, dither=FLOYDSTEINBERG)`.
  3. Bảng màu nhúng trong worker: 61 màu cơ bản × 4 độ sáng (180/220/255/135, chia lấy nguyên cho 255) = chỉ số **4–247**; chỉ số 0–3 trong suốt nên không dùng. Bảng này trích thẳng từ `org.bukkit.map.MapPalette` của paper-api 1.21.1 và đã đối chiếu khớp 244/244 chỉ số.
  4. Tên và thành tích đọc từ `halloffame_students.json` (tự nạp lại khi file đổi); không có thì chỉ hiện mã số sinh viên.
  5. Ngân sách **12 giây** mỗi request (plugin chờ 15 giây), 2 luồng xử lý, bỏ qua request retained hoặc lớn hơn 64 KB, request thiếu `reqId`/`serverId` chỉ ghi log.
  6. `halloffame_students.json` hỏng hoặc sai kiểu (ví dụ `"achievements": 5`) chỉ ghi log lỗi, worker vẫn chạy; tên cắt 64 ký tự, mỗi dòng thành tích 128 ký tự, tối đa 6 dòng.

## 5. Data Schema: Các luồng Request-Reply (học phần, trợ lý ảo)

### 5.1. CourseRequest — Plugin → Worker (`minecraft/hust/v1/course/req`)

```json
{
  "reqId": "7f0c2a64-3b1e-4c1a-9d5e-2f8b6a0e9c11",
  "playerUuid": "069a79f4-44e9-4726-a5be-fca90e38aaf5",
  "query": "IT3100",
  "serverId": "server-paper-1"
}
```

| Trường | Kiểu | Ghi chú |
|---|---|---|
| `reqId` | string (UUID) | Mã tương quan (correlation id), duy nhất cho mỗi lần gõ lệnh |
| `playerUuid` | string (UUID) | Người gõ lệnh; worker không dùng, chỉ để log/truy vết |
| `query` | string | Plugin chuẩn hóa NFC, bỏ ký tự vô hình, gộp khoảng trắng; dài 2–40 ký tự (worker chấp nhận 2–64) |
| `serverId` | string | `MyMqttPlugin.SERVER_ID` = `server-paper-1`. Worker chỉ trả lời nếu khớp `^[A-Za-z0-9._-]{1,64}$` (một cấp topic, không chứa `/ + #`) |

### 5.2. CourseResponse — Worker → Plugin (`minecraft/hust/v1/course/res/{serverId}`)

```json
{
  "reqId": "7f0c2a64-3b1e-4c1a-9d5e-2f8b6a0e9c11",
  "success": true,
  "data": {
    "code": "IT3100",
    "name": "Lập trình hướng đối tượng",
    "englishName": "Object-Oriented Programming",
    "credits": 2,
    "tuitionCredits": 3,
    "duration": "2(2-1-0-4)",
    "department": "TCNTT",
    "prerequisites": "",
    "weight": 0.7,
    "objectives": "Sinh viên có được các kiến thức cơ bản của lập trình ... làm chủ các kỹ...",
    "content": "Tổng quan về lập trình hướng đối tượng. Các kỹ thuật làm việc với hằng, biến, ...",
    "treeUrl": "https://api.toolhub.app/hust/hocphan/IT3100?type=svg",
    "exactMatch": true,
    "totalMatches": 16,
    "nameMatches": 0,
    "otherMatches": ["BIT3100", "IT3100E", "IT3100Q", "IT3120", "IT4082E", "IT4100", "..."],
    "query": "IT3100"
  },
  "errorMessage": ""
}
```

Khi thất bại: `{"reqId": "...", "success": false, "data": null, "errorMessage": "Không tìm thấy học phần nào khớp với \"ZZZ9999\"."}`

| Trường | Kiểu | Ghi chú |
|---|---|---|
| `reqId` | string | Bắt buộc; plugin bỏ qua phản hồi có reqId không còn chờ (trễ, trùng QoS 1, của server khác) |
| `success` | boolean | `true` = có `data` |
| `data` | object \| null | `null` khi `success = false` |
| `errorMessage` | string | Thông báo tiếng Việt hiển thị thẳng cho người chơi; `""` khi thành công |

Các trường của `data` (worker ánh xạ từ cột API sang tên ổn định, plugin không phụ thuộc tên cột tiếng Việt):

| Trường | Kiểu | Cột API | Ghi chú |
|---|---|---|---|
| `code` | string | Mã học phần | |
| `name` / `englishName` | string | Tên học phần / Tên tiếng anh | |
| `credits` / `tuitionCredits` / `weight` | number \| null | Số tín chỉ / TC học phí / Trọng số | `3.0` gửi thành `3`; NaN/∞ → `null` |
| `duration` | string | Thời lượng | Ví dụ `2(2-1-0-4)` |
| `department` | string | Viện Quản lý | |
| `prerequisites` | string | Học phần điều kiện | Plugin biến từng mã trong chuỗi thành link `/hocphan <mã>` |
| `objectives` / `content` | string | Mục tiêu / Nội dung | Bỏ gạch đầu dòng, gộp dòng, **≤ 150 ký tự tính cả `...`** (mọi trường chữ đều bị giới hạn này) |
| `treeUrl` | string | — | Ảnh SVG cây học phần điều kiện (nút "Cây học phần ➜") |
| `exactMatch` | boolean | — | `true` nếu mã khớp đúng `query` (không phân biệt hoa thường); `false` = đang hiện kết quả đầu tiên |
| `totalMatches` | number | header `X-Total-Matches` | Tổng số dòng API trả về |
| `nameMatches` | number | — | Số học phần có tên trùng đúng `query` (không phân biệt hoa thường). "Giải tích I" = 12 → plugin cảnh báo "Có 12 học phần tên…" |
| `otherMatches` | string[] | — | ≤ 10 mã khác. Thứ tự: mã chứa chuỗi tìm kiếm (BIT3100, IT3100E), rồi học phần cùng tên, rồi theo thứ tự API |
| `query` | string | — | Chuỗi người hỏi (worker ghép theo từng request, không nằm trong cache) |

### 5.3. Hành vi hai phía

- **Plugin** (`CourseCommand` + `CourseLookupHandler`):
  1. Kiểm tra: chỉ người chơi, quyền `hust.course.lookup`, từ khóa 2–40 ký tự, MQTT đang kết nối, mỗi người chơi tối đa **1** yêu cầu đang chờ.
  2. `track(reqId)` lưu `pendingRequests` (ConcurrentHashMap reqId → UUID) và hẹn giờ **10 giây** (BukkitScheduler) **trước** khi publish; publish lỗi thì `cancel(reqId)` và báo ngay.
  3. Phản hồi (thread Paho) và timeout (main thread) cùng gọi `pendingRequests.remove(reqId)`: bên nào lấy được trước thì báo cho người chơi, nên người chơi nhận đúng một thông báo.
  4. UI dựng trên thread Paho, gửi bằng `runTask` tới đúng người chơi (nếu vẫn online). Mã học phần chỉ được đưa vào click `run_command`/`copy_to_clipboard` nếu khớp `^[A-Za-z0-9]{2,15}$`; link chỉ mở nếu là http(s).
  5. Dòng ⚠ hiện khi `exactMatch = false`, trừ khi người chơi gõ đúng tên của học phần duy nhất mang tên đó.
- **Worker** (`course_worker.py`):
  1. Gọi `GET https://api.toolhub.app/hust/HocPhan?search={query}`; bỏ BOM ở tên cột (`"\ufeffSTT"`) và đầu body.
  2. Ưu tiên dòng có mã khớp **chính xác** `query` (không phân biệt hoa thường), nếu không có thì lấy dòng đầu tiên.
  3. Cache kết quả đã xử lý 10 phút (LRU 512 mục); lỗi mạng không cache.
  4. Ngân sách **8 giây** mỗi request tính từ lúc nhận: kết nối + chờ header được chia trong phần còn lại (tối đa 2.5s + 5s); body đọc bằng `read1()` với timeout socket đặt lại theo thời gian còn lại trước mỗi lần đọc. Hết hạn thì trả lỗi "quá chậm/quá tải" trước khi plugin hết 10 giây. Riêng phân giải DNS không giới hạn được.
  5. Bỏ qua request retained; request thiếu `reqId`/`serverId` hợp lệ chỉ ghi log (không biết trả lời về đâu).
  6. Ctrl+C: bỏ các request đang xếp hàng, chờ request đang xử lý xong (tối đa ~8 giây), không publish sau khi dừng.

### 5.4. Trợ lý ảo Google Gemini (`minecraft/hust/v1/ai/*`)

AiRequest — Plugin → Worker (`minecraft/hust/v1/ai/req`):

```json
{
  "reqId": "8f1c1f4e-...",
  "playerUuid": "0c1b...-...",
  "query": "Học phần IT3100 học những gì?",
  "serverId": "server-paper-1"
}
```

AiResponse — Worker → Plugin (`minecraft/hust/v1/ai/res/server-paper-1`):

```json
{
  "reqId": "8f1c1f4e-...",
  "success": true,
  "data": { "answer": "IT3100 là học phần Lập trình hướng đối tượng, 3 tín chỉ..." },
  "errorMessage": ""
}
```

Khi lỗi: `success = false`, `data = null`, `errorMessage` là câu tiếng Việt hiển thị thẳng cho người chơi
(hết hạn mức, API key sai, mô hình từ chối trả lời…).

**Hành vi hai phía**

- **Plugin** (`AiCommand` + `AiHandler`): dùng lại đúng cơ chế của `/hocphan` qua `PendingRequests` — `track(reqId)`
  và hẹn giờ **15 giây** trước khi publish, publish lỗi thì `cancel(reqId)`; phản hồi (thread Paho) và timeout
  (main thread) tranh nhau `remove(reqId)` nên người chơi chỉ nhận đúng một thông báo. Mỗi người chơi tối đa **1**
  câu hỏi đang chờ; câu hỏi dài 3–200 ký tự. Câu trả lời của mô hình là **dữ liệu không tin cậy**: bị `clean` (bỏ ký
  tự điều khiển và mã màu `§`), cắt còn 600 ký tự rồi `escapeTags` nên mọi thẻ MiniMessage chỉ hiện thành chữ,
  không thể chèn `click`/`hover`. Payload > 32 KB hoặc retained bị bỏ qua.
- **Worker** (`ai_worker.py`): gọi `google-generativeai` với model `gemini-1.5-flash` (đổi bằng `--model`), API key
  lấy từ biến môi trường `GEMINI_API_KEY` hoặc `--api-key`. System prompt bắt mô hình đóng vai trợ lý ĐHBK Hà Nội,
  trả lời tiếng Việt, **tối đa 150 ký tự**, không markdown, không viết nháp/suy luận và **không xuống dòng** (chat
  Minecraft vỡ giao diện nếu nhiều dòng). Ngân sách **12 giây** mỗi câu hỏi (plugin chờ 15s),
  `max_output_tokens = 120` (ít token → trả lời nhanh, khoảng 5–8 giây), `temperature = 0.7`, 2 luồng xử lý song
  song. Câu trả lời được ép về một dòng ngay khi trích xuất (`_one_line`), gỡ markdown sót, gộp khoảng trắng và
  cắt ở trần an toàn 400 ký tự. Bỏ qua request retained, request > 64 KB, JSON hỏng, thiếu `reqId` hoặc `serverId`
  không khớp `^[A-Za-z0-9._-]{1,64}$`.

## 6. Quy tắc lọc người nhận Breaking News (chạy trên main thread)

1. Người chơi phải có quyền `hust.news.receive` (mặc định ai cũng có).
2. Nếu `audience.worlds` khác rỗng, người chơi phải đang ở một trong các world đó.
3. Nếu `audience.roles` khác rỗng, người chơi phải có ít nhất một quyền `hust.role.<role>`.
4. Tin `HIGH` luôn được gửi. Tin khác chỉ đến người đã đăng ký chuyên mục (`/hustnews`, lưu trong PDC).

Cách hiển thị theo mức ưu tiên: `HIGH` = chat + title + tiếng chuông. `NORMAL` = chat + action bar + tiếng "pling". `LOW` = chỉ chat.
Bản tin có `retained = true` và payload rỗng đều bị bỏ qua.

## 7. Lệnh và quyền

| Lệnh | Tác dụng |
|---|---|
| `/hustnews` (alias `/news`, `/tintuc`) | Xem trạng thái (OP thấy thêm trạng thái MQTT) |
| `/hustnews all` / `off` | Nhận tất cả / chỉ nhận tin khẩn |
| `/hustnews only\|add\|remove <mục...>` | Chọn chuyên mục (có gợi ý Tab) |
| `/hocphan <mã học phần \| từ khóa>` (alias `/tracuuhp`) | Tra cứu học phần. Từ khóa là tìm gần đúng (API tìm chuỗi con trên mọi cột), hiện kết quả đầu tiên |
| `/vinhdanh <mssv>` (alias `/halloffame`) | Nhận bản đồ ảnh sinh viên trên Con đường danh dự |
| `/hoidap <câu hỏi>` (alias `/hoi`, `/ai`) | Hỏi trợ lý ảo HUST (Google Gemini). Câu hỏi 3–200 ký tự, chờ tối đa 15 giây, mỗi lúc 1 câu |

Quyền: `hust.news.receive` (true), `hust.news.subscribe` (true), `hust.news.admin` (op), `hust.course.lookup` (true), `hust.halloffame.use` (true), `hust.ai.use` (true), `hust.role.sinhvien|giangvien|khach` (false, gán bằng LuckPerms).

## 8. Build và chạy

> **Kết nối production**: plugin mặc định nối tới broker của thầy `tcp://mqtt.toolhub.app:1883`, tài khoản `dunglm`.
> ACL của broker chỉ cho phép topic bắt đầu bằng `minecraft/`, nên mọi topic của đồ án đã đổi tiền tố thành
> `minecraft/hust/v1/...`. **Các worker Python vẫn mặc định `127.0.0.1:1883`**: khi chạy với broker của thầy phải
> truyền tham số, ví dụ:
> ```bat
> python rss_worker.py --host mqtt.toolhub.app --port 1883 --username dunglm --password <mật_khẩu>
> python course_worker.py --host mqtt.toolhub.app --port 1883 --username dunglm --password <mật_khẩu>
> python halloffame_worker.py --host mqtt.toolhub.app --port 1883 --username dunglm --password <mật_khẩu>
> python ai_worker.py --host mqtt.toolhub.app --port 1883 --username dunglm --password <mật_khẩu>
> python tests/test_board.py            # các script test vẫn dùng broker local, sửa BROKER_HOST nếu cần
> ```
> Muốn quay lại thử ở máy mình: sửa `broker-uri` trong `plugins/VirtualCampus_DungLM/config.yml` về
> `tcp://127.0.0.1:1883` và để trống `username`/`password`.

```bat
cd mqtt-plugin
mvnw.cmd clean package
copy target\VirtualCampus_DungLM.jar ..\paper-server\plugins\
```
- Máy hiện chưa cài Maven nên dùng `mvnw.cmd` (tự tải Maven 3.9.11 ở lần chạy đầu).
- Trước lần build đầu tiên, phải tạo tay file `mqtt-plugin/.mvn/wrapper/maven-wrapper.properties`
  (công cụ của Claude không được phép ghi vào thư mục `.mvn`), nội dung:
  ```properties
  wrapperVersion=3.3.4
  distributionType=only-script
  distributionUrl=https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.9.11/apache-maven-3.9.11-bin.zip
  ```
- Chạy Mosquitto trước (không bắt buộc, plugin sẽ tự thử kết nối lại).
- Khởi động server bằng `paper-server/start.bat`.
- Cấu hình nằm ở `paper-server/plugins/VirtualCampus_DungLM/config.yml` (tên thư mục theo `name:` trong plugin.yml).
- Tên file jar cố định là `VirtualCampus_DungLM.jar` (không kèm số phiên bản) để không đè jar của nhóm khác trên máy chủ của thầy.
- Cài thư viện Python: `pip install -r python-worker/requirements.txt`.
- Tin nóng (tin giả để test plugin): chạy từng cell trong `python-worker/tests/test_breaking_news.py`.
- Tin nóng thật từ RSS: mở terminal riêng, `cd python-worker` rồi `python rss_worker.py` (Ctrl+C để dừng).
  - Xem trước, không gửi và không ghi `sent_news.json`: `python rss_worker.py --once --dry-run`.
  - Test phân loại/chống trùng với feed mẫu, không cần MQTT: `python tests/test_rss_worker.py`. Thêm `--mqtt` sẽ gửi các tin **`[TEST] ...`** (có 1 tin KHẨN) lên broker thật, script hỏi lại trước khi gửi: chỉ dùng khi không có ai trong server.
  - Muốn gửi lại từ đầu: tắt worker rồi xóa `sent_news.json`.
- Con đường danh dự: mở terminal riêng, `cd python-worker` rồi `python halloffame_worker.py` (chạy suốt; Ctrl+C để dừng). Trong game gõ `/vinhdanh 20235686`.
  - Xem trước ảnh không cần MQTT: `python halloffame_worker.py --lookup 20235686` (lưu `halloffame_preview.png`); thêm `--no-dither` để so sánh.
  - Test không cần Minecraft: `python tests/test_halloffame.py` (lưu ảnh nhận được thành `tests/halloffame_<mssv>.png`).
  - Sửa tên/thành tích trong `halloffame_students.json`; worker tự nạp lại, không cần khởi động lại.
- Bảng tin `text_display`: `python tests/test_board.py` (bảng mẫu tại `world` (0, 100, 0); `--x/--y/--z/--world` để đổi chỗ), `--clear` để gỡ bảng và xóa bản tin retained, `--dry-run` để chỉ in JSON.
  - Chỉ chạy **một** `rss_worker.py`; bản thứ hai sẽ báo lỗi và thoát (mã 2). `--once` thoát với mã 1 nếu còn tin chưa gửi hoặc không tải được nguồn nào, mã 130 nếu bị Ctrl+C. Script test thoát mã 1 nếu có kiểm tra thất bại.
- Trợ lý ảo: lấy API key miễn phí tại <https://aistudio.google.com/apikey>, đặt biến môi trường rồi chạy worker:
  ```bat
  setx GEMINI_API_KEY "AIza..."     :: chỉ cần 1 lần, phải MỞ LẠI cửa sổ terminal
  cd python-worker
  python ai_worker.py               :: chạy suốt; Ctrl+C để dừng
  ```
  - Không muốn lưu biến môi trường: `python ai_worker.py --api-key AIza...`.
  - Hỏi thử ngay trong terminal, không cần MQTT lẫn Minecraft: `python ai_worker.py --ask "Học phí kỳ này bao nhiêu?"`.
  - API key mới đôi khi không dùng được `gemini-1.5-flash` (lỗi 404): chạy `python ai_worker.py --list-models` rồi
    chọn model khác bằng `--model gemini-2.0-flash`.
  - Trong game gõ `/hoidap Học phần IT3100 học những gì?`. Worker chưa chạy → sau 15 giây plugin báo hết hạn chờ.
- Tra cứu học phần: mở terminal riêng, `cd python-worker` rồi `python course_worker.py` (để chạy suốt; Ctrl+C để dừng).
  - Thử nhanh không cần MQTT: `python course_worker.py --lookup IT3100`.
  - Thử không cần Minecraft: `python tests/test_course_lookup.py` (plugin mô phỏng, dùng serverId `server-test`).
  - Không chạy 2 worker cùng lúc trên một broker: cả hai sẽ cùng trả lời (plugin chỉ lấy bản đầu, nhưng API bị gọi 2 lần).

## 9. Kết quả kiểm thử

### 9.1. Breaking News (15/09/2026, sandbox)

Môi trường: Paper 1.21.1 (build 133, Java 21) và Paper 26.1.2 (build 64, Java 25), Mosquitto 2, 3 bot mineflayer.
- ✅ Lọc đúng 100% các kịch bản: HIGH bỏ qua lựa chọn cá nhân; lọc theo chuyên mục, vai trò (OP không tự có quyền đã khai báo `default:false`) và world.
- ✅ Chống trùng id, bỏ qua tin cũ, bỏ qua tin retained. JSON hỏng hoặc sai kiểu chỉ ghi WARNING, không rớt kết nối.
- ✅ Broker tắt lúc server khởi động: plugin thử lại 2→4→8→16→32→60s rồi kết nối được. Broker restart: tự kết nối lại và subscribe lại.
- ✅ Gửi dồn 300 tin QoS 1: không mất tin nào, không rớt kết nối.
- ✅ Tắt server khi đang chờ thử lại hoặc đang kết nối dở: thoát sạch trong khoảng 1 giây, không có exception.
- ✅ Nút "[Đọc chi tiết]" (open_url), "[Tắt mục …]" (run_command), tooltip, title, action bar và âm thanh đều hiển thị đúng.

### 9.2. Tra cứu học phần (22/09/2026, chưa test trong game)

Môi trường: Windows 11, Mosquitto (service), Python 3.14 + paho-mqtt 2.1.0, API toolhub thật. Không khởi động server Minecraft.
- ✅ `course_worker.py` + plugin mô phỏng qua Mosquitto: `IT3100` chọn đúng IT3100 dù API trả BIT3100 lên đầu; `it3100e` không phân biệt hoa thường; `lập trình` (cả dạng NFD) → kết quả đầu tiên; mã không tồn tại và từ khóa quá ngắn → thông báo lỗi. Độ trễ khứ hồi 25–300 ms khi gọi API, ~1 ms khi trúng cache.
- ✅ Phản hồi thật của worker đi qua đúng code plugin (Gson → `CourseResponse` → `CourseRenderer`): hiển thị đủ thẻ, click chỉ gồm `/hocphan <mã>`, chép mã, mở `treeUrl`; "Giải tích I" hiện cảnh báo 12 học phần cùng tên.
- ✅ Harness Java (MqttService/CourseLookupHandler/CourseCommand thật, scheduler giả, Mosquitto thật): 40/40 lần phản hồi đến sát mốc timeout, người chơi nhận đúng 1 thông báo; 3 bản phản hồi trùng reqId → giao 1 lần; publish không chặn main thread (~68 µs).
- ✅ Publish QoS 1 dồn dập: với `maxInflight` mặc định (10) bị lỗi 32202 từ khoảng publish thứ 11–16; với 1000 thì dồn 50 publish không lỗi.
- ✅ Worker: request JSON hỏng/lồng sâu/số khổng lồ, `serverId` chứa `/` hoặc `+`, request retained đều bị bỏ qua có log.
- ✅ API giả lập chậm: gửi nhỏ giọt → lỗi "quá chậm" sau 8,0 s; treo giữa body hoặc chậm header → "quá chậm" sau ~5 s. API thật: `search=an` (2,4 MB) đọc xong trong ~0,5 s.
- ⏳ Cần test trong game: lệnh `/hocphan`, hover/click, âm thanh, timeout khi tắt worker, người chơi thoát giữa chừng.

### 9.3. Worker RSS (22/09/2026, chưa test trong game với tin thật)

Môi trường: Windows 11, Python 3.14 + feedparser 6.0.14, feed HUST thật, Mosquitto (service).
- ✅ Feed mẫu 16 bài (`tests/test_rss_worker.py`, publisher giả): phân loại đúng cả 7 chuyên mục/luật, gồm các ca khó: "báo" ≠ "bão", "tuyển sinh viên", "Điểm chuẩn" trong mục chung, "Thời khoá biểu học kì", "nghỉ lễ", tiêu đề chứa `<...>`, bài không có GUID, bài theo mục URL `khoa-hoc-cong-nghe-dmst`. HTML trong tóm tắt được bóc sạch (bỏ cả `<script>`), `&#55357;` hỏng không làm hỏng feed.
- ✅ Chống gửi lặp: 14 tin mới gửi đúng 5 + 5 + 4 qua 3 chu kỳ theo thứ tự thời gian, bỏ 1 bài cũ 3 ngày, 1 bản trùng GUID; khởi động lại (nạp `sent_news.json`) không gửi lại tin nào.
- ✅ Qua Mosquitto thật (phiên bản đầu, trước các sửa đổi theo review; lớp `Publisher` không đổi): subscriber nhận đủ 9 tin, QoS 1, retain = false, đúng các trường của schema BreakingNews.
- ✅ Feed thật (`--once --dry-run`): 30 bài, chỉ các bài < 24 giờ được đưa ra; giờ đăng sửa đúng theo trang bài viết (RSS ghi 16:09 → thật 16:20), có tóm tắt từ nội dung bài; không tạo file state.
- ✅ Khóa 2 tiến trình, file state hỏng/sai cấu trúc (dry-run không đổi tên file), state là thư mục → dừng với mã 2.
- ⚠️ 22/09 12:5x: trong lúc test, 9 tin mẫu (bản cũ chưa có tiền tố `[TEST]`, có 1 tin KHẨN "nghỉ học do bão số 5") đã bị gửi nhầm vào server local đang chạy. Đó là tin giả; từ đó script test dán nhãn `[TEST]` và hỏi lại trước khi gửi thật.

### 9.4. Bảng tin text_display (22/09/2026, chưa test trong game)

Môi trường: build với paper-api 1.21.1; không khởi động server Minecraft.
- ✅ `mvnw.cmd clean package`: BUILD SUCCESS.
- ✅ Payload thật của `tests/test_board.py` đi qua đúng code plugin (Gson → `BoardMessage` → `BoardHandler.render`): tiêu đề và 5 dòng đúng thứ tự, gradient/màu hợp lệ; thẻ `click`/`hover`/`font` chỉ còn là chữ, JSON component không chứa click/hover/font; 25 dòng → 20 dòng + "(+5 dòng)"; thiếu world, tọa độ NaN, nội dung rỗng, `lines` sai kiểu đều bị từ chối.
- ✅ Ca khó (sau review): dòng kết thúc bằng `\`, dấu nháy lẻ `<red:'...`, `<br>` lặp 50 lần, thẻ đóng thừa trong tiêu đề, 20 dòng rainbow 190 ký tự → không mất/dính dòng, `<br>` chỉ là chữ (3 dòng thay vì hơn 1000), bảng khổng lồ tự bỏ màu (JSON ~4 KB).
- ✅ Review đối kháng (4 agent, đọc bytecode Paper 26.1.2): sửa lỗi bảng vừa được chọn bị gỡ ở tick sau (sự kiện nạp entity phát ngay trong `getChunkAt`), lưu trạng thái vào PDC của world, không sinh chunk mới, kiểm tra spawn bị hủy, bắt buộc x/y/z.
- ✅ Review hồi quy (2 agent): sửa 2 lỗi major. (1) Dòng quá dài chứa `<br>`/dấu nháy lẻ từng làm hiện 1001 dòng hoặc mất dòng khác. (2) Chuỗi lồng khoảng 3000 thẻ gây `StackOverflowError` trên thread Paho, làm MQTT rớt kết nối và lặp vô hạn (broker gửi lại bản tin retained). Harness chạy trên thread với stack mặc định: 11/11 ca tấn công đúng số dòng, kể cả 20 000 thẻ lồng nhau.
- ✅ `tests/test_board.py` trên topic nháp (không phải `hust/`): subscriber mới nhận bản tin với cờ retain = 1; sau `--clear` broker không còn bản tin retained.
- ⏳ Cần test trong game: tạo/cập nhật/dời/xóa bảng, bảng ở chunk chưa nạp, khởi động lại server (bảng giữ nguyên, broker gửi lại bản tin retained).

### 9.5. Con đường danh dự (23/09/2026, chưa test trong game)

Môi trường: Python 3.14 + Pillow 12.3, API ảnh thật, Mosquitto; build với paper-api 1.21.1. Không khởi động server Minecraft.
- ✅ Bảng màu: trích 248 chỉ số từ `MapPalette` của paper-api, xác nhận công thức `màu cơ bản × (180/220/255/135) // 255` khớp **244/244** chỉ số → worker chỉ cần nhúng 61 màu cơ bản.
- ✅ Worker `--lookup 20235686`: ảnh thật (JPEG 399×599) → 16.384 byte, Base64 21.848 ký tự; ảnh xem trước rõ mặt. Bản `--no-dither` để so sánh: với ảnh thẻ nền phẳng, bản **không** dither trông sạch hơn (dither tạo nhiễu ô cờ ở vùng nền/da), bản có dither giữ chuyển sắc tốt hơn.
- ✅ E2E qua Mosquitto (chạy trên topic nháp vì server đang bật): 16.384 byte, chỉ số màu 10–246 (đều ≥ 4), QoS 1, retain=false, 284 ms lần đầu / 23 ms lần sau; mã số không có ảnh, sai định dạng, JSON hỏng, `serverId` chứa `/` đều xử lý đúng.
- ✅ Phía Java (harness với `target/classes`): JSON phản hồi thật → `HallOfFameResponse` → Base64 → đúng 16.384 byte; vẽ lại bằng `MapPalette` của Bukkit ra **đúng bức ảnh** (hai phía thống nhất chỉ số màu). Phản hồi thiếu `data`, Base64 rác (giải mã ra 11 byte), `achievements` sai kiểu, thiếu `reqId` đều bị từ chối.
- ✅ Review đối kháng (4 agent, có đọc bytecode Paper 26.1.2): xác nhận `PendingRequests` giữ nguyên hành vi của `/hocphan`; renderer dùng chung canvas nên người xem thứ hai vẫn thấy ảnh; `setLocked(true)` không chặn renderer của plugin; chỉ số 247 không bị `CraftMapView` lọc mất. Đã sửa 9 phát hiện: tên/thành tích quá dài làm hỏng NBT vật phẩm (giờ cắt 64/128 ký tự ở cả hai phía), `studentId` lạ tạo bản đồ vĩnh viễn rồi quên, mã bản đồ cũ có thể chiếm bản đồ người chơi khác sau khi tạo lại world, cache phình vô hạn, payload đổi sang chuỗi trước khi kiểm tra kích thước, `"achievements": 5` làm worker nuốt request (lỗi major), thiếu pin `urllib3>=2.0` cho `read1()`, và log dựng `repr` của cả payload.
- ⏳ Cần test trong game: `/vinhdanh`, ảnh hiện trên bản đồ, cập nhật ảnh cho cùng mã số (mapId phải giữ nguyên), khởi động lại server (bản đồ cũ vẫn hiện ảnh), túi đồ đầy.

### 9.6. Trợ lý ảo Gemini (23/09/2026, chưa có API key thật, chưa test trong game)

Môi trường: Python 3.14 + google-generativeai 0.8.6, Mosquitto local; build với paper-api 1.21.1. Không khởi động server Minecraft.
- ✅ `mvnw.cmd clean package`: BUILD SUCCESS.
- ✅ Worker với client Gemini **giả** (18/18 kiểm tra): câu hỏi hợp lệ trả về đúng schema; câu quá ngắn/quá dài bị từ
  chối tại worker; lỗi của SDK thành `errorMessage` tiếng Việt; exception lạ vẫn trả lời lịch sự chứ không làm chết
  luồng; `response.text` ném `ValueError` (câu trả lời bị bộ lọc chặn) → chuỗi rỗng, đọc bù từ `candidates`.
- ✅ E2E qua Mosquitto trên topic nháp (`review/<hex>/ai/...`, không phải `minecraft/` vì server có thể đang bật):
  phản hồi đúng `{reqId, success, data{answer}, errorMessage}`, QoS 1, retain = false; request > 64 KB, JSON hỏng,
  `serverId` chứa `/`, thiếu `reqId` đều bị bỏ qua và không trả lời.
- ✅ Phía Java (harness với `target/classes`): Gson → `AiResponse` đúng cho phản hồi thật, `success=false`,
  thiếu `data`, `answer` rỗng, thiếu `reqId`, `data` sai kiểu (bắt `RuntimeException`, chỉ ghi log), `answer`
  5000 ký tự bị cắt còn 600. `AiHandler.render()`: câu trả lời chứa `<click:run_command:/op me>`, `<red>`,
  `<gradient>` chỉ hiện thành chữ — JSON component **không** có click/hover/font; mã màu `§c` bị bỏ.
- ✅ Import SDK không còn `FutureWarning` ("switch to google.genai") nhờ bọc `warnings.catch_warnings()`.
- ✅ Review đối kháng (4 agent review + 10 agent thẩm định): 10 phát hiện, 5 bị bác bỏ, đã sửa 4 lỗi thật —
  (1) **major**: `request_options={"timeout": ...}` chỉ là hạn của TỪNG lần thử; thư viện còn bọc ngoài một vòng
  retry cho lỗi 503 với deadline **600 giây**, nên Gemini quá tải là worker chiếm luồng tới 10 phút và Ctrl+C
  cũng treo theo → tự truyền `retry` chặn đúng bằng ngân sách còn lại, bắt thêm `RetryError`.
  (2) `AiHandler.render()` ghép chuỗi markup: `escapeTags` không escape dấu `\`, nên câu trả lời kết thúc bằng
  `\` (đường dẫn Windows, regex, LaTeX) nuốt mất thẻ `</white>` và in thẻ đó ra cho người chơi → dựng thẳng
  `Component.text(...)`, không đưa văn bản không tin cậy qua bộ phân tích markup nữa.
  (3) `/hoidap` đếm độ dài trước khi chuẩn hóa NFC nên từ chối nhầm câu hỏi gõ bằng bộ gõ "Unicode tổ hợp"
  (nở 1,23 lần) → chuyển `normalizeQuery` thành helper dùng chung trong `Models`, cả `/hocphan` và `/hoidap` dùng.
  (4) API key sai trả về **400 INVALID_ARGUMENT** (không phải 401/403) nên bị báo nhầm "Câu hỏi không hợp lệ" →
  nhận diện `API_KEY_INVALID` và báo đúng nguyên nhân.
- ✅ Kiểm chứng lại sau khi sửa: Java 32/32 (0–5 dấu `\` ở cuối, 10 kiểu chèn thẻ, fuzz 50.000 ca đều hiển thị
  đúng nguyên văn, không rò click/hover/font, không ném exception); Python 15/15 (retry bị chặn theo ngân sách,
  503 liên tục dừng sau ~1 giây thay vì 600 giây, 8 kiểu lỗi ánh xạ đúng thông điệp) và 18/18 test cũ vẫn xanh.
- ⏳ Chưa kiểm chứng được lời gọi Gemini **thật** (chưa có API key). Cần chạy `--ask` để xác nhận model và hạn mức.
- ⏳ Cần test trong game: `/hoidap`, âm thanh, timeout khi chưa chạy worker, người chơi thoát giữa chừng, chặn spam.

## 10. Tiến độ

- [x] Giai đoạn 1: RSS → RCON → `text_display` (Python) — đã thay hoàn toàn bằng MQTT; script `minecraft_news_rcon.py` và thư viện `mcrcon` đã gỡ khỏi mã nguồn
- [x] Thiết kế kiến trúc API Dữ liệu (MQTT, topic, schema)
- [x] Plugin MQTT lõi: `MqttService`, `TopicRouter`, `MqttHandler`
- [x] **Luồng Breaking News** (handler, lọc, UI, lệnh `/hustnews`, script test)
- [x] **Luồng Tra cứu học phần** (request/reply: `/hocphan`, `CourseLookupHandler`, `course_worker.py`, script test) — còn test trong game
- [x] **Worker thật: cào RSS** → phân loại `category`/`priority` → publish `minecraft/hust/v1/news/breaking` (`rss_worker.py`, lưu GUID/URL đã gửi trong `sent_news.json`)
- [x] **Bảng tin `text_display` qua MQTT** (`minecraft/hust/v1/news/board`, retained: `BoardHandler`, `tests/test_board.py`) — còn test trong game
- [x] **Con đường danh dự (Hall of Fame)**: Python xử lý ảnh Dithering → Base64 → MQTT → Java MapRenderer (`/vinhdanh`, `halloffame_worker.py`, cache `mssv -> mapId`) — còn test trong game
- [x] **Trợ lý ảo Google Gemini** (request/reply: `/hoidap`, `AiHandler`, `ai_worker.py` với `gemini-1.5-flash`) — còn test với API key thật và trong game
- [ ] Deploy lên server thầy cấp: firewall, ACL Mosquitto, tắt RCON public

## 11. Ghi chú về API học phần (toolhub)

- `GET https://api.toolhub.app/hust/HocPhan?search=<chuỗi>`, không cần auth.
  - Trả về `[{row:{...}, index, columns}]`, kèm header `X-Total-Matches`. Không có phân trang (`search=an` trả ~2.4 MB / 3741 dòng; toàn bộ CSDL ~6 MB), nên worker giới hạn 10 MB và chỉ cache kết quả đã xử lý.
  - Tìm chuỗi con trên **mọi cột** (kể cả Mục tiêu, Nội dung, Học phần điều kiện): `IT3100` trả cả `BIT3100` và các học phần có IT3100 trong phần điều kiện. Vì vậy tìm theo tên chỉ là gần đúng.
  - So khớp theo từng code point: chuỗi tiếng Việt dạng NFD không tìm thấy gì, nên cả plugin và worker đều chuẩn hóa NFC. Một số tên trong CSDL (~254/7955) lưu dạng tổ hợp lẫn lộn.
  - Tên cột đầu có BOM (`"\ufeffSTT"`). Trường "Mục tiêu"/"Nội dung" rất dài (tới ~1000 ký tự).
- `GET https://api.toolhub.app/hust/hocphan/{mã}?type=png|svg` trả về ẢNH cây học phần điều kiện (PNG ~150–350 KB, SVG ~25–60 KB); mã không tồn tại → 404.
- `GET https://api.toolhub.app/hust/anhdaidien?mssv=<mssv>` trả ảnh đại diện sinh viên: JPEG ~399×599 (~16 KB) nhưng header ghi `image/png`. Thiếu `mssv` → 404 `"chua co anh"`. Không có endpoint trả danh sách sinh viên (xem mục 4.3).

## 12. Bài học kỹ thuật / lưu ý

- RSS của HUST (NukeViet 4): `pubDate` đúng GIỜ theo UTC nhưng PHÚT bị ghi thành số tháng (bài đăng 16:20 +07 hiện `09:09 GMT`). `<description>` chỉ chứa ảnh, không có tóm tắt. Meta `article:published_time` của trang bài viết cũng sai định dạng (`2026-09-21+0716:20:00` = ngày + `+07` + giờ). Có RSS theo chuyên mục (`/vi/news/rss/<alias>/`, ví dụ `tin-tuc-su-kien`, `hoat-dong-chung`, `khoa-hoc-cong-nghe-dmst`) nhưng vẫn lẫn bài của chuyên mục khác; alias không tồn tại (kể cả `thong-bao`) trả về feed chung. Có thể thêm nhiều nguồn bằng `--feed` nhiều lần, worker tự bỏ bài trùng GUID/URL giữa các nguồn.

- Shade Paho: phải có `ServicesResourceTransformer` và loại chữ ký `META-INF/*.SF|*.RSA`.
- Paho `automaticReconnect` không thử lại lần kết nối đầu tiên và để lại Timer thread không phải daemon, nên plugin tự quản lý việc kết nối lại.
- Paho mặc định `maxInflight = 10`: publish QoS 1 dồn dập sẽ bị từ chối (lỗi 32202) dù broker vẫn chạy → đặt `setMaxInflight(1000)`.
- Dùng `MemoryPersistence` để Paho không tạo thư mục `paho…` rác trong thư mục server.
- Tránh đăng ký các topic filter chồng lấn (`minecraft/hust/#` cùng lúc với `minecraft/hust/v1/news/breaking`), vì broker có thể giao 2 bản của cùng một tin.
- MQTT 3.1.1: tin publish kèm `retain=true` vẫn đến subscriber đang online với cờ retain=0. Cờ retain=1 chỉ xuất hiện khi vừa subscribe.
- Retained là "trạng thái" chứ không phải "sự kiện": dùng cho bảng tin (worker ghi đè, plugin nhận lại sau mỗi lần kết nối), không dùng cho tin nóng. Muốn xóa phải publish payload rỗng kèm `retain=true`.
- Entity chỉ thấy được khi chunk đã nạp; `world.getChunkAt()` có thể phát `EntitiesLoadEvent` NGAY BÊN TRONG lời gọi (Paper 26.1.2), trước khi code phía sau chạy. Mọi việc dọn dẹp dời sang tick sau phải xét lại theo trạng thái lúc thực hiện.
- `world.getChunkAt()` với chunk chưa từng được tạo sẽ sinh địa hình trên main thread (giật lag): kiểm tra `isChunkGenerated` trước.
- Bản đồ Minecraft: `MapCanvas.setPixel(x, y, byte)` đã deprecated nhưng là cách duy nhất ghi thẳng chỉ số màu đã dither; `setPixelColor()` sẽ khớp màu lại, vừa chậm vừa hỏng kết quả dither. Mỗi `Bukkit.createMap()` sinh một mã bản đồ VĨNH VIỄN (`world/data/map_<id>.dat`) nên phải cache `mssv -> mapId`. Renderer không được server lưu, phải tự lưu ảnh và gắn lại khi `onEnable`.
- `requests` chỉ yêu cầu `urllib3>=1.21.1`, nhưng `response.raw.read1()` chỉ có từ urllib3 2.0: đã pin `urllib3>=2.0` trong requirements và thêm nhánh dự phòng dùng `raw.read()`.
- `MiniMessage.escapeTags()` chỉ escape TÊN THẺ, **không** escape dấu `\`. Vì vậy ghép chuỗi kiểu
  `deserialize("<white>" + escapeTags(text) + "</white>")` sẽ vỡ khi `text` kết thúc bằng số lẻ dấu `\`: dấu đó
  escape luôn thẻ đóng của mình. Với văn bản không tin cậy, hãy dựng thẳng `Component.text(...)` (hoặc dùng
  `serialize(Component.text(...))` như `BoardHandler.literal()`), đừng cho nó đi qua bộ phân tích markup.
- Đếm độ dài chuỗi tiếng Việt phải làm SAU khi chuẩn hóa NFC: bộ gõ "Unicode tổ hợp" gửi dạng NFD, mỗi chữ có
  dấu chiếm 2–3 char (nở ~1,23 lần) nên cùng một câu lúc qua lúc bị từ chối. `Character.isWhitespace` cũng
  không coi NBSP (U+00A0) là khoảng trắng, còn `str.split()` của Python thì có.
- `request_options={"timeout": ...}` của google-generativeai **không** phải trần thời gian của lời gọi: nó là hạn
  của từng lần thử, còn `retry` mặc định (deadline 600 giây cho lỗi 503) bọc ở ngoài, và `TimeToDeadlineTimeout`
  còn đặt lại hạn khi thời gian còn lại < 1 giây nên vòng lặp không tự thoát. Muốn tôn trọng deadline thì phải
  truyền `retry` của riêng mình với `timeout` bằng thời gian còn lại.
- API key Gemini sai trả về **400 INVALID_ARGUMENT** kèm `API_KEY_INVALID`, không phải 401/403 — bắt
  `PermissionDenied`/`Unauthenticated` thôi là không đủ.
- Logging: `log.warning("%.200r", payload)` vẫn dựng `repr` của TOÀN BỘ payload rồi mới cắt (40 MB → tốn 42 MB bộ nhớ tạm). Phải cắt trước khi truyền: `%r` với `payload[:200]`.
- `Base64.getMimeDecoder()` bỏ qua ký tự lạ thay vì ném lỗi: luôn kiểm tra ĐỘ DÀI sau khi giải mã (16.384 byte), đừng tin vào việc "không ném exception là dữ liệu đúng".
- Lấy bảng màu bản đồ bằng cách chạy `MapPalette.getColor()` trong một harness nhỏ, đừng chép từ trí nhớ: bảng có đúng 248 chỉ số (62 màu × 4 độ sáng), chỉ số 0–3 trong suốt.
- MiniMessage parse đệ quy: vài nghìn thẻ lồng nhau gây `StackOverflowError`. Đây là `Error`, không phải `Exception`: nếu thoát khỏi `messageArrived()` thì Paho ngắt kết nối, với bản tin retained sẽ lặp vô hạn. Giới hạn độ dài markup thô trước khi parse; `TopicRouter` bắt thêm `StackOverflowError`.
- Request/reply: lưu reqId **trước** khi publish; dùng `ConcurrentHashMap.remove()` làm điểm quyết định duy nhất giữa phản hồi và timeout.
- `requests` với `timeout=(connect, read)`: `read` là thời gian chờ **mỗi lần đọc**, không phải tổng; muốn giới hạn tổng phải tự kiểm tra hạn.
- Git Bash `kill $!` không dừng được `python.exe` native trên Windows: dùng PowerShell `Start-Process -PassThru` + `Stop-Process`.
- Local server là Paper **26.1.2** (Java 26). Server thầy đang chạy Paper **26.3** (kiểm tra 03/12/2026; địa chỉ ghi trong `deploy/servers.local.md`, không đưa lên GitHub). Plugin build với API 1.21.1, đã chạy thử trên Paper 1.21.1 và 26.1.2, chưa thử trên 26.3.
- Bảo mật: `server.properties` đang bật RCON (`enable-rcon=true`); mật khẩu RCON chỉ lưu trên máy, file này không đưa lên GitHub (repo chỉ có `server.properties.example` đã tắt RCON). Tuyệt đối không mở port 25575 ra Internet.
- Mật khẩu MQTT production **chỉ** nằm trong `paper-server/plugins/VirtualCampus_DungLM/config.yml` trên máy chạy server (đã .gitignore). `config.yml` trong mã nguồn và file jar để trống `password` nên repo GitHub công khai không lộ mật khẩu; đổi mật khẩu thì sửa trực tiếp file đó rồi restart server.
- Đổi `name:` trong plugin.yml cũng đổi theo: thư mục dữ liệu (`plugins/<name>/`) và **namespace của PDC** (`NamespacedKey(plugin, ...)` dùng tên plugin viết thường). Vì vậy sau khi đổi tên, lựa chọn `/hustnews` của người chơi, trạng thái bảng tin và cache bản đồ cũ coi như bắt đầu lại từ đầu.
- Mosquitto trên server thật: tắt `allow_anonymous`, dùng `password_file` và ACL, chỉ mở 1883 cho IP của worker. ACL cần cho plugin quyền **ghi** `minecraft/hust/v1/course/req` và **đọc** `minecraft/hust/v1/course/res/#`; worker ngược lại.

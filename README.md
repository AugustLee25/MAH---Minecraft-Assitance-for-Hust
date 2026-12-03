<p align="center">
  <img src="docs/images/banner.png" alt="MAH – Virtual Campus HUST: cổng Parabol trong world của đồ án, vẽ lại từ dữ liệu region" width="100%">
</p>

<h1 align="center">MAH – Minecraft Assistance for HUST</h1>

<p align="center">
  <b>Virtual Campus</b>: đưa dữ liệu thật của Đại học Bách khoa Hà Nội vào thế giới Minecraft<br>
  bằng kiến trúc microservice qua giao thức MQTT
</p>

<p align="center">
  <img alt="Minecraft 26.1.2" src="https://img.shields.io/badge/Minecraft-26.1.2-62B47A">
  <img alt="Paper 26.1.2" src="https://img.shields.io/badge/Paper-26.1.2-2B5797">
  <img alt="Java 21+" src="https://img.shields.io/badge/Java-21%2B-ED8B00">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB">
  <img alt="MQTT 3.1.1" src="https://img.shields.io/badge/MQTT-3.1.1%20QoS%201-660066">
  <img alt="Google Gemini" src="https://img.shields.io/badge/AI-Google%20Gemini-8E75B2">
</p>

**Đồ án tốt nghiệp:** *Nghiên cứu và xây dựng hệ thống tự động hóa phân phối dữ liệu đa phương tiện trong môi trường thực tế ảo (Virtual Campus)*

**Sinh viên:** Lê Minh Dũng (IT-E6, Đại học Bách khoa Hà Nội) · **Giảng viên hướng dẫn:** ThS. Nguyễn Đức Tiến

Dự án biến một server Minecraft thành **"bản sao số" (Digital Twin) của Bách khoa**. Trong world có cổng Parabol dựng bằng block. Người chơi đứng trong world sẽ thấy tin tức mới nhất của trường hiện lên bảng tin 3D, nhận thông báo khẩn ngay trong khung chat, tra cứu học phần, nhận bản đồ in ảnh sinh viên được vinh danh, và hỏi trợ lý ảo dùng Google Gemini. Toàn bộ dữ liệu được các **worker Python** thu thập rồi gửi qua **broker MQTT** tới **plugin Java** chạy trên server Paper.

> [!TIP]
> **Chỉ muốn xem thế giới?** Cài **Minecraft Java Edition 26.1.2** rồi làm theo [mục 6.3](#63-cách-a--xem-world-bằng-chế-độ-chơi-đơn), mất khoảng 2 phút.
> Mở world bằng phiên bản khác, hoặc tạo world mới rồi chép đè một phần file, sẽ ra **địa hình bình thường** thay vì flat (xem [mục 10](#10-xử-lý-sự-cố)).

---

## Mục lục

1. [Giới thiệu](#1-giới-thiệu)
2. [Trải nghiệm trong game](#2-trải-nghiệm-trong-game)
3. [Kiến trúc hệ thống](#3-kiến-trúc-hệ-thống)
4. [Cấu trúc mã nguồn](#4-cấu-trúc-mã-nguồn)
5. [Điểm nhấn kỹ thuật](#5-điểm-nhấn-kỹ-thuật)
6. [Cài đặt và chạy](#6-cài-đặt-và-chạy)
7. [Hướng dẫn sử dụng trong game](#7-hướng-dẫn-sử-dụng-trong-game)
8. [Kiểm thử](#8-kiểm-thử)
9. [Bảo mật](#9-bảo-mật)
10. [Xử lý sự cố](#10-xử-lý-sự-cố)
11. [Lộ trình phát triển](#11-lộ-trình-phát-triển)
12. [Lịch sử phát triển](#12-lịch-sử-phát-triển)
13. [Tác giả, lời cảm ơn và nguồn dữ liệu](#13-tác-giả-lời-cảm-ơn-và-nguồn-dữ-liệu)

---

## 1. Giới thiệu

### 1.1. Bài toán

Thông tin của trường (tin tức, học phần, gương sinh viên tiêu biểu…) nằm rải rác trên nhiều website và API. Đồ án đặt câu hỏi: làm sao để **tự động** đưa các dữ liệu đó vào một không gian ảo, nơi sinh viên có thể "đi dạo" trong khuôn viên trường và nhận thông tin ngay tại chỗ, mà không phải sửa server game mỗi khi có thêm nguồn dữ liệu mới?

Lời giải của đồ án gồm ba ý:

- **Tách nguồn dữ liệu khỏi game.** Mỗi nguồn dữ liệu có một worker Python riêng. Worker lo cào web, gọi API, xử lý ảnh, gọi AI. Plugin trong game chỉ biết nhận và hiển thị.
- **Dùng MQTT làm "trục xương sống".** Worker và plugin không gọi trực tiếp nhau. Chúng chỉ publish/subscribe theo topic `minecraft/hust/v1/...`. Muốn thêm nguồn dữ liệu, chỉ cần thêm một worker và một handler.
- **"1 bộ điều hướng – nhiều handler".** Trong plugin, `TopicRouter` so khớp topic (hỗ trợ wildcard `+`/`#`) rồi giao cho đúng `MqttHandler`. Mỗi tính năng là một handler độc lập.

### 1.2. Tầm nhìn tổng thể và hiện trạng

Hệ thống được thiết kế cho bốn nhóm API. Đồ án hiện đã hoàn thành nhóm **Dữ liệu** và phần đầu của nhóm **AI**:

| Nhóm API | Nội dung | Trạng thái |
|---|---|---|
| **Dữ liệu** | Tin tức HUST (tin nóng + bảng tin 3D), tra cứu học phần, Con đường danh dự | ✅ Đã chạy |
| **AI** | Trợ lý ảo Google Gemini trả lời câu hỏi của sinh viên (`/hoidap`) | ✅ Đã chạy (NPC + RAG: dự kiến) |
| **IoT & Nhúng** | Cảm biến môi trường SOICT, định vị người dùng, điều khiển thiết bị thật qua Serial | 📝 Dự kiến |
| **Multimedia** | Đưa video livestream HLS (`.m3u8`) vào game | 📝 Dự kiến |

### 1.3. Repo này gồm những gì

Đây là **bản chính đang chạy** của đồ án, đủ để xem world, chạy server và chạy lại toàn bộ hệ thống:

- `paper-server/`: server PaperMC 26.1.2 dựng sẵn, kèm **world flat** của đồ án (lưu ngày 23/09/2026);
- `mqtt-plugin/`: mã nguồn plugin Java `VirtualCampus_DungLM`;
- `python-worker/`: bốn worker Python và các script kiểm thử;
- `docs/images/`: hình minh họa cho README này;
- `PROJECT_STATE.md`: nhật ký kỹ thuật chi tiết (schema, quyết định thiết kế, kết quả kiểm thử).

---

## 2. Trải nghiệm trong game

### 2.1. Thế giới Virtual Campus

World là một **thế giới phẳng (flat)**: 1 lớp bedrock, 2 lớp đất, 1 lớp cỏ, mặt cỏ ở **y = -61**. Điểm nhấn là **cổng Parabol**, biểu tượng của Bách khoa, dựng lại bằng gần 10.000 khối tuyết. Vòm cổng cao 46 block, hai cánh tường kéo dài thành khuôn viên hình chữ U. Bảng tin 3D và các khung ảnh vinh danh nằm trong khuôn viên này.

![Bản đồ world nhìn từ trên xuống, có đánh dấu spawn, làng, bảng tin, cổng Parabol và màn hình](docs/images/world-map.png)

![Cổng Parabol nhìn từ phía Nam, dựng lại từ dữ liệu block của world](docs/images/cong-parabol.png)

Hai hình trên được vẽ bằng code, đọc trực tiếp từ các file region của world (không phải ảnh chụp màn hình). Ảnh chụp trong game:

![Toàn cảnh cổng Parabol trong game](docs/images/game-cong-parabol.png)

**Những chỗ nên ghé** (cần quyền OP hoặc bật *Allow Commands* để dùng `/tp`; nhấn **F3** để xem tọa độ):

| Địa điểm | Tọa độ (x, y, z) | Lệnh dịch chuyển |
|---|---|---|
| Điểm xuất hiện (spawn) | 0, -61, 0 | `/tp @s 0 -60 0` |
| Cổng Parabol, nhìn từ phía Nam | cụm cổng: x 178 → 327, z 190 → 273; đỉnh vòm ở x ≈ 252, y = -15 | `/tp @s 252 -50 335 180 -12` |
| Bảng tin 3D (thực thể `TextDisplay`, luôn quay về phía người xem) | 178, -56, 227 | `/tp @s 184 -57 227 90 0` |
| Hai khung treo bản đồ vinh danh (thử nghiệm ngày 23/09) | 179, -51, 227 và 180, -52, 240 | như trên |
| Màn hình kính đen, dòng chữ "ĐANG KHỞI TẠO HỆ THỐNG..." | 294, -59, 281 | `/tp @s 294 -59 292 180 0` |
| Bảng tin cũ từ giai đoạn 1 (RCON) | quanh -20, -58, 15 | `/tp @s -12 -60 25` |
| Hai làng có sẵn của world flat | quanh 30, -61, 40 và -240, -61, 110 | `/tp @s 30 -60 40` |

### 2.2. Bảng tin 3D

![Bảng tin 3D trong khuôn viên cổng Parabol](docs/images/game-bang-tin.png)

Bảng tin là một thực thể `TextDisplay` lơ lửng, luôn xoay về phía người nhìn (`Billboard.CENTER`). Bảng có nền kính mờ đen, chữ đổ bóng, rộng 250 px. Nội dung đến từ topic **retained** `minecraft/hust/v1/news/board`. Hiện bảng được cập nhật bằng script `python-worker/tests/test_board.py`; nguồn nào publish đúng schema lên topic này cũng cập nhật được bảng.

Cách plugin xử lý bảng tin:

- Broker giữ lại bản tin cuối cùng. Server khởi động lại hay vừa kết nối lại, plugin vẫn nhận ngay nội dung mới nhất.
- Bản tin mới nhất quyết định **nội dung và vị trí** bảng. Đổi tọa độ thì bảng cũ tự được gỡ, nên luôn chỉ có **một** bảng.
- Gửi payload rỗng (retained) lên topic là **xóa bảng**.
- Plugin lưu vị trí và UUID của bảng trong dữ liệu của world (PDC). Nhờ đó, sau khi khởi động lại, plugin vẫn dọn được bảng thừa.
- Nội dung chỉ được dùng thẻ MiniMessage an toàn (màu, đậm, nghiêng, `gradient`, `rainbow`). Thẻ `click`, `hover`, `font`… chỉ hiện ra như chữ thường. Bảng tối đa 20 dòng, mỗi dòng tối đa 200 ký tự.

### 2.3. Tin nóng (Breaking News)

<table>
  <tr>
    <td width="50%"><img src="docs/images/game-breaking-news.png" alt="Tin nóng hiện trong chat và giữa màn hình"></td>
    <td width="50%"><img src="docs/images/game-hustnews.png" alt="Bảng chọn chuyên mục /hustnews"></td>
  </tr>
  <tr>
    <td align="center"><sub>Tin nóng hiện trong chat và giữa màn hình</sub></td>
    <td align="center"><sub>Chọn chuyên mục bằng <code>/hustnews</code></sub></td>
  </tr>
</table>

`rss_worker.py` đọc RSS của hust.edu.vn mỗi 60 giây. Mỗi tin mới được phân loại **mức ưu tiên** và **chuyên mục**, rồi gửi tới mọi người chơi phù hợp:

| Mức ưu tiên | Khi nào | Cách hiển thị |
|---|---|---|
| `HIGH` (TIN KHẨN) | Tiêu đề có "khẩn", "nghỉ học" hoặc "bão" | Chat + **title giữa màn hình** + tiếng chuông; gửi cho mọi người, bỏ qua lựa chọn cá nhân |
| `NORMAL` (TIN MỚI) | Còn lại | Chat + action bar + tiếng "pling" |
| `LOW` | Do nguồn tin tự đặt | Chỉ chat |

Mỗi tin trong chat có nút **[Đọc chi tiết ➜]** để mở bài viết trên trình duyệt và nút **[Tắt mục …]** để ngừng nhận chuyên mục đó. Rê chuột vào tin sẽ thấy chuyên mục và mã tin.

Có 6 chuyên mục: `thongbao` (Thông báo chung), `daotao` (Đào tạo), `hocbong` (Học bổng), `tuyensinh` (Tuyển sinh), `sukien` (Sự kiện), `nghiencuu` (Nghiên cứu). Người chơi tự chọn bằng `/hustnews`, lựa chọn được lưu theo từng người.

### 2.4. Tra cứu học phần `/hocphan`

![Thẻ tra cứu học phần IT3100 trong khung chat](docs/images/game-hocphan.png)

Gõ `/hocphan IT3100` (hoặc một từ khóa như `/hocphan lập trình`) để nhận một **thẻ học phần** ngay trong chat:

- tiêu đề **✦ HỌC PHẦN IT3100** và tên học phần (tiếng Việt, tiếng Anh);
- số tín chỉ, tín chỉ học phí, thời lượng (rê chuột để xem giải thích *lý thuyết – bài tập – thí nghiệm – tự học*), viện quản lý;
- **học phần điều kiện**: mỗi mã là một link, bấm vào là tra tiếp học phần đó;
- các nút **[Mục tiêu]**, **[Nội dung]** (rê chuột để đọc), **[Cây học phần ➜]** (mở sơ đồ học phần điều kiện trên trình duyệt), **[Chép mã]**;
- cảnh báo ⚠ khi không có mã khớp chính xác, hoặc khi có nhiều học phần trùng tên (ví dụ "Giải tích I" có 12 học phần).

Dữ liệu lấy từ API học phần `api.toolhub.app`. Worker ưu tiên mã khớp chính xác: API trả `BIT3100` lên đầu nhưng worker vẫn chọn đúng `IT3100`. Kết quả được cache 10 phút.

### 2.5. Con đường danh dự `/vinhdanh`

![Bản đồ in ảnh sinh viên được vinh danh trên tay người chơi](docs/images/game-vinhdanh.png)

Gõ `/vinhdanh 20235686` để nhận một **bản đồ (filled map) in ảnh chân dung** của sinh viên. Vật phẩm mang tên sinh viên, phần mô tả ghi MSSV và thành tích. Bản đồ có thể treo lên khung để làm "con đường danh dự" trong khuôn viên.

Một bản đồ Minecraft chỉ có **128×128 điểm ảnh** và bảng màu cố định, nên worker phải xử lý ảnh trước khi gửi:

![Quy trình xử lý ảnh: ảnh gốc, cắt vuông, thu nhỏ 128×128, lượng tử hóa về bảng màu bản đồ có và không dither](docs/images/vinhdanh-xu-ly-anh.png)

1. Tải ảnh thẻ sinh viên (JPEG 399×599) từ `api.toolhub.app/hust/anhdaidien`.
2. Cắt phần vuông lớn nhất, lệch lên trên 10% để giữ trọn khuôn mặt.
3. Thu nhỏ về 128×128 (LANCZOS).
4. Lượng tử hóa về **244 màu** của bản đồ Minecraft bằng thuật toán **Floyd–Steinberg dithering**. Bảng màu được trích từ `MapPalette` của Paper API và đối chiếu khớp 244/244 chỉ số.
5. Đóng gói **16.384 byte** chỉ số màu thành Base64 (21.848 ký tự) rồi gửi qua MQTT. Plugin giải mã, kiểm tra đúng kích thước, vẽ lên `MapView` bằng một `MapRenderer` riêng rồi khóa bản đồ lại.

Plugin nhớ mã bản đồ của từng MSSV (tối đa 200 mục) và lưu ảnh ra file. Nhờ đó bản đồ đã phát vẫn hiện ảnh sau khi server khởi động lại, và gõ lại lệnh cho cùng MSSV sẽ dùng lại đúng bản đồ cũ.

### 2.6. Trợ lý ảo `/hoidap`

![Trợ lý ảo trả lời câu hỏi trong khung chat](docs/images/game-hoidap.png)

Gõ `/hoidap Học phần IT3100 học những gì?` để hỏi trợ lý ảo của trường. `ai_worker.py` gọi **Google Gemini** với system prompt bắt mô hình:

- đóng vai trợ lý ĐHBK Hà Nội, trả lời bằng tiếng Việt;
- trả lời **tối đa khoảng 150 ký tự**, viết thành **một dòng**, không markdown, không viết nháp (khung chat Minecraft rất hẹp).

Worker dùng chiến lược **"thác nước" (waterfall fallback)**: thử model mặc định `gemini-3.1-flash-lite` (hoặc model chỉ định bằng `--model`) trước, gặp lỗi hạn mức hay model không hỗ trợ thì tự hạ xuống model kế tiếp trong danh sách dự phòng. Câu trả lời của AI được coi là **dữ liệu không tin cậy**: plugin bỏ ký tự điều khiển và mã màu `§`, cắt còn 600 ký tự và hiển thị dưới dạng chữ thuần, nên AI không thể chèn nút bấm hay lệnh vào chat.

### 2.7. Bảng lệnh và quyền

| Lệnh | Bí danh | Chức năng | Quyền (mặc định) |
|---|---|---|---|
| `/hustnews [status\|all\|off\|only\|add\|remove] [chuyên mục…]` | `/news`, `/tintuc` | Xem và chọn chuyên mục tin muốn nhận; OP thấy thêm trạng thái MQTT | `hust.news.subscribe` (mọi người) |
| `/hocphan <mã học phần \| từ khóa>` | `/tracuuhp` | Tra cứu học phần (từ khóa 2–40 ký tự) | `hust.course.lookup` (mọi người) |
| `/vinhdanh <mã số sinh viên>` | `/halloffame` | Nhận bản đồ in ảnh sinh viên | `hust.halloffame.use` (mọi người) |
| `/hoidap <câu hỏi>` | `/hoi`, `/ai` | Hỏi trợ lý ảo (câu hỏi 3–200 ký tự) | `hust.ai.use` (mọi người) |

Quyền khác: `hust.news.receive` (nhận tin nóng, mọi người), `hust.news.admin` (xem trạng thái MQTT, chỉ OP). Ba vai trò `hust.role.sinhvien`, `hust.role.giangvien`, `hust.role.khach` mặc định **tắt** (kể cả với OP) và được gán bằng plugin phân quyền như LuckPerms. Tin có trường `audience.roles` chỉ đến người có vai trò tương ứng.

Mỗi người chơi chỉ có **một** yêu cầu đang chờ cho mỗi loại lệnh, nên không thể spam broker.

---

## 3. Kiến trúc hệ thống

### 3.1. Sơ đồ tổng thể

```mermaid
flowchart LR
    subgraph SRC["Nguồn dữ liệu"]
        RSS["hust.edu.vn<br/>RSS tin tức"]
        API["api.toolhub.app<br/>học phần, ảnh sinh viên"]
        GEM["Google Gemini API"]
    end
    subgraph WK["Worker Python"]
        W1["rss_worker.py"]
        W2["course_worker.py"]
        W3["halloffame_worker.py"]
        W4["ai_worker.py"]
    end
    BR{{"Broker MQTT<br/>mqtt.toolhub.app:1883<br/>minecraft/hust/v1/#"}}
    subgraph PG["Plugin VirtualCampus_DungLM trên Paper"]
        MS["MqttService<br/>kết nối, subscribe, publish"]
        TR["TopicRouter<br/>so khớp + và #"]
        HB["BreakingNewsHandler"]
        HD["BoardHandler"]
        HC["CourseLookupHandler"]
        HH["HallOfFameHandler"]
        HA["AiHandler"]
        CM["Lệnh /hocphan, /vinhdanh, /hoidap"]
    end
    subgraph GM["Trong game"]
        PLY["Người chơi<br/>chat, title, âm thanh"]
        TD["TextDisplay<br/>bảng tin 3D"]
        MP["Bản đồ 128×128<br/>Con đường danh dự"]
    end
    RSS --> W1
    API --> W2
    API --> W3
    GEM --> W4
    W1 -->|"news/breaking"| BR
    TB["tests/test_board.py<br/>hoặc nguồn khác"] -->|"news/board (retained)"| BR
    W2 <-->|"course/req, course/res"| BR
    W3 <-->|"halloffame/req, halloffame/res"| BR
    W4 <-->|"ai/req, ai/res"| BR
    BR <--> MS
    CM -->|"publish .../req"| MS
    MS --> TR
    TR --> HB
    TR --> HD
    TR --> HC
    TR --> HH
    TR --> HA
    HB --> PLY
    HC --> PLY
    HA --> PLY
    HD --> TD
    HH --> MP
```

### 3.2. Nguyên tắc thiết kế

- **Worker lo mọi I/O bên ngoài** (cào web, gọi API, xử lý ảnh, gọi AI) và làm sạch dữ liệu. Plugin chỉ biết MQTT và Paper API, nên server game không bao giờ bị treo vì một website chậm.
- **Thread MQTT không đụng vào thế giới game.** Callback của Paho chạy ngoài main thread, nên chỉ được parse JSON, kiểm tra dữ liệu và dựng giao diện. Mọi thao tác với người chơi, entity, bản đồ đều chuyển về main thread bằng `Bukkit.getScheduler().runTask()`.
- **Router không bao giờ ném exception ra ngoài.** Exception thoát khỏi `messageArrived()` sẽ làm Paho tự ngắt kết nối, nên mọi lỗi đều được bắt và ghi log.
- **Tự kết nối lại.** `MqttService` tự thử lại với độ trễ tăng dần 2 → 4 → 8 … tối đa 60 giây, áp dụng cả cho lần kết nối đầu (không dùng `automaticReconnect` của Paho). Khi kết nối lại, plugin subscribe lại toàn bộ topic.
- **Mỗi server một danh tính.** Phản hồi được gửi về `…/res/{serverId}` (`server-paper-1`). Plugin chỉ xử lý `reqId` mà chính nó đang chờ, nên nhiều server có thể dùng chung một broker.
- **Topic có phiên bản.** Mọi topic theo dạng `minecraft/hust/v1/<nhóm>/<tính năng>`. Khi đổi schema không tương thích thì tăng lên `v2`. Tiền tố `minecraft/` là yêu cầu ACL của broker.

### 3.3. Luồng publish/subscribe: tin nóng

```mermaid
sequenceDiagram
    participant W as rss_worker.py
    participant B as Broker MQTT
    participant H as BreakingNewsHandler
    participant P as Người chơi online
    loop Mỗi 60 giây
        W->>W: Tải RSS (GET có điều kiện), phân loại, bỏ tin cũ hơn 24 giờ và tin đã gửi
        W->>B: publish news/breaking (QoS 1, tối đa 5 tin mỗi chu kỳ)
        B-->>W: PUBACK, lúc này tin mới được ghi vào sent_news.json
    end
    B->>H: news/breaking
    H->>H: Parse JSON, chống trùng (500 id gần nhất), bỏ tin retained
    H->>P: runTask: lọc theo quyền, world, vai trò, chuyên mục rồi hiển thị
```

### 3.4. Luồng request/reply: `/hocphan`, `/vinhdanh`, `/hoidap`

Ba lệnh dùng chung một cơ chế "hỏi – đáp" trên nền MQTT, minh họa với `/hocphan`:

```mermaid
sequenceDiagram
    autonumber
    actor P as Người chơi
    participant C as CourseCommand
    participant R as PendingRequests
    participant M as MqttService
    participant W as course_worker.py
    participant A as api.toolhub.app
    P->>C: /hocphan IT3100
    C->>R: track(reqId), hẹn giờ 10 giây
    C->>M: publish course/req {reqId, playerUuid, query, serverId}
    M->>W: qua broker (QoS 1)
    W->>A: GET /hust/HocPhan?search=IT3100 (cache 10 phút)
    A-->>W: danh sách học phần khớp
    W->>M: publish course/res/server-paper-1 {reqId, success, data}
    M->>R: claim(reqId)
    alt Phản hồi đến trước
        R-->>P: Thẻ học phần (runTask, main thread)
    else Hết 10 giây trước
        R-->>P: Báo hết hạn chờ, phản hồi đến muộn bị bỏ qua
    end
```

Điểm mấu chốt: phản hồi (thread MQTT) và hẹn giờ (main thread) **tranh nhau** gọi `claim(reqId)`, tức `ConcurrentHashMap.remove()`. Bên nào lấy được trước thì báo cho người chơi, nên người chơi luôn nhận **đúng một** thông báo, kể cả khi phản hồi trùng lặp do QoS 1. Worker có "ngân sách" thời gian ngắn hơn plugin, để luôn kịp trả lỗi rõ ràng trước khi plugin hết hạn chờ:

| Lệnh | Plugin chờ tối đa | Ngân sách của worker |
|---|---|---|
| `/hocphan` | 10 giây | 8 giây |
| `/vinhdanh` | 15 giây | 12 giây |
| `/hoidap` | 15 giây | 12 giây |

### 3.5. Danh sách topic MQTT

| Topic | Chiều | QoS | Retain | Nội dung |
|---|---|---|---|---|
| `minecraft/hust/v1/news/breaking` | worker → plugin | 1 | không | Tin nóng (`BreakingNews`) |
| `minecraft/hust/v1/news/board` | worker → plugin | 1 | **có** | Bảng tin 3D (`BoardMessage`); payload rỗng = xóa bảng |
| `minecraft/hust/v1/course/req` | plugin → worker | 1 | không | Yêu cầu tra cứu học phần |
| `minecraft/hust/v1/course/res/{serverId}` | worker → plugin | 1 | không | Kết quả học phần |
| `minecraft/hust/v1/halloffame/req` | plugin → worker | 1 | không | Yêu cầu ảnh vinh danh |
| `minecraft/hust/v1/halloffame/res/{serverId}` | worker → plugin | 1 | không | Ảnh 16.384 byte (Base64) + tên, thành tích |
| `minecraft/hust/v1/ai/req` | plugin → worker | 1 | không | Câu hỏi cho trợ lý ảo |
| `minecraft/hust/v1/ai/res/{serverId}` | worker → plugin | 1 | không | Câu trả lời |

Plugin subscribe các topic phản hồi bằng wildcard `…/res/+`.

### 3.6. Schema dữ liệu (ví dụ thật)

<details>
<summary><b>BreakingNews</b>: <code>news/breaking</code> (tin thật lấy bằng <code>rss_worker.py --once --dry-run</code> ngày 03/12/2026)</summary>

```json
{
  "id": "rss-news_656131",
  "title": "Học bổng Chắp cánh Bách khoa – Để những ước mơ không dừng lại vì khó khăn",
  "summary": "Với nhiều sinh viên, hành trình đến giảng đường đại học không chỉ là câu chuyện của đam mê và khát vọng...",
  "url": "https://hust.edu.vn/vi/news/hoat-dong-chung/hoc-bong-chap-canh-bach-khoa-de-nhung-uoc-mo-khong-dung-lai-vi-kho-khan-656131.html",
  "category": "hocbong",
  "priority": "NORMAL",
  "audience": { "roles": [], "worlds": [] },
  "publishedAt": 1796294100
}
```

| Trường | Bắt buộc | Ghi chú |
|---|---|---|
| `id` | ✅ | Duy nhất; plugin nhớ 500 id gần nhất để chống hiển thị trùng |
| `title` | ✅ | Plugin bỏ ký tự điều khiển, `§` và cắt còn 120 ký tự |
| `summary`, `url` | | `url` chỉ mở được nếu là `http(s)://` |
| `category` | | Một trong 6 mã chuyên mục, mặc định `thongbao` |
| `priority` | | `LOW` \| `NORMAL` \| `HIGH`, mặc định `NORMAL` |
| `audience.roles`, `audience.worlds` | | Rỗng = mọi vai trò / mọi world |
| `publishedAt` | | Epoch giây; tin cũ hơn 1440 phút bị bỏ qua |

</details>

<details>
<summary><b>BoardMessage</b>: <code>news/board</code> (retained)</summary>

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
  "x": 178, "y": -56, "z": 227
}
```

`x`, `y`, `z` bắt buộc là số JSON và phải nằm trong vùng đã được tạo của world (plugin không tự sinh địa hình). Cần ít nhất tiêu đề hoặc một dòng không rỗng. Payload lớn hơn 64 KB bị bỏ qua.

</details>

<details>
<summary><b>CourseRequest / CourseResponse</b>: <code>course/req</code> và <code>course/res/{serverId}</code> (kết quả thật của <code>course_worker.py --lookup IT3100</code>)</summary>

```json
{
  "reqId": "7f0c2a64-3b1e-4c1a-9d5e-2f8b6a0e9c11",
  "playerUuid": "069a79f4-44e9-4726-a5be-fca90e38aaf5",
  "query": "IT3100",
  "serverId": "server-paper-1"
}
```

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
    "objectives": "Sinh viên có được các kiến thức cơ bản của lập trình lập trình hướng đối tượng, có khả năng phân tích, xây dựng chương trình, làm chủ các kỹ thuật...",
    "content": "Tổng quan về lập trình hướng đối tượng. Các kỹ thuật làm việc với hằng, biến, xây dựng và sử dụng hàm trong lập trình hướng đối tượng. Các kỹ...",
    "treeUrl": "https://api.toolhub.app/hust/hocphan/IT3100?type=svg",
    "exactMatch": true,
    "totalMatches": 16,
    "nameMatches": 0,
    "otherMatches": ["BIT3100", "IT3100E", "IT3100Q", "IT3120", "IT4082E", "IT4100", "IT4380", "IT4390", "IT4409", "IT4409E"],
    "query": "IT3100"
  },
  "errorMessage": ""
}
```

Khi thất bại: `"success": false`, `"data": null` và `errorMessage` là câu tiếng Việt hiển thị thẳng cho người chơi, ví dụ `Không tìm thấy học phần nào khớp với "ZZZ9999".`

</details>

<details>
<summary><b>HallOfFameRequest / HallOfFameResponse</b>: <code>halloffame/req</code> và <code>halloffame/res/{serverId}</code></summary>

```json
{ "reqId": "…", "playerUuid": "…", "mssv": "20235686", "serverId": "server-paper-1" }
```

```json
{
  "reqId": "…",
  "success": true,
  "data": {
    "studentId": "20235686",
    "name": "Lê Minh Dũng",
    "achievements": ["Sinh viên IT-E6, Đại học Bách khoa Hà Nội", "Đồ án: Virtual Campus - phân phối dữ liệu đa phương tiện"],
    "imageBase64": "<21.848 ký tự = 16.384 byte chỉ số màu bản đồ>"
  },
  "errorMessage": ""
}
```

MSSV phải khớp `^[A-Za-z0-9]{4,15}$` ở cả hai phía. Tên tối đa 64 ký tự, thành tích tối đa 6 dòng × 128 ký tự, vì các chuỗi này đi thẳng vào NBT của vật phẩm. Tên và thành tích lấy từ `python-worker/halloffame_students.json`, vì API chỉ có ảnh.

</details>

<details>
<summary><b>AiRequest / AiResponse</b>: <code>ai/req</code> và <code>ai/res/{serverId}</code></summary>

```json
{ "reqId": "…", "playerUuid": "…", "query": "Học phần IT3100 học những gì?", "serverId": "server-paper-1" }
```

```json
{
  "reqId": "…",
  "success": true,
  "data": { "answer": "IT3100 là học phần Lập trình hướng đối tượng, ..." },
  "errorMessage": ""
}
```

Câu trả lời ở đây chỉ là ví dụ minh họa. Khi lỗi (hết hạn mức, API key sai, mô hình từ chối trả lời…), `errorMessage` là câu tiếng Việt giải thích nguyên nhân.

</details>

---

## 4. Cấu trúc mã nguồn

### 4.1. Cây thư mục

```text
MAH---Minecraft-Assitance-for-Hust/
├── README.md                         ← tài liệu này
├── PROJECT_STATE.md                  ← nhật ký kỹ thuật: schema, quyết định thiết kế, kết quả kiểm thử
├── docs/images/                      ← hình minh họa của README (+ danh sách ảnh cần chụp)
├── mqtt-plugin/                      ← plugin Java (Maven, package vn.hust.plugin)
│   ├── pom.xml, mvnw, mvnw.cmd
│   └── src/main/
│       ├── java/vn/hust/plugin/      ← 20 lớp Java (xem bảng 4.2)
│       └── resources/
│           ├── plugin.yml            ← khai báo lệnh, bí danh, quyền
│           └── config.yml            ← broker, chuyên mục tin (mật khẩu để trống)
├── python-worker/
│   ├── rss_worker.py                 ← tin nóng từ RSS hust.edu.vn
│   ├── course_worker.py              ← tra cứu học phần (API Toolhub)
│   ├── halloffame_worker.py          ← ảnh vinh danh 128×128, dither Floyd–Steinberg
│   ├── ai_worker.py                  ← trợ lý ảo Google Gemini
│   ├── halloffame_students.json      ← tên và thành tích của sinh viên được vinh danh
│   ├── requirements.txt
│   └── tests/                        ← script kiểm thử, plugin/worker mô phỏng (xem mục 8)
├── tools/                            ← script sinh báo cáo Word và hình cho báo cáo
│                                       (cần các file báo cáo .md, không có trong repo)
└── paper-server/                     ← server Paper dựng sẵn
    ├── start.bat                     ← chạy server trên Windows (kiểm tra Java, hỏi EULA)
    ├── paper-26.1.2-64.jar           ← Paper 26.1.2, build 64
    ├── server.properties.example     ← cấu hình mẫu, RCON tắt
    ├── plugins/
    │   ├── VirtualCampus_DungLM.jar  ← plugin của đồ án
    │   └── worldedit-bukkit-7.4.3.jar← WorldEdit, công cụ xây dựng
    └── world/                        ← world flat, định dạng 26.1.2
```

Các thư mục `cache/`, `libraries/`, `versions/`, `logs/` của Paper không có trong repo. Paper tự tải và tạo lại chúng ở lần chạy đầu.

### 4.2. Plugin Java

```mermaid
classDiagram
    direction LR
    class MyMqttPlugin {
        +String SERVER_ID
        +onEnable()
        +onDisable()
    }
    class MqttService {
        +start()
        +stop()
        +isConnected() boolean
        +publish(topic, json, qos)
    }
    class TopicRouter {
        +register(MqttHandler)
        +dispatch(Message) int
    }
    class MqttHandler {
        <<interface>>
        +topicFilter() String
        +qos() int
        +handle(Message)
    }
    class PendingRequests {
        +track(reqId, player)
        +claim(reqId) UUID
        +cancel(reqId)
    }
    MyMqttPlugin --> MqttService
    MqttService --> TopicRouter
    TopicRouter --> MqttHandler
    MqttHandler <|.. BreakingNewsHandler
    MqttHandler <|.. BoardHandler
    MqttHandler <|.. CourseLookupHandler
    MqttHandler <|.. HallOfFameHandler
    MqttHandler <|.. AiHandler
    CourseLookupHandler --> PendingRequests
    HallOfFameHandler --> PendingRequests
    AiHandler --> PendingRequests
    BreakingNewsHandler --> SubscriptionService
    BreakingNewsHandler --> BreakingNewsRenderer
    CourseLookupHandler --> CourseRenderer
    HallOfFameHandler --> HallOfFameMaps
```

| Lớp | Vai trò |
|---|---|
| `MyMqttPlugin` | Lớp chính: đọc cấu hình, lắp ráp các thành phần, đăng ký lệnh; hằng `SERVER_ID = "server-paper-1"` |
| `MqttService` | Vòng đời kết nối Paho, subscribe, tự kết nối lại (2 → 60 giây), publish bất đồng bộ (`maxInflight = 1000`) |
| `TopicRouter` | So khớp topic với wildcard `+`/`#` rồi giao cho đúng handler; không bao giờ ném exception ra ngoài |
| `MqttHandler` | Interface của mọi handler: `topicFilter()`, `qos()`, `handle(Message)` |
| `PluginSettings` | Đọc và kiểm tra `config.yml` |
| `Models` | Các DTO (BreakingNews, BoardMessage, Course…, HallOfFame…, Ai…) và hàm dùng chung (`clean`, `shorten`, chuẩn hóa NFC) |
| `SubscriptionService` | Lưu lựa chọn chuyên mục của từng người chơi (PDC) |
| `BreakingNewsHandler`, `BreakingNewsRenderer` | Nhận, chống trùng, lọc người nhận và hiển thị tin nóng |
| `NewsCommand` | Lệnh `/hustnews` |
| `BoardHandler` | Tạo, cập nhật, dời, xóa bảng tin `TextDisplay` |
| `PendingRequests` | Sổ theo dõi request/reply và hẹn giờ, dùng chung cho 3 lệnh |
| `CourseCommand`, `CourseLookupHandler`, `CourseRenderer` | Lệnh `/hocphan` và thẻ học phần |
| `HallOfFameCommand`, `HallOfFameHandler`, `HallOfFameMaps` | Lệnh `/vinhdanh`, giải mã ảnh, quản lý `MapView` và cache mã bản đồ |
| `AiCommand`, `AiHandler` | Lệnh `/hoidap` và hiển thị câu trả lời an toàn |

Plugin build với **Paper API 1.21.1** (Java 21) và đóng gói kèm thư viện **Eclipse Paho MQTT v3** (đã đổi package bằng maven-shade). Plugin chạy được trên Paper 1.21.x và 26.x.

### 4.3. Worker Python

| Worker | Nguồn dữ liệu | Topic | Điểm chính |
|---|---|---|---|
| `rss_worker.py` | `https://hust.edu.vn/vi/news/rss/` | `news/breaking` | Quét 60 giây/lần, phân loại theo từ khóa, chống gửi lặp bằng `sent_news.json`, tối đa 5 tin mỗi chu kỳ |
| `course_worker.py` | `api.toolhub.app/hust/HocPhan` | `course/*` | Ưu tiên mã khớp chính xác, cache 10 phút (LRU 512 mục), ngân sách 8 giây |
| `halloffame_worker.py` | `api.toolhub.app/hust/anhdaidien` | `halloffame/*` | Cắt vuông, thu nhỏ, dither về 244 màu bản đồ, ngân sách 12 giây |
| `ai_worker.py` | Google Gemini | `ai/*` | Model dự phòng nhiều tầng, trả lời một dòng, ngân sách 12 giây |

Mọi worker dùng chung các tham số `--host`, `--port`, `--username`, `--password` (mặc định broker `127.0.0.1:1883`), bỏ qua bản tin retained và request quá lớn, và thoát gọn khi nhấn Ctrl+C.

### 4.4. Quy mô

| Thành phần | Số file | Số dòng |
|---|---|---|
| Plugin Java | 20 | khoảng 4.100 |
| Worker Python | 4 | khoảng 2.400 |
| Script kiểm thử | 5 file `.py` + 1 notebook | khoảng 680 |

---

## 5. Điểm nhấn kỹ thuật

**1. Request/reply trên nền publish/subscribe.** MQTT vốn chỉ có publish/subscribe. Đồ án tự xây cơ chế hỏi – đáp gồm: `reqId` để ghép cặp, `serverId` để trả lời đúng server, hẹn giờ phía plugin, ngân sách thời gian phía worker, và một điểm quyết định duy nhất (`ConcurrentHashMap.remove`). Nhờ vậy người chơi nhận đúng một thông báo, kể cả khi phản hồi đến sát giờ hoặc bị giao lặp do QoS 1. Harness kiểm thử đã cho phản hồi đến sát mốc timeout 40 lần liên tiếp: lần nào người chơi cũng nhận đúng 1 thông báo.

**2. Kết nối bền bỉ.** Plugin tự kết nối lại với độ trễ tăng dần. Khi thử tắt broker trong lúc server khởi động, plugin thử lại 2 → 4 → 8 → 16 → 32 → 60 giây rồi kết nối được. Gửi dồn 300 tin QoS 1 không mất tin nào.

**3. An toàn với dữ liệu không tin cậy.** Mọi chuỗi từ worker hay từ AI đều được làm sạch, giới hạn độ dài và kích thước payload. Bảng tin chỉ nhận một danh sách trắng các thẻ MiniMessage. Câu trả lời AI được hiển thị dưới dạng chữ thuần, không đi qua bộ phân tích markup. Đầu vào độc hại như chuỗi lồng 20.000 thẻ, ký tự `\` cuối dòng, `<click:run_command:/op me>` đều đã được kiểm thử và không gây lỗi hay rò rỉ.

**4. Xử lý ảnh cho bản đồ Minecraft.** Bảng 244 màu được trích từ `MapPalette` của Paper API và xác minh theo công thức `màu gốc × (180, 220, 255, 135) // 255`. Ảnh được dither Floyd–Steinberg để giữ chuyển sắc trên một bảng màu rất hạn chế. Phía Java vẽ lại 16.384 byte ra **đúng bức ảnh**, chứng tỏ hai phía thống nhất chỉ số màu.

**5. Worker RSS "biết điều".** Worker dùng:

- GET có điều kiện (`ETag`/`If-Modified-Since`);
- chuẩn hóa tiếng Việt (NFC, "khoá" = "khóa", "kì" = "kỳ") trước khi so từ khóa, so khớp nguyên từ nên "báo" không bị nhận nhầm là "bão";
- chống gửi lặp theo cả GUID lẫn URL, chỉ đánh dấu "đã gửi" khi broker xác nhận PUBACK;
- file khóa để không chạy trùng hai worker;
- đọc thêm trang bài viết để lấy tóm tắt và **giờ đăng chính xác**, vì RSS của NukeViet sai phút.

Quy trình mỗi chu kỳ:

```mermaid
flowchart LR
    A["GET RSS<br/>ETag, If-Modified-Since"] --> B["feedparser<br/>bóc HTML, sửa ký tự lỗi"]
    B --> C["Phân loại<br/>priority, category"]
    C --> D{"Mới, chưa gửi<br/>và dưới 24 giờ?"}
    D -- "không" --> X["Bỏ qua, ghi nhận"]
    D -- "có" --> E["Đọc trang bài viết<br/>tóm tắt, giờ đăng chính xác"]
    E --> F["Publish QoS 1<br/>tối đa 5 tin mỗi chu kỳ"]
    F --> G["Nhận PUBACK<br/>ghi sent_news.json"]
```

**6. Trợ lý AI chịu lỗi tốt.** Worker có chuỗi model dự phòng, giới hạn thời gian cả vòng retry của thư viện (mặc định thư viện có thể treo tới 600 giây khi Gemini quá tải), nhận diện đúng lỗi API key sai, và ép câu trả lời về một dòng.

**7. Bảng tin bền vững.** Bảng tin dùng bản tin retained, idempotent khi broker gửi lại. Trạng thái bảng được lưu trong dữ liệu của world, nên bảng ở vùng chưa nạp được dọn khi vùng đó nạp lên. Plugin không bao giờ tự sinh chunk mới.

**8. Repo công khai, không lộ bí mật.** Mật khẩu broker, mật khẩu RCON và API key chỉ nằm trên máy chạy (xem [mục 9](#9-bảo-mật)). Cấu hình mẫu tắt RCON sẵn.

**9. Review đối kháng.** Mỗi luồng đều qua nhiều vòng review đối kháng và harness kiểm thử, kể cả đọc bytecode của Paper 26.1.2. Kết quả và các lỗi đã sửa được ghi trong [`PROJECT_STATE.md`](PROJECT_STATE.md).

---

## 6. Cài đặt và chạy

### 6.1. Yêu cầu

| Thành phần | Phiên bản | Dùng khi |
|---|---|---|
| Minecraft Java Edition | **26.1.2** | Xem world hoặc vào server |
| Java | **25 trở lên** để chạy Paper 26.1.2 (máy tác giả dùng Java 26); **JDK 21 trở lên** để build plugin | Chạy server, build plugin |
| Python | **3.11 trở lên** (cú pháp chạy được từ 3.10) | Chạy worker |
| Broker MQTT | Broker của thầy, hoặc Mosquitto 2.x trên máy mình | Chạy dữ liệu thật |
| Google Gemini API key | Lấy miễn phí tại <https://aistudio.google.com/apikey> | Chỉ cần cho `/hoidap` |
| RAM | Từ 4 GB (server dùng `-Xmx2G`) | Chạy server |

### 6.2. Tải repo

- Cách nhanh: trên trang GitHub bấm **Code → Download ZIP**, rồi giải nén (ví dụ ra `C:\MAH`).
- Hoặc dùng git:

  ```bat
  git clone https://github.com/AugustLee25/MAH---Minecraft-Assitance-for-Hust.git
  ```

> [!NOTE]
> Nếu đã tải repo **trước ngày 03/12/2026**, hãy tải lại (hoặc `git pull`). Bản cũ để world ở thư mục gốc và là bản chụp tháng 6/2026. Bản chính hiện nằm ở `paper-server/world`.

Trong **Minecraft Launcher**, mở tab **Installations → New installation**, ở mục *Version* chọn **release 26.1.2**, bấm **Create** rồi **Play** ở bản vừa tạo.

### 6.3. Cách A – Xem world bằng chế độ chơi đơn

Đơn giản nhất, không cần cài thêm gì. Plugin không chạy ở chế độ này: các lệnh `/hocphan`, `/hustnews`… không có, nhưng mọi công trình và bảng tin 3D đã lưu vẫn hiển thị.

1. Mở **File Explorer**, gõ `%APPDATA%\.minecraft\saves` vào thanh địa chỉ rồi nhấn Enter.
2. Chép **nguyên thư mục** `paper-server\world` vào đây và đổi tên cho dễ nhận, ví dụ `MAH_VirtualCampus`:

   ```text
   %APPDATA%\.minecraft\saves\MAH_VirtualCampus\
   ├── level.dat
   ├── data\
   ├── datapacks\
   ├── dimensions\      ← chứa chunk và cài đặt flat, bắt buộc phải có
   └── players\
   ```

3. Trong game chọn **Singleplayer**, chọn world `world` (thư mục `MAH_VirtualCampus`) rồi bấm **Play Selected World**.
4. Muốn bay và dùng `/tp`: nhấn **Esc → Open to LAN**, bật **Allow Commands** → **Start LAN World**, rồi gõ `/gamemode creative`.

> [!WARNING]
> **Không** tạo world mới rồi chép đè từng phần (chỉ thư mục `region`, hoặc chỉ `level.dat`). Cài đặt flat nằm trong `dimensions/minecraft/overworld/data/minecraft/world_gen_settings.dat`. Thiếu file này, game sẽ sinh địa hình thường.

### 6.4. Cách B – Chạy server Paper kèm plugin

1. **Cài Java 25 trở lên**, ví dụ Eclipse Temurin 25 tại <https://adoptium.net/>. Kiểm tra bằng `java -version` trong Command Prompt.
2. Vào thư mục `paper-server` và **nhấp đúp `start.bat`**. Ở lần chạy đầu, script sẽ:
   - tạo `server.properties` từ `server.properties.example` (RCON tắt, người chơi mới vào ở chế độ Creative);
   - hỏi **có đồng ý Minecraft EULA không** (<https://aka.ms/MinecraftEULA>), bấm `Y`;
   - để Paper tải thư viện và file server của Mojang (khoảng 130 MB, cần Internet, 1–3 phút).

   Chờ đến dòng `Done (...)! For help, type "help"`. Nếu Windows Firewall hỏi, chọn **Allow** cho Java.
3. Mở Minecraft 26.1.2 → **Multiplayer → Add Server** → *Server Address*: `localhost` → **Join Server**.
4. Gõ vào **cửa sổ server** (không có dấu `/`) để cấp quyền OP cho mình:

   ```text
   op <tên nhân vật>
   ```

5. **Tắt server** bằng lệnh `stop` trong cửa sổ server. Đừng đóng ngang cửa sổ, để world được lưu đầy đủ.

Máy khác trong cùng mạng LAN muốn vào thì thay `localhost` bằng địa chỉ IPv4 của máy chạy server (xem bằng `ipconfig`). Server mẫu đặt `online-mode=false`, nên chỉ nên chạy trong máy cá nhân hoặc mạng LAN.

Khi chưa điền mật khẩu broker, plugin chỉ ghi log và tự thử kết nối lại. Server và world vẫn chạy bình thường, chỉ chưa có dữ liệu thật.

### 6.5. Kết nối dữ liệu thật

**Bước 1 – Cấu hình plugin.** Lần chạy server đầu tiên, plugin tạo file `paper-server/plugins/VirtualCampus_DungLM/config.yml`:

```yaml
# Trích các khóa chính; file đầy đủ có thêm topic, QoS và danh sách chuyên mục
mqtt:
  broker-uri: "tcp://mqtt.toolhub.app:1883"   # Mosquitto trên máy mình: "tcp://127.0.0.1:1883"
  client-id-prefix: "vc-dunglm"               # plugin tự thêm hậu tố ngẫu nhiên
  username: "dunglm"
  password: ""                                # ← điền mật khẩu broker vào đây
  keep-alive-seconds: 30
  connection-timeout-seconds: 10
  retry:
    initial-delay-seconds: 2
    max-delay-seconds: 60

news:
  breaking:
    default-subscription: "all"   # người chơi chưa dùng /hustnews: "all" hoặc "none" (chỉ tin khẩn)
    max-title-length: 120
    dedup-cache-size: 500
    max-age-minutes: 1440
    time-zone: "Asia/Ho_Chi_Minh"
```

Điền `password` rồi restart server (gõ `stop`, chạy lại `start.bat`).

**Bước 2 – Chạy các worker.** Mỗi worker chạy liên tục trong một cửa sổ riêng, nhấn Ctrl+C để dừng:

```bat
cd python-worker
pip install -r requirements.txt

python rss_worker.py        --host mqtt.toolhub.app --username <tài_khoản> --password <mật_khẩu>
python course_worker.py     --host mqtt.toolhub.app --username <tài_khoản> --password <mật_khẩu>
python halloffame_worker.py --host mqtt.toolhub.app --username <tài_khoản> --password <mật_khẩu>

set GEMINI_API_KEY=<API key Google Gemini>
python ai_worker.py         --host mqtt.toolhub.app --username <tài_khoản> --password <mật_khẩu>
```

> [!IMPORTANT]
> Mỗi worker chỉ nên chạy **một bản** trên mỗi broker. Hai `course_worker.py` cùng chạy thì plugin vẫn chỉ nhận phản hồi đầu tiên, nhưng API bị gọi gấp đôi. Riêng `rss_worker.py` có file khóa nên bản thứ hai tự thoát.

**Thử worker mà không cần MQTT hay Minecraft:**

```bat
python course_worker.py --lookup IT3100                 REM in JSON thẻ học phần
python halloffame_worker.py --lookup 20235686           REM lưu halloffame_preview.png (phóng to 4 lần)
python halloffame_worker.py --lookup 20235686 --no-dither
python rss_worker.py --once --dry-run                   REM in các tin mới, không gửi, không ghi file
python ai_worker.py --ask "Học phí kỳ này bao nhiêu?"   REM cần GEMINI_API_KEY
python ai_worker.py --list-models                       REM xem các model mà API key dùng được
```

### 6.6. Thử với broker cục bộ (Mosquitto)

Muốn thử mà không ảnh hưởng tới server thật, hãy cài Mosquitto chạy ở `127.0.0.1:1883`, đặt `broker-uri` của plugin về `tcp://127.0.0.1:1883`, để trống `username`/`password`, rồi chạy worker **không** kèm `--host`. Các script trong `python-worker/tests/` mặc định dùng broker cục bộ:

```bat
cd python-worker
python tests\test_board.py --x 178 --y -56 --z 227   REM hiện bảng tin mẫu đúng chỗ trong world
python tests\test_board.py --clear                   REM gỡ bảng, xóa bản tin retained
python tests\test_breaking_news.py                   REM gửi tin mẫu nhiều mức ưu tiên
```

### 6.7. Build plugin từ mã nguồn

Cần JDK 21 trở lên. Lần chạy đầu, `mvnw.cmd` tự tải Maven 3.9.11.

```bat
cd mqtt-plugin
mvnw.cmd clean package
copy target\VirtualCampus_DungLM.jar ..\paper-server\plugins\
```

Tên file jar cố định là `VirtualCampus_DungLM.jar` (không kèm số phiên bản), để khi cài lên máy chủ dùng chung không đè plugin của nhóm khác.

---

## 7. Hướng dẫn sử dụng trong game

**Nhận tin tức theo sở thích:**

```text
/hustnews                      xem trạng thái (đang nhận chuyên mục nào; OP thấy thêm trạng thái MQTT)
/hustnews all                  nhận mọi chuyên mục
/hustnews off                  chỉ nhận TIN KHẨN
/hustnews only hocbong daotao  chỉ nhận Học bổng và Đào tạo
/hustnews add sukien           thêm chuyên mục Sự kiện
/hustnews remove sukien        bỏ chuyên mục Sự kiện
```

Tên chuyên mục có gợi ý khi nhấn Tab. Tin khẩn (`HIGH`) luôn được gửi, dù đã tắt mọi chuyên mục.

**Tra cứu học phần:**

```text
/hocphan IT3100        tra theo mã (khớp chính xác được ưu tiên)
/hocphan lập trình     tìm theo từ khóa, hiện kết quả đầu tiên kèm danh sách mã khác
/hocphan Giải tích I   tên trùng nhiều học phần → có cảnh báo ⚠
```

Trong thẻ kết quả: bấm vào mã học phần điều kiện để tra tiếp, rê chuột vào **[Mục tiêu]**/**[Nội dung]** để đọc, bấm **[Cây học phần ➜]** để mở sơ đồ trên trình duyệt.

**Nhận bản đồ vinh danh:** `/vinhdanh 20235686`. Bản đồ vào thẳng túi đồ, túi đầy thì rơi dưới chân. Cầm trên tay để xem, hoặc đặt vào khung treo tường.

**Hỏi trợ lý ảo:** `/hoidap Học phần IT3100 học những gì?`. Câu trả lời thường đến sau vài giây. Nếu worker chưa chạy, sau 15 giây sẽ có thông báo hết hạn chờ.

**Phân vai trò (tùy chọn):** cài LuckPerms rồi gán, ví dụ `/lp user <tên> permission set hust.role.sinhvien true`. Tin có `"audience": {"roles": ["sinhvien"]}` khi đó chỉ đến người có vai trò này.

---

## 8. Kiểm thử

| Script / lệnh | Kiểm tra gì | Cần MQTT | Cần Minecraft |
|---|---|---|---|
| `tests/test_breaking_news.py` (+ `.ipynb`) | Gửi tin mẫu theo từng mức ưu tiên, chuyên mục, vai trò và world | ✅ | để xem kết quả |
| `tests/test_rss_worker.py` | Phân loại 16 bài mẫu (gồm các ca khó "báo"/"bão", "tuyển sinh viên"), chống gửi lặp qua 3 chu kỳ | không | không |
| `tests/test_course_lookup.py` | Plugin mô phỏng gửi yêu cầu `/hocphan` tới `course_worker.py` | ✅ | không |
| `tests/test_halloffame.py` | Plugin mô phỏng `/vinhdanh`, lưu ảnh nhận được | ✅ | không |
| `tests/test_board.py` | Gửi/xóa bảng tin (retained); `--dry-run` chỉ in JSON | ✅ | để xem kết quả |
| `--lookup`, `--once --dry-run`, `--ask` | Thử riêng từng worker với dữ liệu thật | không | không |

Hai script mô phỏng plugin dùng `serverId = server-test` để không lẫn với server thật. Script nào có kiểm tra thất bại sẽ thoát với mã 1.

**Kết quả nổi bật** (chi tiết trong [`PROJECT_STATE.md`](PROJECT_STATE.md), mục 9):

- **Tin nóng:** chạy trên Paper 1.21.1 và 26.1.2 với 3 bot mineflayer. Lọc đúng 100% kịch bản, gửi dồn 300 tin QoS 1 không mất tin, tự kết nối lại khi broker khởi động lại.
- **Học phần:** độ trễ khứ hồi 25–300 ms khi gọi API, khoảng 1 ms khi trúng cache. 40/40 lần phản hồi sát mốc timeout đều cho đúng 1 thông báo. API chậm nhỏ giọt bị cắt đúng ở 8 giây.
- **RSS:** phân loại đúng cả 7 luật chuyên mục. Khởi động lại không gửi lại tin cũ. Với feed thật, giờ đăng được sửa đúng theo trang bài viết.
- **Bảng tin:** 11/11 ca tấn công cho đúng số dòng, kể cả 20.000 thẻ lồng nhau.
- **Vinh danh:** bảng màu khớp 244/244. Khứ hồi qua broker 284 ms lần đầu, 23 ms lần sau.
- **Trợ lý ảo:** 18/18 kiểm tra với client Gemini giả lập. 32/32 ca hiển thị phía Java (fuzz 50.000 đầu vào) không rò rỉ thẻ `click`/`hover`.

World lưu ngày 23/09/2026 có sẵn bảng tin thử nghiệm và hai bản đồ vinh danh treo trên khung, tạo ra trong lúc thử trong game.

---

## 9. Bảo mật

Repo để **công khai**, nên **không chứa mật khẩu hay khóa API**:

| Thông tin | Đặt ở đâu trên máy chạy | Ghi chú |
|---|---|---|
| Mật khẩu broker MQTT | `paper-server/plugins/VirtualCampus_DungLM/config.yml` và tham số `--password` của worker | File cấu hình thật đã nằm trong `.gitignore` |
| Mật khẩu RCON | `paper-server/server.properties` | Repo chỉ có `server.properties.example`, đã **tắt RCON** |
| Gemini API key | Biến môi trường `GEMINI_API_KEY` hoặc tham số `--api-key` | Không ghi vào mã nguồn |

Ngoài ra:

- Broker production yêu cầu đăng nhập, và ACL chỉ cho tài khoản của đồ án đọc/ghi nhánh `minecraft/#`.
- Không mở cổng RCON 25575 ra Internet.
- Server mẫu đặt `online-mode=false` để dễ thử, nên chỉ chạy trong máy cá nhân hoặc mạng LAN.

---

## 10. Xử lý sự cố

| Hiện tượng | Nguyên nhân | Cách xử lý |
|---|---|---|
| Vào world thấy đồi núi, cây cối thay vì mặt phẳng | Sai phiên bản, hoặc chép thiếu file | Xem phần giải thích bên dưới |
| Báo *Outdated/Incompatible client* | Launcher đang chạy bản khác 26.1.2 | Tạo installation **release 26.1.2** ([mục 6.2](#62-tải-repo)) |
| `start.bat` báo chưa cài Java, hoặc `UnsupportedClassVersionError` | Chưa có Java, hoặc Java dưới 25 | Cài Java 25 trở lên |
| Cửa sổ server tắt ngay và nhắc EULA | Chưa đồng ý EULA | Chạy lại `start.bat`, bấm `Y` |
| `FAILED TO BIND TO PORT` | Cổng 25565 đang bị server khác dùng | Tắt server kia, hoặc đổi `server-port` trong `server.properties` |
| `/tp` báo không có quyền | Chưa có quyền OP | Server: `op <tên>` trong cửa sổ server. Chơi đơn: Open to LAN, bật Allow Commands |
| Log lặp lại thông báo MQTT không kết nối được | Chưa điền mật khẩu broker, hoặc sai địa chỉ broker | Xem [mục 6.5](#65-kết-nối-dữ-liệu-thật) |
| `/hocphan`, `/vinhdanh`, `/hoidap` báo hết hạn chờ | Worker tương ứng chưa chạy, hoặc đang nối vào broker khác | Chạy worker với cùng `--host` mà plugin đang dùng |
| `/hoidap` báo API key sai hoặc hết hạn mức | Thiếu hay sai `GEMINI_API_KEY`, hoặc hết quota | Kiểm tra key; `python ai_worker.py --list-models` để chọn model khác |
| Bảng tin không hiện | Tọa độ ở vùng chưa được tạo, hoặc sai tên world | Đặt bảng ở chỗ đã có người đi qua; xem log `[Board]` |
| Bản đồ vinh danh cũ bị trống sau khi đổi máy | Ảnh do plugin vẽ lúc chạy và lưu trong `plugins/VirtualCampus_DungLM/halloffame/`, thư mục này không có trong repo | Gõ lại `/vinhdanh <mssv>` khi worker đang chạy |
| Báo world đang được dùng (`session.lock`) | World đang mở ở server hoặc game khác | Đóng nơi đang mở rồi mở lại |

<details>
<summary><b>Vì sao mở world ra lại là địa hình bình thường?</b></summary>

World được lưu bằng **Minecraft/Paper 26.1.2** theo định dạng mới. Dữ liệu không còn nằm ở vị trí mà các bản cũ vẫn tìm:

```text
paper-server/world/
├── level.dat                          ← chỉ còn thông tin chung (tên, điểm xuất hiện, phiên bản)
├── data/                              ← bản đồ, scoreboard…
├── players/                           ← dữ liệu người chơi
└── dimensions/minecraft/
    ├── overworld/
    │   ├── region/                    ← chunk (công trình) của thế giới chính
    │   ├── entities/                  ← thực thể, gồm bảng tin 3D và khung treo bản đồ
    │   └── data/minecraft/
    │       └── world_gen_settings.dat ← cài đặt FLAT (bedrock, 2 đất, cỏ; biome plains)
    ├── the_nether/
    └── the_end/
```

- **Mở bằng bản cũ hơn** (1.21.x trở xuống): game tìm chunk ở `world/region/` và cài đặt địa hình trong `level.dat`. Không thấy gì, nó tự sinh **địa hình thường**.
- **Tạo world mới rồi chép đè vài thư mục**: world mới mang cài đặt *Default*. Chunk nào chưa có sẽ được sinh theo địa hình thường.
- **Mở bằng bản mới hơn** 26.1.2: world bị nâng cấp **một chiều**, sau đó không mở lại bằng 26.1.2 được nữa. Nên giữ một bản sao trước khi thử.

**Cách nhận biết đã mở đúng:** mặt đất phẳng ở y = -61, và cổng Parabol nằm ở phía Đông Nam điểm xuất hiện.

</details>

---

## 11. Lộ trình phát triển

**Học kỳ 2 – triển khai lên máy chủ của thầy:**

- [ ] Chạy 4 worker 24/24 trên máy chủ Linux dưới dạng **Ubuntu systemd service** (một template unit `mah-worker@.service`, tự chạy khi khởi động, tự bật lại khi lỗi).
- [ ] Chuyển thông tin đăng nhập broker của worker sang biến môi trường, để mật khẩu không lộ qua danh sách tiến trình.
- [ ] Cài plugin lên máy chủ Paper riêng và kiểm thử đầu-cuối trong game.
- [ ] Hoàn tất các kịch bản còn cần kiểm thử trong game: timeout khi tắt worker, người chơi thoát giữa chừng, bảng tin ở chunk chưa nạp.

**Các nhóm API tiếp theo:**

- [ ] **IoT & Nhúng:** hiển thị số liệu cảm biến môi trường SOICT, định vị người dùng, điều khiển thiết bị thật qua Serial.
- [ ] **Multimedia:** phát video livestream HLS (`.m3u8`) ngay trong game.
- [ ] **AI:** NPC dùng Gemini kết hợp RAG trên dữ liệu của trường, thay cho bảng tin tĩnh.

Nhờ kiến trúc "1 bộ điều hướng – nhiều handler", mỗi nhóm mới chỉ cần thêm worker, topic và handler riêng, không phải sửa các luồng đang chạy.

---

## 12. Lịch sử phát triển

| Thời gian | Mốc |
|---|---|
| 6–7/2026 | **Giai đoạn 1:** script Python cào RSS rồi ghi thẳng vào game qua RCON (`text_display`). Mã nguồn còn trong lịch sử repo, xem commit [`60e2cfe`](https://github.com/AugustLee25/MAH---Minecraft-Assitance-for-Hust/tree/60e2cfee0e5d7d466940a358ac2d89444058f247) |
| 15/09/2026 | Thiết kế kiến trúc MQTT; plugin lõi (`MqttService`, `TopicRouter`) và luồng tin nóng |
| 22/09/2026 | Tra cứu học phần (request/reply), worker RSS thật, bảng tin 3D qua topic retained |
| 23/09/2026 | Con đường danh dự, trợ lý ảo Gemini; chuyển sang broker production của thầy |
| 03/12/2026 | Đưa bản chính lên GitHub, bỏ mọi bí mật khỏi repo, viết lại README |

---

## 13. Tác giả, lời cảm ơn và nguồn dữ liệu

- **Tác giả:** Lê Minh Dũng – IT-E6, Đại học Bách khoa Hà Nội.
- **Giảng viên hướng dẫn:** ThS. Nguyễn Đức Tiến. Thầy cung cấp broker MQTT cho đồ án.
- **Nguồn dữ liệu:** tin tức từ RSS công khai của <https://hust.edu.vn>; học phần và ảnh sinh viên từ `api.toolhub.app`; câu trả lời AI từ Google Gemini.
- **Thư viện chính:**
  - Java: Paper API, Eclipse Paho MQTT, Adventure/MiniMessage;
  - Python: paho-mqtt, requests, feedparser, BeautifulSoup, Pillow, google-generativeai;
  - công cụ xây dựng: WorldEdit.
- **Hình minh họa:** mọi hình trong `docs/images/` do tác giả tạo bằng code, từ dữ liệu world và đúng các hàm của worker. Ảnh chân dung là ảnh thẻ của chính tác giả, được tác giả đồng ý đưa lên. Các ảnh chụp trong game được bổ sung dần (xem [docs/images/README.md](docs/images/README.md)).

<sub>Đồ án học tập, không liên kết với Mojang Studios hay Microsoft. Minecraft là thương hiệu của Mojang Studios.</sub>

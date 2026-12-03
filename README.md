# MAH – Minecraft Assistance for HUST (Virtual Campus)

Đồ án tốt nghiệp: **Nghiên cứu và xây dựng hệ thống tự động hóa phân phối dữ liệu đa phương tiện trong môi trường thực tế ảo (Virtual Campus)**.
Sinh viên: **Lê Minh Dũng** (IT-E6, Đại học Bách khoa Hà Nội) · Giảng viên hướng dẫn: **ThS. Nguyễn Đức Tiến**.

Repo này là **bản chính đang chạy** của đồ án:

- `paper-server/` – server PaperMC 26.1.2 dựng sẵn, kèm **thế giới flat** của đồ án (`paper-server/world`, lưu ngày 23/09/2026);
- `mqtt-plugin/` – mã nguồn plugin Java `VirtualCampus_DungLM` (nhận dữ liệu qua MQTT, hiển thị trong game);
- `python-worker/` – các worker Python lấy dữ liệu của trường (tin tức, học phần, ảnh vinh danh, trợ lý ảo Gemini).

> **Thầy chỉ cần xem thế giới?** Hãy dùng đúng **Minecraft Java Edition 26.1.2** và làm theo [mục 1](#1-xem-thế-giới-flat).
> Mở world bằng phiên bản khác (ví dụ 1.21.x), hoặc tạo world mới rồi chép đè một phần file, sẽ ra **địa hình bình thường** thay vì flat. Nguyên nhân và cách sửa ở [mục 2](#2-vì-sao-mở-ra-lại-là-world-bình-thường).

## Mục lục

1. [Xem thế giới flat](#1-xem-thế-giới-flat)
2. [Vì sao mở ra lại là world bình thường?](#2-vì-sao-mở-ra-lại-là-world-bình-thường)
3. [Cấu trúc repo](#3-cấu-trúc-repo)
4. [Chạy đầy đủ hệ thống (MQTT + worker)](#4-chạy-đầy-đủ-hệ-thống-mqtt--worker)
5. [Build lại plugin từ mã nguồn](#5-build-lại-plugin-từ-mã-nguồn)
6. [Bảo mật: những gì không có trong repo](#6-bảo-mật-những-gì-không-có-trong-repo)
7. [Xử lý sự cố](#7-xử-lý-sự-cố)
8. [Lịch sử phát triển](#8-lịch-sử-phát-triển)

---

## 1. Xem thế giới flat

Có hai cách, chọn một:

| | **Cách A – Chơi đơn** (đơn giản nhất) | **Cách B – Chạy server kèm theo** (đầy đủ nhất) |
|---|---|---|
| Cần cài | Minecraft Java Edition 26.1.2 | Minecraft Java Edition 26.1.2 + Java 25 trở lên |
| Xem được | Toàn bộ công trình, bảng tin 3D đã lưu trong world | Như cách A, cộng thêm plugin của đồ án (lệnh `/hustnews`, `/hocphan`…) |
| Thời gian | Khoảng 2 phút | Khoảng 5 phút (lần đầu Paper tải khoảng 130 MB) |

### Bước 0 – Tải repo về máy

- Cách nhanh: trên trang GitHub bấm **Code → Download ZIP**, rồi giải nén (ví dụ ra `C:\MAH`).
- Hoặc dùng git:

  ```bat
  git clone https://github.com/AugustLee25/MAH---Minecraft-Assitance-for-Hust.git
  ```

> Nếu thầy đã tải repo **trước ngày 03/12/2026**: hãy tải lại ZIP (hoặc `git pull`). Bản cũ để world ở thư mục gốc và là bản chụp tháng 6/2026. Bản chính hiện nằm ở `paper-server/world`.

### Bước 1 – Chọn đúng phiên bản Minecraft 26.1.2

Mở **Minecraft Launcher** → tab **Installations** → **New installation** → mục *Version* chọn **release 26.1.2** → **Create** → bấm **Play** ở bản vừa tạo.

World được lưu bằng 26.1.2 nên bản cũ hơn không đọc được (xem [mục 2](#2-vì-sao-mở-ra-lại-là-world-bình-thường)).

### Cách A – Mở bằng chế độ chơi đơn (Singleplayer)

1. Mở **File Explorer**, gõ `%APPDATA%\.minecraft\saves` vào thanh địa chỉ rồi nhấn Enter.
2. Chép **nguyên thư mục** `paper-server\world` vào đây và đổi tên cho dễ nhận, ví dụ `MAH_VirtualCampus`. Kết quả phải đúng như sau:

   ```text
   %APPDATA%\.minecraft\saves\MAH_VirtualCampus\
   ├── level.dat
   ├── data\
   ├── datapacks\
   ├── dimensions\      ← chứa chunk và cài đặt flat, bắt buộc phải có
   └── players\
   ```

3. Trong game chọn **Singleplayer**. World hiện trong danh sách với tên `world` (thư mục `MAH_VirtualCampus`). Chọn nó rồi bấm **Play Selected World**.
4. Muốn bay và dịch chuyển: nhấn **Esc → Open to LAN**, bật **Allow Commands** (bản cũ gọi là *Allow Cheats*) → **Start LAN World**, rồi gõ `/gamemode creative`.

> **Không** tạo world mới rồi chép đè từng phần (chỉ thư mục `region`, hoặc chỉ `level.dat`). Cài đặt flat nằm trong `dimensions/minecraft/overworld/data/minecraft/world_gen_settings.dat`. Thiếu file này, game sẽ sinh địa hình thường.

Ở chế độ chơi đơn, plugin của đồ án không chạy: các lệnh `/hocphan`, `/hustnews`… không có, nhưng mọi công trình và bảng tin 3D đã lưu vẫn hiển thị.

### Cách B – Chạy server Paper kèm theo (có plugin của đồ án)

1. **Cài Java 25 trở lên**, ví dụ Eclipse Temurin 25 tại <https://adoptium.net/>. Kiểm tra bằng cách mở *Command Prompt* và gõ:

   ```bat
   java -version
   ```

   Số phiên bản phải từ **25** trở lên. Máy tác giả dùng Java 26.
2. Vào thư mục `paper-server` và **nhấp đúp `start.bat`**. Ở lần chạy đầu, script sẽ:
   - tạo `server.properties` từ `server.properties.example` (RCON tắt, người mới vào ở chế độ Creative);
   - hỏi **có đồng ý Minecraft EULA không** (<https://aka.ms/MinecraftEULA>): bấm `Y`;
   - để Paper tải thư viện và file server của Mojang (khoảng 130 MB, cần Internet, 1–3 phút).

   Chờ đến khi cửa sổ hiện dòng `Done (...)! For help, type "help"`. Nếu Windows Firewall hỏi, chọn **Allow** cho Java.
3. Mở Minecraft 26.1.2 → **Multiplayer → Add Server** → *Server Address*: `localhost` → **Done** → **Join Server**.
4. Người vào lần đầu ở chế độ **Creative**: nhấn Space hai lần để bay. Muốn dùng lệnh `/tp`, gõ vào **cửa sổ server** (không có dấu `/`):

   ```text
   op <tên nhân vật của thầy>
   ```

5. **Tắt server**: gõ `stop` trong cửa sổ server. Đừng đóng ngang cửa sổ để world được lưu đầy đủ.

Máy khác trong cùng mạng LAN muốn vào: thay `localhost` bằng địa chỉ IPv4 của máy chạy server (xem bằng lệnh `ipconfig`). Server đặt `online-mode=false` để tài khoản nào cũng vào được, vì vậy chỉ nên chạy trong máy cá nhân hoặc mạng LAN, không mở cổng ra Internet. `start.bat` cấp 2 GB RAM cho server (`-Xmx2G`), máy nên có từ 4 GB RAM trở lên.

### Những chỗ nên xem trong world

| Vị trí | Tọa độ (x, y, z) | Lệnh dịch chuyển |
|---|---|---|
| Điểm xuất hiện | 0, -61, 0 | `/tp @s 0 -60 0` |
| Bảng tin 3D (thực thể `TextDisplay`, luôn quay về phía người xem) | 178, -56, 227 | `/tp @s 178 -60 220` |
| Chỗ tác giả đứng lần cuối khi lưu world | 255, -45, 294 | `/tp @s 255 -45 294` |

Mặt đất flat gồm 1 lớp bedrock, 2 lớp đất và 1 lớp cỏ; mặt cỏ ở **y = -61**. Nhấn **F3** để xem tọa độ đang đứng.

---

## 2. Vì sao mở ra lại là world bình thường?

World được lưu bằng **Minecraft/Paper 26.1.2** theo định dạng mới. Dữ liệu không còn nằm ở vị trí mà các bản cũ vẫn tìm:

```text
paper-server/world/
├── level.dat                          ← chỉ còn thông tin chung (tên, điểm xuất hiện, phiên bản)
├── data/                              ← bản đồ, scoreboard…
├── players/                           ← dữ liệu người chơi
└── dimensions/minecraft/
    ├── overworld/
    │   ├── region/                    ← chunk (công trình) của thế giới chính
    │   ├── entities/                  ← thực thể, gồm bảng tin 3D
    │   └── data/minecraft/
    │       └── world_gen_settings.dat ← cài đặt FLAT (bedrock, 2 đất, cỏ; biome plains)
    ├── the_nether/
    └── the_end/
```

Vì vậy:

- **Mở bằng bản cũ hơn** (1.21.x trở xuống): game tìm chunk ở `world/region/` và cài đặt địa hình trong `level.dat`. Không thấy gì, nó tự sinh **địa hình thường** với seed ngẫu nhiên.
- **Tạo world mới rồi chép đè vài thư mục**: world mới mang cài đặt *Default*. Chunk nào chưa có sẽ được sinh theo địa hình thường.
- **Bản repo cũ** (trước lần cập nhật ngày 03/12/2026) chứa world chụp tháng 6/2026 ở thư mục gốc, chưa phải bản chính.

**Cách sửa:** xóa world vừa tạo sai, chọn đúng bản **26.1.2**, rồi chép **nguyên thư mục** `paper-server/world` ([Cách A](#cách-a--mở-bằng-chế-độ-chơi-đơn-singleplayer)) hoặc chạy `start.bat` ([Cách B](#cách-b--chạy-server-paper-kèm-theo-có-plugin-của-đồ-án)).

**Cách nhận biết đã mở đúng:** mặt đất phẳng tuyệt đối ở y = -61. Bảng tin 3D nằm ở (178, -56, 227).

> Mở world bằng bản **mới hơn** 26.1.2 sẽ nâng cấp world một chiều; sau đó không mở lại bằng 26.1.2 được nữa. Nên giữ một bản sao trước khi thử.

---

## 3. Cấu trúc repo

```text
MAH---Minecraft-Assitance-for-Hust/
├── README.md                    ← hướng dẫn này
├── PROJECT_STATE.md             ← nhật ký kỹ thuật chi tiết của đồ án
├── mqtt-plugin/                 ← plugin Java (Maven, package vn.hust.plugin)
│   ├── pom.xml, mvnw, mvnw.cmd
│   └── src/main/
│       ├── java/vn/hust/plugin/ ← MqttService, TopicRouter, các Handler/Command
│       └── resources/           ← plugin.yml, config.yml (mật khẩu để trống)
├── python-worker/               ← worker Python + script kiểm thử
│   ├── rss_worker.py            ← cào RSS hust.edu.vn → tin nóng, bảng tin
│   ├── course_worker.py         ← tra cứu học phần (API Toolhub)
│   ├── halloffame_worker.py     ← ảnh vinh danh 128×128 (dither Floyd–Steinberg)
│   ├── ai_worker.py             ← trợ lý ảo Google Gemini (/hoidap)
│   ├── requirements.txt
│   └── tests/                   ← test_board.py, test_breaking_news.py, ...
├── tools/                       ← script sinh báo cáo Word và hình minh họa
│                                  (cần thư mục docs/ chứa bản .md của báo cáo; thư mục này không có trong repo)
└── paper-server/                ← server Paper dựng sẵn
    ├── start.bat                ← chạy server (Windows)
    ├── paper-26.1.2-64.jar      ← Paper 26.1.2, build 64
    ├── server.properties.example← cấu hình mẫu (start.bat tự chép thành server.properties)
    ├── bukkit.yml, spigot.yml, commands.yml, help.yml, wepif.yml, config/
    ├── plugins/
    │   ├── VirtualCampus_DungLM.jar   ← plugin của đồ án
    │   └── worldedit-bukkit-7.4.3.jar ← WorldEdit (công cụ xây dựng)
    └── world/                   ← THẾ GIỚI FLAT (định dạng 26.1.2)
```

Các thư mục `cache/`, `libraries/`, `versions/` và `logs/` của Paper không có trong repo. Paper tự tải và tạo lại chúng ở lần chạy đầu.

---

## 4. Chạy đầy đủ hệ thống (MQTT + worker)

Phần này dành cho việc chạy dữ liệu thật. **Để xem world thì không cần.**

```text
Worker Python ──publish JSON──► Broker MQTT ──► Plugin VirtualCampus_DungLM ──runTask()──► Người chơi
(RSS, API Toolhub,               tcp://mqtt.toolhub.app:1883   MqttService → TopicRouter → Handler
 ảnh, Gemini)
```

### 4.1. Cấu hình plugin

Lần chạy server đầu tiên, plugin tạo file `paper-server/plugins/VirtualCampus_DungLM/config.yml`. Repo để **trống mật khẩu**, nên thầy cần:

1. Mở file đó và điền `password` của tài khoản broker (`username: "dunglm"`);
2. Restart server (gõ `stop` rồi chạy lại `start.bat`).

Khi chưa điền mật khẩu, plugin chỉ ghi log và tự thử kết nối lại (2 giây, tăng dần đến 60 giây). Server và world vẫn chạy bình thường.

Muốn dùng broker trên chính máy mình (Mosquitto), sửa `broker-uri` thành `tcp://127.0.0.1:1883`.

### 4.2. Chạy các worker

Cần Python 3.11 trở lên. Mỗi worker chạy trong một cửa sổ riêng và chạy liên tục; nhấn Ctrl+C để dừng.

```bat
cd python-worker
pip install -r requirements.txt

python rss_worker.py        --host mqtt.toolhub.app --username <tài_khoản> --password <mật_khẩu>
python course_worker.py     --host mqtt.toolhub.app --username <tài_khoản> --password <mật_khẩu>
python halloffame_worker.py --host mqtt.toolhub.app --username <tài_khoản> --password <mật_khẩu>

set GEMINI_API_KEY=<API key Google Gemini>
python ai_worker.py         --host mqtt.toolhub.app --username <tài_khoản> --password <mật_khẩu>
```

Không truyền `--host` thì worker dùng broker cục bộ `127.0.0.1:1883`. Chỉ chạy **một bản** mỗi worker trên mỗi broker.

### 4.3. Lệnh trong game

| Lệnh | Chức năng | Worker cần chạy |
|---|---|---|
| `/hustnews [status\|all\|off\|only\|add\|remove] [chuyên mục]` | Chọn chuyên mục tin tức muốn nhận; OP xem được trạng thái MQTT | `rss_worker.py` |
| `/hocphan <mã học phần \| từ khóa>` | Tra cứu học phần, ví dụ `/hocphan IT3100` | `course_worker.py` |
| `/vinhdanh <mã số sinh viên>` | Nhận bản đồ in ảnh sinh viên trên Con đường danh dự | `halloffame_worker.py` |
| `/hoidap <câu hỏi>` | Hỏi trợ lý ảo HUST (Google Gemini) | `ai_worker.py` |

Bảng tin 3D được cập nhật tự động qua topic retained, không cần lệnh.

### 4.4. Topic MQTT

Mọi topic bắt đầu bằng `minecraft/hust/v1/` (ACL của broker chỉ cho phép nhánh `minecraft/`):

| Topic | Chiều | Ghi chú |
|---|---|---|
| `news/breaking` | worker → plugin | tin nóng, QoS 1, lọc theo vai trò và world |
| `news/board` | worker → plugin | bảng tin 3D, **retained**; payload rỗng sẽ xóa bảng |
| `course/req`, `course/res/{serverId}` | khứ hồi | tra cứu học phần |
| `halloffame/req`, `halloffame/res/{serverId}` | khứ hồi | ảnh vinh danh 16.384 byte, mã hóa Base64 |
| `ai/req`, `ai/res/{serverId}` | khứ hồi | trợ lý ảo Gemini |

### 4.5. Thử nhanh với broker cục bộ

Cài Mosquitto, chạy ở `127.0.0.1:1883`, đặt `broker-uri` của plugin về `tcp://127.0.0.1:1883`, rồi:

```bat
cd python-worker
python tests\test_board.py            REM hiện bảng tin mẫu tại (0, 100, 0)
python tests\test_board.py --clear    REM gỡ bảng và xóa bản tin retained
```

---

## 5. Build lại plugin từ mã nguồn

Cần JDK 21 trở lên. Lần chạy đầu, `mvnw.cmd` tự tải Maven.

```bat
cd mqtt-plugin
mvnw.cmd clean package
copy target\VirtualCampus_DungLM.jar ..\paper-server\plugins\
```

Plugin build với Paper API 1.21.1, chạy được trên Paper 1.21.x (Java 21) và 26.x (Java 25 trở lên).

---

## 6. Bảo mật: những gì không có trong repo

Repo để công khai nên **không chứa mật khẩu hay khóa API**:

| Thông tin | Đặt ở đâu trên máy chạy | Ghi chú |
|---|---|---|
| Mật khẩu broker MQTT | `paper-server/plugins/VirtualCampus_DungLM/config.yml` | File được tạo ở lần chạy đầu; `.gitignore` đã loại |
| Mật khẩu RCON | `paper-server/server.properties` | Không đưa lên; bản mẫu đã **tắt RCON** |
| Gemini API key | Biến môi trường `GEMINI_API_KEY` hoặc tham số `--api-key` | Không ghi vào mã nguồn |

Không mở cổng RCON 25575 và cổng MQTT ra Internet nếu không cần.

---

## 7. Xử lý sự cố

| Hiện tượng | Nguyên nhân | Cách xử lý |
|---|---|---|
| Vào world thấy đồi núi, cây cối thay vì mặt phẳng | Sai phiên bản, hoặc chép thiếu file | Xem [mục 2](#2-vì-sao-mở-ra-lại-là-world-bình-thường) |
| Launcher hoặc server báo khác phiên bản (*Outdated/Incompatible client*) | Launcher đang chạy bản khác 26.1.2 | Tạo installation **release 26.1.2** ([Bước 1](#bước-1--chọn-đúng-phiên-bản-minecraft-2612)) |
| `start.bat` báo chưa cài Java, hoặc Paper báo cần Java mới hơn (*Unsupported Java*, `UnsupportedClassVersionError`) | Chưa có Java hoặc Java dưới 25 | Cài Java 25 trở lên rồi chạy lại `start.bat` |
| Lần đầu chạy, Paper đứng lâu hoặc báo lỗi khi tải file | Paper cần Internet để tải thư viện và file server của Mojang | Kiểm tra mạng rồi chạy lại |
| Cửa sổ server tắt ngay và nhắc EULA | Chưa đồng ý EULA | Chạy lại `start.bat`, bấm `Y` |
| `FAILED TO BIND TO PORT` | Cổng 25565 đang bị server khác dùng | Tắt server kia, hoặc đổi `server-port` trong `server.properties` |
| `/tp` báo không có quyền | Chưa có quyền OP | Server: gõ `op <tên>` trong cửa sổ server. Chơi đơn: Open to LAN, bật Allow Commands |
| Log lặp lại thông báo MQTT không kết nối được | Chưa điền mật khẩu broker | Bình thường khi chỉ xem world; điền theo [mục 4.1](#41-cấu-hình-plugin) nếu cần dữ liệu thật |
| Báo world đang được dùng (`session.lock`) | World đang mở ở server hoặc game khác | Đóng nơi đang mở rồi mở lại |

---

## 8. Lịch sử phát triển

- **Giai đoạn 1 (6–7/2026):** script Python cào RSS rồi ghi thẳng vào game qua RCON (`text_display`). Mã nguồn và README cũ của giai đoạn này vẫn còn trong lịch sử repo, xem tại commit [`60e2cfe`](https://github.com/AugustLee25/MAH---Minecraft-Assitance-for-Hust/tree/60e2cfee0e5d7d466940a358ac2d89444058f247).
- **Giai đoạn 2 (9/2026):** chuyển sang kiến trúc MQTT microservices. Có bảng tin 3D (retained), tin nóng có lọc, tra cứu học phần khứ hồi, Con đường danh dự (ảnh 128×128) và trợ lý ảo Gemini.
- Chi tiết kỹ thuật, kết quả kiểm thử và các quyết định thiết kế: xem [`PROJECT_STATE.md`](PROJECT_STATE.md).

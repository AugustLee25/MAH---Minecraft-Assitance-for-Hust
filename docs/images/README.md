# Hình minh họa cho README

Thư mục này chứa các hình dùng trong [README](../../README.md) của repo.

## Hình đã có (tạo bằng code)

| File | Nội dung | Cách tạo |
|---|---|---|
| `banner.png` | Ảnh bìa: cổng Parabol vẽ isometric | Đọc từng khối từ file region của world rồi vẽ lại |
| `world-map.png` | Bản đồ world nhìn từ trên xuống, có chú thích các địa điểm | Lấy khối trên cùng của từng cột trong file region |
| `cong-parabol.png` | Mặt chính cổng Parabol, nhìn từ phía Nam | Chiếu các khối của cổng lên mặt phẳng phía Nam |
| `vinhdanh-xu-ly-anh.png` | Quy trình xử lý ảnh của lệnh `/vinhdanh` | Chạy đúng các hàm của `python-worker/halloffame_worker.py` với ảnh thẻ của tác giả |

## Ảnh chụp trong game cần bổ sung

Các file `game-*.png` hiện là **ảnh giữ chỗ** (khung nét đứt có chữ "sẽ bổ sung"). Chụp ảnh thật rồi **ghi đè đúng tên file**, README sẽ tự hiện ảnh mới, không cần sửa README.

### Chuẩn bị chung

1. Chạy server theo **Cách B** trong README (mục 6.4) và vào game bằng Minecraft **26.1.2**. Nên để cửa sổ game ở tỷ lệ 16:9, ví dụ 1920×1080.
2. Cấp quyền OP cho mình bằng lệnh `op <tên nhân vật>` trong cửa sổ server, rồi gõ `/time set day` và `/weather clear` cho ảnh sáng rõ.
3. Ảnh cảnh vật: nhấn **F1** để ẩn giao diện. Ảnh có khung chat: nhấn **T** để mở chat cho chữ hiện đầy đủ, không nhấn F1.
4. Nhấn **F2** để chụp. Ảnh lưu ở `%APPDATA%\.minecraft\screenshots\` với tên dạng `2026-12-03_19.30.00.png`.
5. Đổi tên ảnh theo bảng dưới rồi chép vào `docs/images/`, ghi đè ảnh giữ chỗ.

### Danh sách cảnh

| File | Cảnh cần chụp | Cách dựng cảnh | Cần chạy thêm |
|---|---|---|---|
| `game-cong-parabol.png` | Toàn cảnh cổng Parabol | `/tp @s 252 -50 335 180 -12`, nhấn F1 | Không |
| `game-bang-tin.png` | Bảng tin 3D và hai khung ảnh vinh danh trên tường | `/tp @s 184 -57 227 90 0` | Không (bảng đã có trong world). Muốn nội dung mới: `python tests\test_board.py --x 178 --y -56 --z 227` |
| `game-breaking-news.png` | Dòng "⚡ TIN KHẨN HUST ⚡" giữa màn hình và tin trong chat | Chạy cell `[1]` của `python-worker/tests/test_breaking_news.py`, chụp ngay khi title hiện | Broker cục bộ + plugin nối vào broker đó |
| `game-hustnews.png` | Kết quả lệnh `/hustnews` | Gõ `/hustnews`, nhấn T | Không |
| `game-hocphan.png` | Thẻ học phần IT3100 kèm tooltip | Gõ `/hocphan IT3100`, nhấn T, rê chuột vào **[Mục tiêu]** | `course_worker.py` |
| `game-vinhdanh.png` | Bản đồ in ảnh trên tay | Gõ `/vinhdanh 20235686`, cầm bản đồ ở tay chính, nhìn xuống nhẹ | `halloffame_worker.py` |
| `game-hoidap.png` | Câu trả lời của trợ lý ảo | Gõ `/hoidap Học phần IT3100 học những gì?`, nhấn T khi có câu trả lời | `ai_worker.py` và biến môi trường `GEMINI_API_KEY` |

> [!NOTE]
> Script trong `python-worker/tests/` mặc định gửi tới broker cục bộ `127.0.0.1:1883`. Khi chụp ảnh tin nóng, hãy cho plugin nối vào broker cục bộ (README, mục 6.6), để tin thử không đến người chơi trên server thật.

### Lưu ý

- Ảnh nên dưới 2 MB. Có thể cắt bớt phần thừa, miễn giữ tỷ lệ gần 16:9 cho đều nhau.
- Kiểm tra ảnh không lộ thông tin riêng: tên tài khoản của người khác, địa chỉ máy chủ, mật khẩu trên màn hình.

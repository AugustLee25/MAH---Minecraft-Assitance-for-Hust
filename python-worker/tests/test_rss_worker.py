# File: python-worker/tests/test_rss_worker.py
"""
Kiểm thử rss_worker.py bằng một feed RSS mẫu (tự sinh, giờ đăng mới) mà KHÔNG cần server Minecraft.

Cách chạy
  - Terminal: python tests/test_rss_worker.py           (không cần MQTT: publisher giả, file state tạm)
              python tests/test_rss_worker.py --mqtt    (gửi THẬT lên broker: mọi người chơi online thấy các
                                                         tin "[TEST] ...", kể cả một tin KHẨN có chuông; sẽ hỏi lại)
  - VS Code / Jupyter: mỗi khối "# %%" là một cell, chạy lần lượt.
"""

# %% [0] Feed mẫu & hàm tiện ích
from __future__ import annotations

import sys
import tempfile
import time
from email.utils import formatdate
from html import escape
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rss_worker as rw  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BASE = "https://hust.edu.vn/vi/news"
HTML_SUMMARY = ('<p><img src="a.jpg"/><strong>Hạn nộp&nbsp;hồ sơ:</strong> 30/09/2026.</p>'
                '<script>alert(1)</script><p>Xem <a href="https://hust.edu.vn">chi tiết</a> &amp; đăng ký.</p>')

# (tiêu đề, guid | None, mục trong URL, số phút trước, mô tả HTML, category mong đợi, priority mong đợi)
# Mọi tiêu đề có "[TEST]" để người chơi không nhầm với tin thật khi chạy với --mqtt.
MOCK_ITEMS: list[tuple[str, str | None, str, int, str, str, str]] = [
    ("[TEST] THÔNG BÁO KHẨN: Toàn trường nghỉ học chiều nay do ảnh hưởng của bão số 5",
     "mock_001", "hoat-dong-chung", 5, "", "thongbao", "HIGH"),
    ("[TEST] Học bổng KOVA 2026 dành cho sinh viên có hoàn cảnh khó khăn",
     "mock_002", "tin-tuc-su-kien", 30, HTML_SUMMARY, "hocbong", "NORMAL"),
    ("[TEST] Lịch thi cuối kỳ học kỳ 2026.1 các lớp chính quy", "mock_003", "hoat-dong-chung", 40, "", "daotao",
     "NORMAL"),
    ("[TEST] Tuyển sinh thạc sĩ, tiến sĩ đợt 2 năm 2026", "mock_004", "hoat-dong-chung", 50, "", "tuyensinh",
     "NORMAL"),
    ("[TEST] Hội thảo quốc tế về Trí tuệ nhân tạo và Robot", "mock_005", "hoat-dong-chung", 60, "", "sukien",
     "NORMAL"),
    ("[TEST] Công bố 12 đề tài nghiên cứu cấp Bộ năm 2026", "mock_006", "hoat-dong-chung", 70, "", "nghiencuu",
     "NORMAL"),
    ("[TEST] Báo cáo tổng kết công tác sinh viên năm học 2025-2026",      # "báo" không phải "bão"
     "mock_007", "hoat-dong-chung", 80, "", "thongbao", "NORMAL"),
    ("[TEST] Sinh viên Bách khoa giành giải Nhất Olympic Tin học",         # không có GUID -> dùng URL
     None, "tin-tuc-su-kien", 90, "", "sukien", "NORMAL"),
    ("[TEST] Đoàn công tác Nhật Bản thăm Bách khoa Hà Nội",                # phân loại theo mục trong URL
     "mock_009", "khoa-hoc-cong-nghe-dmst", 100, "", "nghiencuu", "NORMAL"),
    ("[TEST] Điểm chuẩn Đại học Bách khoa Hà Nội năm 2026",                # mục chung "tin-tuc-su-kien"
     "mock_010", "tin-tuc-su-kien", 110, "", "tuyensinh", "NORMAL"),
    ("[TEST] Doanh nghiệp Nhật Bản tuyển sinh viên Bách khoa sang làm việc",  # tin việc làm, không phải tuyển sinh
     "mock_011", "hoat-dong-chung", 120, "", "thongbao", "NORMAL"),
    ("[TEST] Thời khoá biểu học kì 2026.1", "mock_012", "hoat-dong-chung", 130, "", "daotao", "NORMAL"),
    ("[TEST] Thông báo lịch nghỉ lễ Quốc khánh 2/9", "mock_013", "hoat-dong-chung", 140, "", "thongbao", "NORMAL"),
    ("[TEST] Cuộc thi <Sáng tạo trẻ> 2026", "mock_014", "hoat-dong-chung", 150, "", "sukien", "NORMAL"),
    ("[TEST] Tin cũ 3 ngày trước: phải bị bỏ qua", "mock_015", "hoat-dong-chung", 3 * 24 * 60, "", "thongbao",
     "NORMAL"),
    ("[TEST] Bản trùng GUID của tin học bổng", "mock_002", "tin-tuc-su-kien", 20, "", "hocbong", "NORMAL"),
]


def build_mock_feed(items=MOCK_ITEMS) -> str:
    now = time.time()
    entries = []
    for index, (title, guid, section, minutes_ago, description, _, _) in enumerate(items, start=1):
        link = f"{BASE}/{section}/mock-{index:03d}.html"
        guid_xml = f'<guid isPermaLink="false"><![CDATA[{guid}]]></guid>' if guid else ""
        entries.append(f"""
        <item>
            <title>{escape(title)}</title>
            <link>{link}</link>
            {guid_xml}
            <pubDate>{formatdate(now - minutes_ago * 60, usegmt=True)}</pubDate>
            <description><![CDATA[{description}]]></description>
        </item>""")
    return f"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Tin Tức (mock)</title><link>{BASE}/</link>{''.join(entries)}
</channel></rss>"""


class FakePublisher:
    """Thay cho rss_worker.Publisher khi không muốn dùng MQTT: ghi lại các payload đã 'gửi'."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def is_connected(self) -> bool:
        return True

    def publish(self, payload: dict[str, Any]) -> bool:
        self.sent.append(payload)
        return True


def check(ok: bool, message: str) -> bool:
    print(("PASS " if ok else "FAIL ") + message)
    return ok


workdir = Path(tempfile.mkdtemp(prefix="rss-worker-test-"))
feed_path = workdir / "mock_hust_rss.xml"
feed_path.write_text(build_mock_feed(), encoding="utf-8")
print(f"Feed mẫu: {feed_path}")

# %% [1] Phân loại category/priority và làm sạch HTML
items = rw.parse_feed(feed_path.read_bytes(), str(feed_path))
expected = {title: (category, priority) for title, _, _, _, _, category, priority in MOCK_ITEMS}
all_ok = True
for item in items:
    news = rw.build_breaking_news(item)
    all_ok &= check((news["category"], news["priority"]) == expected[item.title],
                    f"{news['priority']:6} {news['category']:9} {item.title[:64]}")
html_item = next(item for item in items if item.key == "mock_002")
all_ok &= check(html_item.summary == "Hạn nộp hồ sơ: 30/09/2026. Xem chi tiết & đăng ký.",
                f"summary sạch HTML: {html_item.summary!r}")
broken = build_mock_feed([("[TEST] Emoji hỏng &#55357;&#56832; trong tiêu đề", "bad_1", "hoat-dong-chung", 1, "",
                           "thongbao", "NORMAL")]).replace("&amp;#", "&#")
all_ok &= check(len(rw.parse_feed(broken.encode("utf-8"), "broken")) == 1,
                "tham chiếu ký tự hỏng (&#55357;) không làm hỏng cả feed")

# %% [2] Chống gửi lặp: chạy nhiều chu kỳ, rồi "khởi động lại" (nạp lại sent_news.json)
use_mqtt = "--mqtt" in sys.argv
if use_mqtt:
    print(f"\nSẼ GỬI THẬT {len(MOCK_ITEMS) - 2} tin \"[TEST] ...\" lên {rw.BROKER_HOST}:{rw.BROKER_PORT} "
          f"topic '{rw.TOPIC_BREAKING}': mọi người chơi đang online sẽ thấy, kể cả 1 tin KHẨN có chuông.")
    if "--yes" not in sys.argv and input("Gõ 'yes' để tiếp tục: ").strip().lower() != "yes":
        raise SystemExit("Đã hủy.")
state_path = workdir / "sent_news.json"
publisher = rw.Publisher(rw.BROKER_HOST, rw.BROKER_PORT) if use_mqtt else FakePublisher()
if use_mqtt:
    publisher.start()
    if not publisher.wait_connected(5):
        raise SystemExit("[LỖI] Không kết nối được broker 127.0.0.1:1883")
try:
    store = rw.SentStore(state_path)
    store.load()
    worker = rw.RssWorker([str(feed_path)], store, rw.Fetcher(), publisher, enrich=False)
    results = []
    while not results or results[-1].sent:                  # chạy tới khi một chu kỳ không gửi gì
        results.append(worker.run_cycle())
    for number, result in enumerate(results, start=1):
        print(f"  chu kỳ {number}: mới {result.new}, gửi {result.sent}, bỏ qua (cũ) {result.skipped_old}, "
              f"còn chờ {result.pending}")
    fresh = sum(1 for *_, minutes, _, _, _ in MOCK_ITEMS if minutes < 24 * 60) - 1      # trừ bản trùng GUID
    all_ok &= check(results[0].sent == rw.MAX_PUBLISH_PER_CYCLE and results[0].skipped_old == 1,
                    f"chu kỳ 1 gửi tối đa {rw.MAX_PUBLISH_PER_CYCLE} tin, bỏ qua 1 tin cũ")
    all_ok &= check(sum(result.sent for result in results) == fresh, f"tổng cộng gửi đúng {fresh} tin mới")
    if not use_mqtt:
        times = [payload["publishedAt"] for payload in publisher.sent]
        all_ok &= check(times == sorted(times), "gửi theo thứ tự thời gian (cũ trước)")

    restarted = rw.SentStore(state_path)
    restarted.load()
    after_restart = rw.RssWorker([str(feed_path)], restarted, rw.Fetcher(), publisher, enrich=False).run_cycle()
    all_ok &= check(after_restart.new == 0 and after_restart.sent == 0,
                    f"khởi động lại: nạp {len(restarted)} bản ghi, không gửi lại tin nào")
finally:
    if use_mqtt:
        publisher.stop()

print("\nKẾT QUẢ:", "TẤT CẢ ĐỀU ĐẠT" if all_ok else "CÓ KIỂM TRA THẤT BẠI")
if __name__ == "__main__" and "ipykernel" not in sys.modules:   # chạy từ terminal/CI: mã thoát 1 nếu có lỗi
    sys.exit(0 if all_ok else 1)

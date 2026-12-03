# File: python-worker/tests/test_breaking_news.py
"""
Worker mô phỏng: đẩy tin nóng vào MQTT để kiểm thử BreakingNewsHandler của MyMqttPlugin.

Cách chạy
  - VS Code / Jupyter: mỗi khối "# %%" là một cell, chạy lần lượt từng cell.
  - Terminal: python test_breaking_news.py  (chạy toàn bộ kịch bản)

Cài thư viện:  pip install "paho-mqtt>=2.0"
Trước khi test: Mosquitto đang chạy, server Paper đã bật plugin và có người chơi online.
"""

# %% [0] Cấu hình & hàm tiện ích
from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any, Iterable

import paho.mqtt.client as mqtt

BROKER_HOST = "127.0.0.1"
BROKER_PORT = 1883
TOPIC_BREAKING = "minecraft/hust/v1/news/breaking"
QOS = 1
CONNECT_TIMEOUT_SEC = 5


def build_news(
    title: str,
    *,
    category: str = "thongbao",
    priority: str = "NORMAL",
    url: str = "https://hust.edu.vn/vi/news/",
    summary: str = "",
    roles: Iterable[str] = (),
    worlds: Iterable[str] = (),
    news_id: str | None = None,
    published_at: int | None = None,
) -> dict[str, Any]:
    """Tạo payload đúng Data Schema của plugin (Models.BreakingNews)."""
    return {
        "id": news_id or f"test-{uuid.uuid4().hex[:12]}",
        "title": title,
        "summary": summary,
        "url": url,
        "category": category,
        "priority": priority,                    # LOW | NORMAL | HIGH
        "audience": {"roles": list(roles), "worlds": list(worlds)},
        "publishedAt": int(time.time() if published_at is None else published_at),  # epoch GIÂY
    }


def _create_client() -> mqtt.Client:
    client_id = f"vc-test-{uuid.uuid4().hex[:6]}"
    if hasattr(mqtt, "CallbackAPIVersion"):          # paho-mqtt 2.x
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    return mqtt.Client(client_id=client_id)          # paho-mqtt 1.x


def publish_raw(
    payloads: Iterable[str | bytes],
    *,
    topic: str = TOPIC_BREAKING,
    qos: int = QOS,
    retain: bool = False,
    delay_sec: float = 0.5,
) -> None:
    """Kết nối broker, gửi lần lượt từng payload (chờ broker xác nhận), rồi ngắt kết nối."""
    connected = threading.Event()
    connect_error: list[str] = []

    def on_connect(client, userdata, flags, reason_code, properties=None):
        failed = getattr(reason_code, "is_failure", reason_code != 0)
        if failed:
            connect_error.append(str(reason_code))
        connected.set()

    client = _create_client()
    client.on_connect = on_connect
    try:
        client.connect(BROKER_HOST, BROKER_PORT, keepalive=30)
    except OSError as exc:
        raise SystemExit(f"[LỖI] Không kết nối được broker {BROKER_HOST}:{BROKER_PORT} -> {exc}") from exc

    client.loop_start()  # thread nền xử lý mạng -> không làm treo kernel Jupyter
    try:
        if not connected.wait(CONNECT_TIMEOUT_SEC) or connect_error:
            raise SystemExit(f"[LỖI] Broker từ chối kết nối: {connect_error or 'timeout'}")

        for payload in payloads:
            info = client.publish(topic, payload, qos=qos, retain=retain)
            info.wait_for_publish(timeout=5)
            status = "OK " if info.is_published() else "LỖI"
            text = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else payload
            print(f"[{status}] {topic} (qos={qos}, retain={retain}) <- {text[:110]}")
            time.sleep(delay_sec)
    finally:
        client.loop_stop()
        client.disconnect()


def publish_news(*news_items: dict[str, Any], **kwargs: Any) -> None:
    """Gửi một hoặc nhiều tin (dict) dưới dạng JSON UTF-8."""
    publish_raw([json.dumps(item, ensure_ascii=False) for item in news_items], **kwargs)


# %% [1] Tin KHẨN (HIGH): mọi người chơi đều nhận, có title giữa màn hình + chuông
publish_news(build_news(
    "Thông báo khẩn: Tạm dừng học trực tiếp do bão",
    summary="Toàn bộ sinh viên học trực tuyến từ 14h hôm nay. Theo dõi email trường để cập nhật.",
    category="thongbao",
    priority="HIGH",
))
# Kỳ vọng: TẤT CẢ người chơi thấy tin, kể cả người đã gõ /hustnews off

# %% [2] Tin THƯỜNG chuyên mục "hocbong": có action bar + âm thanh nhẹ
publish_news(build_news(
    "Học bổng KOVA 2026 dành cho sinh viên có hoàn cảnh khó khăn",
    summary="Hạn nộp hồ sơ 30/09. Mỗi suất trị giá 10 triệu đồng.",
    category="hocbong",
    priority="NORMAL",
))
# Kỳ vọng: người chơi đã /hustnews off hoặc /hustnews remove hocbong KHÔNG nhận

# %% [3] Tin THẤP (LOW) chuyên mục "sukien": chỉ hiện trong chat
publish_news(build_news("Ngày hội việc làm Bách Khoa 2026", category="sukien", priority="LOW"))

# %% [4] Lọc theo VAI TRÒ: chỉ ai có permission hust.role.giangvien mới nhận
publish_news(build_news(
    "Họp giao ban giảng viên SOICT lúc 15h",
    category="daotao",
    priority="HIGH",
    roles=["giangvien"],
))
# Kỳ vọng: người chơi thường không nhận; cấp quyền để thử:
#   /lp user <tên> permission set hust.role.giangvien true   (cần plugin LuckPerms)

# %% [5] Lọc theo KHU VỰC (world): chỉ người đang ở world "world_nether" nhận
publish_news(build_news(
    "Cảnh báo: khu vực thí nghiệm đang bảo trì",
    category="thongbao",
    priority="NORMAL",
    worlds=["world_nether"],
))

# %% [6] CHỐNG TRÙNG: gửi 2 lần cùng id -> plugin chỉ hiển thị 1 lần
duplicate = build_news("Tin kiểm thử chống trùng", category="daotao", news_id=f"dup-{uuid.uuid4().hex[:8]}")
publish_news(duplicate, duplicate)
# Kỳ vọng (console server): "[BreakingNews] Bỏ qua tin trùng id=dup-..."

# %% [7] DỮ LIỆU LỖI: plugin phải ghi cảnh báo, KHÔNG crash, KHÔNG rớt kết nối MQTT
publish_raw([
    "{ đây không phải JSON",                                              # JSON hỏng
    json.dumps({"id": "no-title"}),                                       # thiếu title
    json.dumps({"id": "bad-type", "title": "Sai kiểu", "publishedAt": "hôm qua"}, ensure_ascii=False),
])
publish_news(build_news("Tin cũ từ 3 ngày trước", published_at=int(time.time()) - 3 * 24 * 3600))
# Kỳ vọng (console server): 3 dòng WARNING + 1 dòng "Bỏ qua tin quá 1440 phút"

# %% [8] Tin RETAINED (sai quy ước, chỉ để thử nghiệm)
publish_news(build_news("Tin retained - chỉ để thử nghiệm", category="daotao"), retain=True)
# Người đang online vẫn thấy tin 1 lần (MQTT 3.1.1 giao cho subscriber hiện tại với cờ retain=0).
# Restart server rồi xem console: "[BreakingNews] Bỏ qua bản tin retained ..." -> tin cũ không bị phát lại.

# %% [9] Dọn bản tin retained ở cell [8] (payload rỗng + retain=True sẽ xóa nó khỏi broker)
publish_raw([b""], retain=True)

# %% [10] Kiểm tra plugin vẫn nhận tin sau các lỗi ở trên
publish_news(build_news("Hệ thống vẫn hoạt động bình thường sau kiểm thử lỗi", priority="HIGH"))

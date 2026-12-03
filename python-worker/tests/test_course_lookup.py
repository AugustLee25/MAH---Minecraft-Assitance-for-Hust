# File: python-worker/tests/test_course_lookup.py
"""
Plugin mô phỏng: gửi request tra cứu học phần như lệnh /hocphan và chờ course_worker.py trả lời.
Dùng để kiểm thử worker mà KHÔNG cần bật server Minecraft.

Cách chạy
  - Terminal 1: python course_worker.py
  - Terminal 2: python tests/test_course_lookup.py            (chạy các kịch bản mặc định)
               python tests/test_course_lookup.py IT3100 MI1111  (tra các chuỗi tùy ý)
  - VS Code / Jupyter: mỗi khối "# %%" là một cell.
"""

# %% [0] Cấu hình & hàm tiện ích
from __future__ import annotations

import json
import sys
import threading
import time
import uuid
from typing import Any

import paho.mqtt.client as mqtt

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BROKER_HOST = "127.0.0.1"
BROKER_PORT = 1883
SERVER_ID = "server-test"                     # khác "server-paper-1" để không lẫn với server thật
TOPIC_REQUEST = "minecraft/hust/v1/course/req"
TOPIC_RESPONSE = f"minecraft/hust/v1/course/res/{SERVER_ID}"
TIMEOUT_SEC = 10                              # giống plugin


def lookup(*queries: str, timeout: float = TIMEOUT_SEC) -> list[dict[str, Any] | None]:
    """Gửi từng request, in phản hồi + độ trễ khứ hồi. Trả về danh sách phản hồi (None = timeout)."""
    responses: dict[str, dict[str, Any]] = {}
    arrived = threading.Condition()
    ready = threading.Event()

    def on_connect(client, userdata, flags, reason_code, properties=None):
        client.subscribe(TOPIC_RESPONSE, qos=1)

    def on_subscribe(client, userdata, mid, *args):
        ready.set()

    def on_message(client, userdata, message):
        body = json.loads(message.payload.decode("utf-8"))
        with arrived:
            responses[body.get("reqId", "")] = body
            arrived.notify_all()

    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"vc-test-{uuid.uuid4().hex[:6]}")
    else:
        client = mqtt.Client(client_id=f"vc-test-{uuid.uuid4().hex[:6]}")
    client.on_connect, client.on_subscribe, client.on_message = on_connect, on_subscribe, on_message
    client.connect(BROKER_HOST, BROKER_PORT, keepalive=30)
    client.loop_start()
    results: list[dict[str, Any] | None] = []
    try:
        if not ready.wait(5):
            raise SystemExit("[LỖI] Không subscribe được topic phản hồi (broker có đang chạy?)")
        for query in queries:
            req_id = str(uuid.uuid4())
            request = {"reqId": req_id, "playerUuid": str(uuid.uuid4()), "query": query, "serverId": SERVER_ID}
            started = time.perf_counter()
            client.publish(TOPIC_REQUEST, json.dumps(request, ensure_ascii=False), qos=1)
            with arrived:
                arrived.wait_for(lambda: req_id in responses, timeout=timeout)
            elapsed_ms = (time.perf_counter() - started) * 1000
            response = responses.get(req_id)
            results.append(response)
            if response is None:
                print(f"[TIMEOUT] {query!r}: không có phản hồi sau {timeout:.0f}s (course_worker.py có đang chạy?)")
            elif response["success"]:
                data = response["data"]
                print(f"[OK  ] {query!r} -> {data['code']} - {data['name']} "
                      f"(khớp đúng: {data['exactMatch']}, {data['totalMatches']} kết quả) | {elapsed_ms:.0f} ms")
            else:
                print(f"[LỖI] {query!r} -> {response['errorMessage']} | {elapsed_ms:.0f} ms")
    finally:
        client.loop_stop()
        client.disconnect()
    return results


# %% [1] Kịch bản mặc định (chỉ chạy tự động khi gọi từ terminal)
if __name__ == "__main__":
    if len(sys.argv) > 1:
        lookup(*sys.argv[1:])
    else:
        lookup(
            "IT3100",       # khớp đúng mã dù API trả BIT3100 lên đầu
            "it3100e",      # không phân biệt hoa thường
            "IT3100",       # lần 2: lấy từ cache của worker, nhanh hơn
            "lập trình",    # tìm theo tên -> không có mã trùng, lấy kết quả đầu
            "ZZZ9999",      # không tìm thấy
            "x",            # từ khóa quá ngắn
        )

# %% [2] In đầy đủ JSON của một phản hồi
# print(json.dumps(lookup("MI1111")[0], ensure_ascii=False, indent=2))

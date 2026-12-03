# File: python-worker/tests/test_halloffame.py
"""
Plugin mô phỏng: gửi yêu cầu vinh danh như lệnh /vinhdanh và chờ halloffame_worker.py trả ảnh.
Dùng để kiểm thử worker mà KHÔNG cần server Minecraft.

Cách chạy
  - Terminal 1: python halloffame_worker.py
  - Terminal 2: python tests/test_halloffame.py                 (các kịch bản mặc định)
               python tests/test_halloffame.py 20235686         (một hoặc nhiều mã số sinh viên)
  - Ảnh nhận được lưu thành tests/halloffame_<mssv>.png để xem đúng những gì người chơi sẽ thấy.
"""

from __future__ import annotations

import base64
import json
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import halloffame_worker as hof  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

BROKER_HOST = "127.0.0.1"
BROKER_PORT = 1883
SERVER_ID = "server-test"                     # khác "server-paper-1" để không lẫn với server thật
TOPIC_REQUEST = "minecraft/hust/v1/halloffame/req"
TOPIC_RESPONSE = f"minecraft/hust/v1/halloffame/res/{SERVER_ID}"
TIMEOUT_SEC = 15                              # giống plugin
OUTPUT_DIR = Path(__file__).resolve().parent


def request_cards(*mssv_list: str, timeout: float = TIMEOUT_SEC) -> list[dict[str, Any]]:
    """Gửi từng yêu cầu, in kết quả + độ trễ khứ hồi, lưu ảnh nhận được. Trả về danh sách phản hồi."""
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
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"vc-test-hof-{uuid.uuid4().hex[:6]}")
    else:
        client = mqtt.Client(client_id=f"vc-test-hof-{uuid.uuid4().hex[:6]}")
    client.on_connect, client.on_subscribe, client.on_message = on_connect, on_subscribe, on_message
    client.connect(BROKER_HOST, BROKER_PORT, keepalive=30)
    client.loop_start()
    results: list[dict[str, Any]] = []
    try:
        if not ready.wait(5):
            raise SystemExit("[LỖI] Không subscribe được topic phản hồi (broker có đang chạy?)")
        for mssv in mssv_list:
            req_id = str(uuid.uuid4())
            request = {"reqId": req_id, "playerUuid": str(uuid.uuid4()), "mssv": mssv, "serverId": SERVER_ID}
            started = time.perf_counter()
            client.publish(TOPIC_REQUEST, json.dumps(request, ensure_ascii=False), qos=1)
            with arrived:
                arrived.wait_for(lambda: req_id in responses, timeout=timeout)
            elapsed_ms = (time.perf_counter() - started) * 1000
            response = responses.get(req_id)
            results.append(response)
            if response is None:
                print(f"[TIMEOUT] {mssv!r}: không phản hồi sau {timeout:.0f}s (halloffame_worker.py có chạy?)")
            elif response["success"]:
                data = response["data"]
                pixels = base64.b64decode(data["imageBase64"])
                out = OUTPUT_DIR / f"halloffame_{data['studentId']}.png"
                hof.preview_image(pixels).resize((512, 512), hof.Image.NEAREST).save(out)
                print(f"[OK  ] {mssv!r} -> {data['studentId']} | {data['name'] or '(chưa có tên)'} | "
                      f"{len(pixels)} byte ảnh | {elapsed_ms:.0f} ms -> {out.name}")
            else:
                print(f"[LỖI] {mssv!r} -> {response['errorMessage']} | {elapsed_ms:.0f} ms")
    finally:
        client.loop_stop()
        client.disconnect()
    return results


if __name__ == "__main__":
    if len(sys.argv) > 1:
        request_cards(*sys.argv[1:])
    else:
        request_cards(
            "20235686",     # có ảnh trong API
            "20235686",     # lần 2: kiểm tra worker vẫn ổn định (API không cache phía worker)
            "99999999",     # API trả 404 -> báo lỗi rõ ràng
            "x",            # mã số sai định dạng
        )

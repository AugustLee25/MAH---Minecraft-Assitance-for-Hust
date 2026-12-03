# File: python-worker/tests/test_board.py
"""
Gửi bảng tin mẫu lên minecraft/hust/v1/news/board (retained, QoS 1) để kiểm thử BoardHandler của MyMqttPlugin.

Cách chạy (Mosquitto đang chạy; server Paper bật plugin thì bảng hiện ngay, bật sau cũng được vì là retained):
    python tests/test_board.py                         # bảng mẫu tại world (0, 100, 0)
    python tests/test_board.py --x 10 --y 80 --z -5    # dời bảng: bảng ở vị trí cũ tự được gỡ
    python tests/test_board.py --clear                 # gỡ bảng + xóa bản tin retained trên broker
    python tests/test_board.py --dry-run               # chỉ in JSON, không gửi

Lưu ý: bản tin retained nằm lại trên broker cho tới khi bị ghi đè hoặc bị xóa bằng --clear.
"""

from __future__ import annotations

import argparse
import json
import math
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
TOPIC_BOARD = "minecraft/hust/v1/news/board"
QOS = 1
CONNECT_TIMEOUT_SEC = 5


def build_board(title: str, lines: list[str], *, world: str = "world",
                x: float = 0, y: float = 100, z: float = 0) -> dict[str, Any]:
    """Payload đúng Data Schema BoardMessage (Models.BoardMessage). Các dòng được dùng thẻ MiniMessage an toàn."""
    return {"title": title, "lines": lines, "world": world, "x": x, "y": y, "z": z}


def sample_board(**location: Any) -> dict[str, Any]:
    now = time.strftime("%H:%M %d/%m/%Y")
    return build_board("TIN NÓNG HUST", [
        "<yellow>•</yellow> Dòng thử nghiệm 1: Lịch thi cuối kỳ 2026.1",
        "<yellow>•</yellow> Dòng thử nghiệm 2: <green>Học bổng KOVA 2026</green>",
        "<yellow>•</yellow> Dòng thử nghiệm 3: <gradient:#42A5F5:#AB47BC>Hội thảo AI & Robot</gradient>",
        "",
        f"<gray><italic>Bảng thử nghiệm - cập nhật {now}</italic></gray>",
    ], **location)


def publish_retained(payload: bytes, *, topic: str = TOPIC_BOARD, host: str = BROKER_HOST,
                     port: int = BROKER_PORT) -> bool:
    """Gửi một bản tin retained (payload rỗng = xóa bản tin retained), chờ broker xác nhận PUBACK."""
    connected = threading.Event()
    errors: list[str] = []

    def on_connect(client, userdata, flags, reason_code, properties=None):
        if getattr(reason_code, "is_failure", reason_code != 0):
            errors.append(str(reason_code))
        connected.set()

    client_id = f"vc-test-board-{uuid.uuid4().hex[:6]}"
    if hasattr(mqtt, "CallbackAPIVersion"):                      # paho-mqtt 2.x
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    else:                                                         # paho-mqtt 1.x
        client = mqtt.Client(client_id=client_id)
    client.on_connect = on_connect
    try:
        client.connect(host, port, keepalive=30)
    except OSError as exc:
        raise SystemExit(f"[LỖI] Không kết nối được broker {host}:{port} -> {exc}") from exc
    client.loop_start()
    try:
        if not connected.wait(CONNECT_TIMEOUT_SEC) or errors:
            raise SystemExit(f"[LỖI] Broker từ chối kết nối: {errors or 'timeout'}")
        info = client.publish(topic, payload, qos=QOS, retain=True)
        try:
            info.wait_for_publish(timeout=5)
        except (RuntimeError, ValueError) as exc:          # mất kết nối ngay lúc gửi
            print(f"[LỖI] {exc}")
            return False
        return info.is_published()
    finally:
        client.disconnect()                                # trước loop_stop: không chờ tin QoS 1 còn treo
        client.loop_stop()


def finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise argparse.ArgumentTypeError("tọa độ phải là số hữu hạn")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Gửi bảng tin mẫu (retained) để test BoardHandler.")
    parser.add_argument("--world", default="world")
    parser.add_argument("--x", type=finite_float, default=0)
    parser.add_argument("--y", type=finite_float, default=100)
    parser.add_argument("--z", type=finite_float, default=0)
    parser.add_argument("--clear", action="store_true", help="gỡ bảng và xóa bản tin retained trên broker")
    parser.add_argument("--dry-run", action="store_true", help="chỉ in JSON, không gửi")
    parser.add_argument("--topic", default=TOPIC_BOARD, help=f"topic (mặc định {TOPIC_BOARD})")
    args = parser.parse_args()

    if args.clear:
        payload = b""
        print(f"Xóa bảng tin: gửi payload rỗng (retained) lên '{args.topic}'")
    else:
        board = sample_board(world=args.world, x=args.x, y=args.y, z=args.z)
        payload = json.dumps(board, ensure_ascii=False, allow_nan=False).encode("utf-8")
        print(json.dumps(board, ensure_ascii=False, indent=2))
    if args.dry_run:
        return
    ok = publish_retained(payload, topic=args.topic)
    print(f"[{'OK ' if ok else 'LỖI'}] {args.topic} (qos={QOS}, retain=True), {len(payload)} byte")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()

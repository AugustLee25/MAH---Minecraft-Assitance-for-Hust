#!/usr/bin/env python3
# File: python-worker/halloffame_worker.py
"""
Worker "Con đường danh dự" (Hall of Fame) theo mô hình Request-Reply qua MQTT (lệnh /vinhdanh của MyMqttPlugin).

    Plugin ──publish──► minecraft/hust/v1/halloffame/req            {reqId, playerUuid, mssv, serverId}
                         │
              Worker: tải ảnh đại diện → cắt vuông → 128x128 → dither Floyd-Steinberg
                      sang bảng màu bản đồ Minecraft → 16.384 byte chỉ số màu → Base64
                         │
    Plugin ◄──publish── minecraft/hust/v1/halloffame/res/{serverId} {reqId, success, data, errorMessage}

Cách chạy (Mosquitto phải đang chạy):
    pip install -r requirements.txt
    python halloffame_worker.py                      # broker mặc định 127.0.0.1:1883
    python halloffame_worker.py --lookup 20235686    # thử 1 mã số sinh viên, lưu ảnh xem trước, không cần MQTT

Tên và thành tích lấy từ halloffame_students.json (cùng thư mục, tùy chọn): API toolhub chỉ trả ảnh.
Plugin chờ 15 giây, nên mỗi request ở đây có ngân sách REQUEST_BUDGET_SEC ngắn hơn.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import logging
import re
import sys
import threading
import time
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt
import requests
import urllib3
from PIL import Image

# Tránh lỗi Unicode khi in tiếng Việt ra console Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# --- MQTT ---
BROKER_HOST = "127.0.0.1"
BROKER_PORT = 1883
TOPIC_REQUEST = "minecraft/hust/v1/halloffame/req"
TOPIC_RESPONSE_PREFIX = "minecraft/hust/v1/halloffame/res/"
QOS = 1
KEEPALIVE_SEC = 30

# --- API ảnh đại diện ---
AVATAR_URL = "https://api.toolhub.app/hust/anhdaidien"      # ?mssv=<mssv>; header ghi image/png nhưng trả JPEG
REQUEST_BUDGET_SEC = 12.0             # plugin chờ 15 giây; chừa thời gian cho MQTT và xử lý ảnh
HTTP_TIMEOUT = (5.0, 8.0)             # trần (kết nối, chờ header) giây; body đọc theo hạn còn lại
HTTP_MAX_BYTES = 8 * 1024 * 1024
HTTP_USER_AGENT = "HustVirtualCampus-HallOfFameWorker/1.0"

# --- Xử lý ảnh ---
MAP_SIZE = 128                        # bản đồ Minecraft luôn là 128x128 pixel
MAP_BYTES = MAP_SIZE * MAP_SIZE       # 16.384 chỉ số màu -> Base64 dài 21.848 ký tự
FACE_TOP_RATIO = 0.10                 # ảnh chân dung (399x599): cắt vuông lệch lên trên cho vừa khuôn mặt
WORKER_THREADS = 2
STUDENTS_FILE = Path(__file__).resolve().with_name("halloffame_students.json")

MAX_NAME_LENGTH = 64                  # tên và thành tích đi vào NBT của vật phẩm, phải ngắn
MAX_ACHIEVEMENT_LENGTH = 128
MAX_ACHIEVEMENTS = 6
MAX_REQUEST_BYTES = 64 * 1024         # request hợp lệ chỉ vài trăm byte

MSSV_PATTERN = re.compile(r"^[A-Za-z0-9]{4,15}$")
SERVER_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")   # một cấp topic, không chứa / + #
SLOW_API_MESSAGE = "Máy chủ ảnh phản hồi quá chậm, hãy thử lại sau."

# Bảng màu bản đồ Minecraft, trích từ org.bukkit.map.MapPalette của paper-api 1.21.1 (đã đối chiếu 244/244 chỉ số):
# 61 màu cơ bản (id 1..61), mỗi màu 4 độ sáng -> chỉ số 4..247. Chỉ số 0..3 là trong suốt nên KHÔNG dùng.
BASE_COLORS: tuple[tuple[int, int, int], ...] = (
    (127, 178,  56), (247, 233, 163), (199, 199, 199), (255,   0,   0),
    (160, 160, 255), (167, 167, 167), (  0, 124,   0), (255, 255, 255),
    (164, 168, 184), (151, 109,  77), (112, 112, 112), ( 64,  64, 255),
    (143, 119,  72), (255, 252, 245), (216, 127,  51), (178,  76, 216),
    (102, 153, 216), (229, 229,  51), (127, 204,  25), (242, 127, 165),
    ( 76,  76,  76), (153, 153, 153), ( 76, 127, 153), (127,  63, 178),
    ( 51,  76, 178), (102,  76,  51), (102, 127,  51), (153,  51,  51),
    ( 25,  25,  25), (250, 238,  77), ( 92, 219, 213), ( 74, 128, 255),
    (  0, 217,  58), (129,  86,  49), (112,   2,   0), (209, 177, 161),
    (159,  82,  36), (149,  87, 108), (112, 108, 138), (186, 133,  36),
    (103, 117,  53), (160,  77,  78), ( 57,  41,  35), (135, 107,  98),
    ( 87,  92,  92), (122,  73,  88), ( 76,  62,  92), ( 76,  50,  35),
    ( 76,  82,  42), (142,  60,  46), ( 37,  22,  16), (189,  48,  49),
    (148,  63,  97), ( 92,  25,  29), ( 22, 126, 134), ( 58, 142, 140),
    ( 86,  44,  62), ( 20, 180, 133), (100, 100, 100), (216, 175, 147),
    (127, 167, 150),
)
SHADE_MULTIPLIERS = (180, 220, 255, 135)   # màu hiển thị = màu cơ bản * hệ số // 255

log = logging.getLogger("halloffame_worker")


class ApiError(Exception):
    """Lỗi khi lấy ảnh đại diện; thông điệp dùng được để hiển thị cho người chơi."""


# ======================================================================
# Bảng màu & xử lý ảnh (hàm thuần, dễ kiểm thử)
# ======================================================================

def build_map_palette() -> tuple[list[tuple[int, int, int]], list[int]]:
    """(danh sách RGB, danh sách chỉ số màu bản đồ tương ứng) cho 244 màu dùng được (chỉ số 4..247)."""
    colors: list[tuple[int, int, int]] = []
    indexes: list[int] = []
    for base_id, (red, green, blue) in enumerate(BASE_COLORS, start=1):
        for shade, multiplier in enumerate(SHADE_MULTIPLIERS):
            colors.append((red * multiplier // 255, green * multiplier // 255, blue * multiplier // 255))
            indexes.append(base_id * 4 + shade)
    return colors, indexes


MAP_COLORS, MAP_INDEXES = build_map_palette()


def build_palette_image() -> Image.Image:
    """Ảnh 'P' 256 ô cho Image.quantize(); các ô thừa lặp lại màu cuối để Pillow không chọn màu đen lạ."""
    flat: list[int] = []
    for red, green, blue in MAP_COLORS:
        flat += [red, green, blue]
    flat += list(MAP_COLORS[-1]) * (256 - len(MAP_COLORS))
    palette_image = Image.new("P", (1, 1))
    palette_image.putpalette(flat)
    return palette_image


PALETTE_IMAGE = build_palette_image()
# Chỉ số Pillow -> chỉ số màu bản đồ (các ô thừa trỏ về màu cuối)
PALETTE_TO_MAP = MAP_INDEXES + [MAP_INDEXES[-1]] * (256 - len(MAP_INDEXES))


def crop_square(image: Image.Image, top_ratio: float = FACE_TOP_RATIO) -> Image.Image:
    """Cắt phần vuông lớn nhất; ảnh chân dung thì lấy lệch lên trên để không cắt mất khuôn mặt."""
    width, height = image.size
    if width == height:
        return image
    if height > width:
        top = int((height - width) * top_ratio)
        return image.crop((0, top, width, top + width))
    left = (width - height) // 2
    return image.crop((left, 0, left + height, height))


def to_map_bytes(image: Image.Image, dither: bool = True) -> bytes:
    """Ảnh bất kỳ -> 16.384 byte chỉ số màu bản đồ (đã cắt vuông, resize 128x128, dither Floyd-Steinberg)."""
    square = crop_square(image.convert("RGB")).resize((MAP_SIZE, MAP_SIZE), Image.LANCZOS)
    mode = Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE
    quantized = square.quantize(palette=PALETTE_IMAGE, dither=mode)
    return bytes(PALETTE_TO_MAP[value] for value in quantized.tobytes())


def preview_image(map_bytes: bytes) -> Image.Image:
    """Dựng lại ảnh từ chỉ số màu để xem trước bằng mắt đúng như trong game."""
    lookup = {index: color for index, color in zip(MAP_INDEXES, MAP_COLORS)}
    preview = Image.new("RGB", (MAP_SIZE, MAP_SIZE))
    preview.putdata([lookup.get(value, (0, 0, 0)) for value in map_bytes])
    return preview


def clean_text(value: Any) -> str:
    """None -> ""; dựng sẵn dấu (NFC), gộp mọi khoảng trắng."""
    if value is None:
        return ""
    return " ".join(unicodedata.normalize("NFC", str(value)).split())


# ======================================================================
# Danh sách sinh viên được vinh danh (tên, thành tích) - API chỉ có ảnh
# ======================================================================

class StudentDirectory:
    """Đọc halloffame_students.json; file không có hoặc hỏng thì vẫn chạy, chỉ thiếu tên/thành tích."""

    def __init__(self, path: Path = STUDENTS_FILE) -> None:
        self.path = path
        self._students: dict[str, dict[str, Any]] = {}
        self._mtime = 0.0
        self.reload()

    def reload(self) -> None:
        try:
            raw = self.path.read_bytes()
            self._mtime = self.path.stat().st_mtime
        except OSError:
            if self._students:
                log.warning("Không đọc được %s, giữ danh sách đang có", self.path.name)
            else:
                log.info("Chưa có %s: chỉ hiện mã số sinh viên, không có tên/thành tích", self.path.name)
            return
        students: dict[str, dict[str, Any]] = {}
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("file phải là JSON object {mssv: {...}}")
            for mssv, info in data.items():
                key = clean_text(mssv).upper()
                if not key:
                    continue
                info = info if isinstance(info, dict) else {"name": info}
                achievements = info.get("achievements") or []
                if isinstance(achievements, str):
                    achievements = [achievements]
                if not isinstance(achievements, (list, tuple)):
                    achievements = []          # ví dụ gõ nhầm "achievements": 5
                students[key] = {
                    "name": clean_text(info.get("name"))[:MAX_NAME_LENGTH],
                    "achievements": [clean_text(line)[:MAX_ACHIEVEMENT_LENGTH] for line in achievements
                                     if clean_text(line)][:MAX_ACHIEVEMENTS],
                }
        except (ValueError, TypeError, RecursionError) as exc:
            log.error("%s không hợp lệ (%s) -> bỏ qua", self.path.name, exc)
            return
        self._students = students
        log.info("Đã nạp %d sinh viên từ %s", len(students), self.path.name)

    def get(self, mssv: str) -> dict[str, Any]:
        """Tự nạp lại khi file đổi, để sửa danh sách không cần khởi động lại worker."""
        try:
            if self.path.stat().st_mtime != self._mtime:
                self.reload()
        except OSError:
            pass
        return self._students.get(mssv.upper(), {"name": "", "achievements": []})


# ======================================================================
# Gọi API ảnh
# ======================================================================

class AvatarFetcher:
    def __init__(self) -> None:
        self._local = threading.local()   # requests.Session không đảm bảo thread-safe

    def _session(self) -> requests.Session:
        session = getattr(self._local, "session", None)
        if session is None:
            session = requests.Session()
            session.headers.update({"User-Agent": HTTP_USER_AGENT, "Accept": "image/*"})
            self._local.session = session
        return session

    def fetch(self, mssv: str, deadline: float) -> bytes:
        remaining = deadline - time.monotonic()
        if remaining < 1.0:
            raise ApiError("Worker đang quá tải, hãy thử lại sau.")
        connect_timeout = min(HTTP_TIMEOUT[0], remaining / 2)
        header_timeout = max(0.1, min(HTTP_TIMEOUT[1], remaining - connect_timeout))
        try:
            with self._session().get(AVATAR_URL, params={"mssv": mssv},
                                     timeout=(connect_timeout, header_timeout), stream=True) as response:
                if response.status_code == 404:
                    raise ApiError(f"Không tìm thấy ảnh của mã số sinh viên {mssv}.")
                if response.status_code != 200:
                    raise ApiError(f"Máy chủ ảnh báo lỗi (HTTP {response.status_code}).")
                return _read_limited(response, deadline, HTTP_TIMEOUT[1])
        except requests.Timeout as exc:
            raise ApiError(SLOW_API_MESSAGE) from exc
        except requests.RequestException as exc:
            raise ApiError("Không kết nối được máy chủ ảnh, hãy thử lại sau.") from exc


def _read_limited(response: requests.Response, deadline: float, read_timeout: float) -> bytes:
    """Đọc body với hạn TỔNG: timeout của requests chỉ áp cho từng lần đọc socket."""
    raw = response.raw
    body = bytearray()
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ApiError(SLOW_API_MESSAGE)
            sock = getattr(getattr(raw, "connection", None), "sock", None)
            if sock is not None:
                sock.settimeout(min(read_timeout, remaining))
            read1 = getattr(raw, "read1", None)          # read1() chỉ có từ urllib3 2.0
            chunk = read1(64 * 1024, decode_content=True) if read1 else raw.read(64 * 1024, decode_content=True)
            if not chunk:
                return bytes(body)
            body.extend(chunk)
            if len(body) > HTTP_MAX_BYTES:
                raise ApiError("Ảnh quá lớn.")
    except (urllib3.exceptions.TimeoutError, TimeoutError) as exc:
        raise ApiError(SLOW_API_MESSAGE) from exc
    except (urllib3.exceptions.HTTPError, OSError) as exc:
        raise ApiError("Kết nối tới máy chủ ảnh bị ngắt giữa chừng.") from exc


# ======================================================================
# Xử lý request (không phụ thuộc MQTT, dùng chung cho worker và --lookup)
# ======================================================================

def build_response(req_id: str, *, data: dict[str, Any] | None = None, error: str = "") -> dict[str, Any]:
    """HallOfFameResponse đúng schema của plugin (Models.HallOfFameResponse)."""
    return {
        "reqId": req_id,
        "success": data is not None,
        "data": data,
        "errorMessage": "" if data is not None else error,
    }


def answer_request(req_id: str, mssv: Any, fetcher: AvatarFetcher, students: StudentDirectory,
                   deadline: float | None = None, dither: bool = True) -> dict[str, Any]:
    """Tra một mã số sinh viên và đóng gói HallOfFameResponse. Không bao giờ ném exception."""
    mssv = clean_text(mssv).upper()
    if not MSSV_PATTERN.match(mssv):
        return build_response(req_id, error="Mã số sinh viên chỉ gồm chữ và số, dài 4-15 ký tự.")
    deadline = time.monotonic() + REQUEST_BUDGET_SEC if deadline is None else deadline
    try:
        raw = fetcher.fetch(mssv, deadline)
        with Image.open(io.BytesIO(raw)) as image:
            map_bytes = to_map_bytes(image, dither=dither)
    except ApiError as exc:
        log.warning("reqId=%s mssv=%s: %s (%s)", req_id, mssv, exc, exc.__cause__ or "")
        return build_response(req_id, error=str(exc))
    except Exception:
        log.exception("reqId=%s: lỗi không mong đợi khi xử lý ảnh của %s", req_id, mssv)
        return build_response(req_id, error="Worker gặp lỗi khi xử lý ảnh, hãy thử lại sau.")

    student = students.get(mssv)
    return build_response(req_id, data={
        "studentId": mssv,
        "name": student["name"],
        "achievements": student["achievements"],
        "imageBase64": base64.b64encode(map_bytes).decode("ascii"),
    })


def handle_request(payload: bytes, fetcher: AvatarFetcher, students: StudentDirectory,
                   deadline: float | None = None) -> tuple[str, dict[str, Any]] | None:
    """
    Payload của minecraft/hust/v1/halloffame/req -> (topic phản hồi, HallOfFameResponse).
    None nếu request hỏng tới mức không biết trả lời về đâu (thiếu reqId/serverId).
    """
    try:
        request = json.loads(payload.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        log.warning("Request không phải JSON hợp lệ (%s): %r", exc, payload[:200])
        return None
    if not isinstance(request, dict):
        log.warning("Request phải là JSON object: %r", payload[:200])
        return None

    req_id = clean_text(request.get("reqId"))
    server_id = clean_text(request.get("serverId"))
    if not req_id or not SERVER_ID_PATTERN.match(server_id):
        log.warning("Request thiếu 'reqId' hoặc 'serverId' không hợp lệ -> bỏ qua: %r", payload[:200])
        return None
    return TOPIC_RESPONSE_PREFIX + server_id, answer_request(req_id, request.get("mssv"), fetcher, students, deadline)


# ======================================================================
# Worker MQTT
# ======================================================================

class HallOfFameWorker:
    def __init__(self, client: mqtt.Client, fetcher: AvatarFetcher, students: StudentDirectory) -> None:
        self._client = client
        self._fetcher = fetcher
        self._students = students
        self._executor = ThreadPoolExecutor(max_workers=WORKER_THREADS, thread_name_prefix="halloffame")
        self._stopping = threading.Event()

    # --- callback của paho (thread mạng): chỉ nhận rồi giao cho thread pool ---

    def on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        if getattr(reason_code, "is_failure", reason_code != 0):
            log.error("Broker từ chối kết nối: %s", reason_code)
            return
        log.info("Đã kết nối broker, subscribe '%s'", TOPIC_REQUEST)
        client.subscribe(TOPIC_REQUEST, qos=QOS)      # subscribe lại sau mỗi lần kết nối lại

    def on_connect_fail(self, client, userdata) -> None:
        log.warning("Chưa kết nối được broker, đang thử lại...")

    def on_disconnect(self, client, userdata, *args) -> None:
        if self._stopping.is_set():
            return
        reason = args[1] if len(args) >= 2 else (args[0] if args else "?")
        log.warning("Mất kết nối broker (%s), đang tự kết nối lại...", reason)

    def on_message(self, client, userdata, message) -> None:
        if message.retain:
            log.warning("Bỏ qua request retained trên '%s' (request phải publish với retain=false)", message.topic)
            return
        if len(message.payload) > MAX_REQUEST_BYTES:
            log.warning("Bỏ qua request %d byte trên '%s' (tối đa %d)", len(message.payload), message.topic,
                        MAX_REQUEST_BYTES)
            return
        try:
            self._executor.submit(self._process, bytes(message.payload), time.monotonic())
        except RuntimeError:
            pass   # executor đã tắt vì worker đang dừng

    def shutdown(self) -> None:
        self._stopping.set()
        self._executor.shutdown(wait=True, cancel_futures=True)

    # --- thread pool ---

    def _process(self, payload: bytes, received_at: float) -> None:
        try:
            if self._stopping.is_set():
                return
            result = handle_request(payload, self._fetcher, self._students, received_at + REQUEST_BUDGET_SEC)
            if result is None or self._stopping.is_set():
                return
            topic, response = result
            info = self._client.publish(topic, json.dumps(response, ensure_ascii=False), qos=QOS, retain=False)

            elapsed_ms = (time.monotonic() - received_at) * 1000
            data = response["data"]
            outcome = (f"{data['studentId']} ({len(data['imageBase64'])} ký tự Base64)"
                       if data else f"LỖI: {response['errorMessage']}")
            status = "" if info.rc == mqtt.MQTT_ERR_SUCCESS else f" [publish rc={info.rc}]"
            log.info("reqId=%s -> %s | %.0f ms -> %s%s", response["reqId"], outcome, elapsed_ms, topic, status)
        except Exception:
            log.exception("Lỗi không mong đợi khi xử lý request: %r", payload[:200])


# ======================================================================
# Khởi chạy
# ======================================================================

def create_client(client_id: str) -> mqtt.Client:
    if hasattr(mqtt, "CallbackAPIVersion"):          # paho-mqtt 2.x
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, clean_session=True)
    return mqtt.Client(client_id=client_id, clean_session=True)   # paho-mqtt 1.x


def run_worker(host: str, port: int, username: str, password: str) -> None:
    client = create_client(f"vc-halloffame-worker-{uuid.uuid4().hex[:8]}")
    worker = HallOfFameWorker(client, AvatarFetcher(), StudentDirectory())
    client.on_connect = worker.on_connect
    client.on_connect_fail = worker.on_connect_fail
    client.on_disconnect = worker.on_disconnect
    client.on_message = worker.on_message
    if username:
        client.username_pw_set(username, password or None)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    log.info("Hall of Fame worker khởi động -> broker %s:%d (Ctrl+C để dừng)", host, port)
    client.connect_async(host, port, keepalive=KEEPALIVE_SEC)
    try:
        client.loop_forever(retry_first_connection=True)   # tự thử lại nếu broker chưa chạy
    except KeyboardInterrupt:
        log.info("Đang dừng worker (chờ request đang xử lý, tối đa %.0f giây)...", REQUEST_BUDGET_SEC)
    finally:
        worker.shutdown()
        client.disconnect()
        log.info("Đã dừng.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Worker Hall of Fame: ảnh sinh viên -> bản đồ Minecraft qua MQTT.")
    parser.add_argument("--host", default=BROKER_HOST, help=f"địa chỉ broker (mặc định {BROKER_HOST})")
    parser.add_argument("--port", type=int, default=BROKER_PORT, help=f"cổng broker (mặc định {BROKER_PORT})")
    parser.add_argument("--username", default="", help="tài khoản MQTT (nếu broker tắt allow_anonymous)")
    parser.add_argument("--password", default="", help="mật khẩu MQTT")
    parser.add_argument("--lookup", metavar="MSSV", help="thử một mã số sinh viên, in JSON và lưu ảnh xem trước")
    parser.add_argument("--preview", metavar="FILE", default="halloffame_preview.png",
                        help="tên file ảnh xem trước cho --lookup (mặc định halloffame_preview.png)")
    parser.add_argument("--no-dither", action="store_true", help="tắt Floyd-Steinberg (để so sánh trong báo cáo)")
    parser.add_argument("--debug", action="store_true", help="in thêm log chi tiết")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="[%(asctime)s] [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    if not args.debug:
        logging.getLogger("urllib3").setLevel(logging.WARNING)

    if args.lookup is not None:
        response = answer_request("cli-test", args.lookup, AvatarFetcher(), StudentDirectory(),
                                  dither=not args.no_dither)
        data = response["data"]
        if data:
            map_bytes = base64.b64decode(data["imageBase64"])
            preview_image(map_bytes).resize((512, 512), Image.NEAREST).save(args.preview)
            log.info("Đã lưu ảnh xem trước (phóng to 4 lần): %s", args.preview)
            data = {**data, "imageBase64": f"<{len(data['imageBase64'])} ký tự>"}
        print(json.dumps({**response, "data": data}, ensure_ascii=False, indent=2))
        return

    run_worker(args.host, args.port, args.username, args.password)


if __name__ == "__main__":
    main()

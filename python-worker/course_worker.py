#!/usr/bin/env python3
# File: python-worker/course_worker.py
"""
Worker tra cứu học phần HUST theo mô hình Request-Reply qua MQTT (phục vụ lệnh /hocphan của MyMqttPlugin).

    Plugin ──publish──► minecraft/hust/v1/course/req              {reqId, playerUuid, query, serverId}
                         │
                   Worker gọi API toolhub (có cache) → chọn kết quả → chuẩn hóa, rút gọn
                         │
    Plugin ◄──publish── minecraft/hust/v1/course/res/{serverId}   {reqId, success, data, errorMessage}

Cách chạy (Mosquitto phải đang chạy):
    pip install -r requirements.txt
    python course_worker.py                      # broker mặc định 127.0.0.1:1883
    python course_worker.py --lookup IT3100      # chỉ thử gọi API và in JSON phản hồi, không cần MQTT

Plugin chỉ chờ 10 giây. Mỗi request có ngân sách REQUEST_BUDGET_SEC tính từ lúc worker nhận: hết ngân sách
thì trả lỗi "quá chậm/đang bận" để người chơi nhận thông báo đúng thay vì timeout chung chung.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import sys
import threading
import time
import unicodedata
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import quote

import paho.mqtt.client as mqtt
import requests
import urllib3

# Tránh lỗi Unicode khi in tiếng Việt ra console Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# --- Cấu hình MQTT ---
BROKER_HOST = "127.0.0.1"
BROKER_PORT = 1883
TOPIC_REQUEST = "minecraft/hust/v1/course/req"
TOPIC_RESPONSE_PREFIX = "minecraft/hust/v1/course/res/"
QOS = 1
KEEPALIVE_SEC = 30

# --- Cấu hình API ---
API_URL = "https://api.toolhub.app/hust/HocPhan"
TREE_URL = "https://api.toolhub.app/hust/hocphan/{code}?type=svg"   # sơ đồ học phần điều kiện
REQUEST_BUDGET_SEC = 8.0              # plugin chờ 10 giây; chừa 2 giây cho MQTT và độ lệch đồng hồ
HTTP_TIMEOUT = (2.5, 5.0)             # trần (kết nối, chờ header) giây; body đọc theo hạn còn lại của ngân sách
HTTP_MAX_BYTES = 10 * 1024 * 1024     # API không phân trang: "an" trả về ~2.4 MB, toàn bộ CSDL ~6 MB
HTTP_USER_AGENT = "HustVirtualCampus-CourseWorker/1.0"

# --- Xử lý dữ liệu ---
MAX_TEXT_LENGTH = 150                 # trường chữ dài (Mục tiêu, Nội dung...) bị rút gọn, tính cả "..."
MIN_QUERY_LENGTH = 2
MAX_QUERY_LENGTH = 64
MAX_OTHER_MATCHES = 10
CACHE_TTL_SEC = 10 * 60
CACHE_MAX_ENTRIES = 512
WORKER_THREADS = 4

SERVER_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")   # một cấp topic, không chứa / + #
BULLET_PATTERN = re.compile(r"(?m)^[ \t]*[*•][ \t]+")          # gạch đầu dòng "* " trong Mục tiêu/Nội dung
# BOM (U+FEFF) và các ký tự vô hình hay dính khi dán: zero-width space/joiner, word joiner, soft hyphen
INVISIBLE_PATTERN = re.compile("[%s]" % "".join(map(chr, (0xFEFF, 0x200B, 0x200C, 0x200D, 0x2060, 0x00AD))))

# Tên cột của API (sau khi đã bỏ BOM) -> tên trường trong "data" gửi cho plugin
COL_CODE = "Mã học phần"
COL_NAME = "Tên học phần"
FIELD_MAP = {
    "Mã học phần": "code",
    "Tên học phần": "name",
    "Tên tiếng anh": "englishName",
    "Số tín chỉ": "credits",
    "TC học phí": "tuitionCredits",
    "Thời lượng": "duration",
    "Viện Quản lý": "department",
    "Học phần điều kiện": "prerequisites",
    "Trọng số": "weight",
    "Mục tiêu": "objectives",
    "Nội dung": "content",
}
NUMBER_FIELDS = {"credits", "tuitionCredits", "weight"}

SLOW_API_MESSAGE = "Máy chủ dữ liệu học phần phản hồi quá chậm, hãy thử lại sau."

log = logging.getLogger("course_worker")


class ApiError(Exception):
    """Lỗi khi gọi API học phần; thông điệp dùng được để hiển thị cho người chơi."""


# ======================================================================
# Chuẩn hóa dữ liệu (hàm thuần, dễ kiểm thử)
# ======================================================================

def strip_bom(text: str) -> str:
    """Bỏ BOM ở bất kỳ vị trí nào (cùng các ký tự vô hình khác) và khoảng trắng hai đầu: "\\ufeffSTT" -> "STT"."""
    return INVISIBLE_PATTERN.sub("", text).strip()


def normalize_keys(value: Any) -> Any:
    """Chuẩn hóa đệ quy tên khóa của dict (bỏ BOM), giữ nguyên giá trị."""
    if isinstance(value, dict):
        return {strip_bom(str(key)): normalize_keys(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize_keys(item) for item in value]
    return value


def clean_text(value: Any) -> str:
    """
    None -> ""; bỏ ký tự vô hình; dựng sẵn dấu tiếng Việt (NFC: API so khớp theo từng code point, bộ gõ
    "Unicode tổ hợp" gửi dạng NFD); gộp mọi khoảng trắng/xuống dòng (\\r\\n trong Nội dung) thành một dấu cách.
    """
    if value is None:
        return ""
    return " ".join(unicodedata.normalize("NFC", strip_bom(str(value))).split())


def shorten(text: Any, limit: int = MAX_TEXT_LENGTH) -> str:
    """Rút gọn còn tối đa `limit` ký tự (tính cả "..."), ưu tiên cắt ở ranh giới từ."""
    if text is None:
        return ""
    text = clean_text(BULLET_PATTERN.sub(" ", str(text)))   # "* Sinh viên ...\r\n  * ..." -> câu liền mạch
    if len(text) <= limit:
        return text
    cut = text[: limit - 3]
    space = cut.rfind(" ")
    if space >= limit * 2 // 3:          # chỉ lùi về dấu cách nếu không mất quá nhiều chữ
        cut = cut[:space]
    return cut.rstrip(" ,.;:-") + "..."


def course_key(value: Any) -> str:
    """Khóa so sánh mã học phần/chuỗi tìm kiếm, không phân biệt hoa thường."""
    return clean_text(value).casefold()


def to_number(value: Any) -> int | float | None:
    """Số từ API (có thể là chuỗi); 3.0 -> 3 để plugin hiển thị gọn. NaN/vô cực -> None (JSON không hỗ trợ)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = value
    else:
        try:
            number = float(clean_text(value).replace(",", "."))
        except ValueError:
            return None
    if isinstance(number, float):
        if not math.isfinite(number):
            return None
        if number.is_integer():
            return int(number)
    return number


def extract_rows(payload: Any) -> list[dict[str, Any]]:
    """API trả về [{row: {...}, index, columns}] -> danh sách row đã bỏ BOM ở tên cột."""
    if isinstance(payload, dict):                 # phòng khi API bọc thêm một lớp
        payload = payload.get("data") or payload.get("rows") or []
    if not isinstance(payload, list):
        raise ApiError("Dữ liệu học phần trả về không đúng định dạng.")
    rows = []
    for item in normalize_keys(payload):
        if isinstance(item, dict) and isinstance(item.get("row"), dict):
            rows.append(item["row"])
        elif isinstance(item, dict) and COL_CODE in item:
            rows.append(item)
    return rows


def pick_course(rows: list[dict[str, Any]], query: str) -> tuple[dict[str, Any], bool]:
    """Ưu tiên kết quả có mã học phần trùng khớp CHÍNH XÁC (không phân biệt hoa thường), nếu không lấy kết quả đầu."""
    wanted = course_key(query)
    for row in rows:
        if course_key(row.get(COL_CODE)) == wanted:
            return row, True
    return rows[0], False


def build_course_data(row: dict[str, Any], rows: list[dict[str, Any]], query: str,
                      exact: bool, total: int) -> dict[str, Any]:
    """
    Ánh xạ một row của API sang "data" gửi cho plugin (tên trường ổn định, chữ đã rút gọn).
    Không chứa trường "query" vì kết quả này được cache dùng chung cho nhiều người hỏi.
    """
    data: dict[str, Any] = {}
    for column, field in FIELD_MAP.items():
        value = row.get(column)
        data[field] = to_number(value) if field in NUMBER_FIELDS else shorten(value)   # chữ luôn <= 150 ký tự
    code = data["code"]
    data["treeUrl"] = TREE_URL.format(code=quote(code, safe="")) if code else ""
    wanted = course_key(query)
    data["exactMatch"] = exact
    data["totalMatches"] = total
    # Số học phần có tên trùng đúng chuỗi tìm kiếm ("Giải tích I" có 12 học phần cùng tên)
    data["nameMatches"] = sum(1 for other in rows if course_key(other.get(COL_NAME)) == wanted)

    # Các học phần khác cũng khớp: API tìm trên mọi cột nên có cả học phần chỉ nhắc tới mã này ở phần
    # điều kiện. Đưa lên trước: mã chứa chuỗi tìm kiếm (IT3100 -> BIT3100, IT3100E), rồi học phần cùng tên.
    candidates: list[tuple[bool, bool, str]] = []
    seen = {course_key(code)}
    for other in rows:
        other_code = clean_text(other.get(COL_CODE))
        key = course_key(other_code)
        if other_code and key not in seen:
            seen.add(key)
            candidates.append((wanted not in key, course_key(other.get(COL_NAME)) != wanted, other_code))
    candidates.sort(key=lambda item: item[:2])   # sort ổn định: cùng nhóm thì giữ thứ tự của API
    data["otherMatches"] = [other_code for _, _, other_code in candidates[:MAX_OTHER_MATCHES]]
    return data


def build_response(req_id: str, *, data: dict[str, Any] | None = None, error: str = "") -> dict[str, Any]:
    """CourseResponse đúng schema của plugin (Models.CourseResponse)."""
    return {
        "reqId": req_id,
        "success": data is not None,
        "data": data,
        "errorMessage": "" if data is not None else error,
    }


# ======================================================================
# Gọi API (có cache)
# ======================================================================

class TtlCache:
    """Cache LRU có hạn dùng, an toàn giữa nhiều thread."""

    def __init__(self, ttl_sec: float, max_entries: int) -> None:
        self._ttl = ttl_sec
        self._max = max_entries
        self._items: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str) -> Any | None:
        with self._lock:
            entry = self._items.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if expires_at < time.monotonic():
                del self._items[key]
                return None
            self._items.move_to_end(key)
            return value

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            self._items[key] = (time.monotonic() + self._ttl, value)
            self._items.move_to_end(key)
            while len(self._items) > self._max:
                self._items.popitem(last=False)


class CourseLookup:
    """Tra cứu một chuỗi. Chỉ cache kết quả đã xử lý (vài KB), không cache dữ liệu thô (tới vài MB)."""

    def __init__(self) -> None:
        self._cache = TtlCache(CACHE_TTL_SEC, CACHE_MAX_ENTRIES)
        self._local = threading.local()   # requests.Session không đảm bảo thread-safe -> mỗi thread một session

    def _session(self) -> requests.Session:
        session = getattr(self._local, "session", None)
        if session is None:
            session = requests.Session()
            session.headers.update({"User-Agent": HTTP_USER_AGENT, "Accept": "application/json"})
            self._local.session = session
        return session

    def lookup(self, query: str, deadline: float | None = None) -> tuple[dict[str, Any] | None, str, bool]:
        """
        Trả về (data, errorMessage, từ_cache); data = None nghĩa là không tìm thấy.
        `deadline` (time.monotonic) giới hạn thời gian gọi API. Lỗi mạng/API ném ApiError và không được cache.
        """
        key = course_key(query)
        cached = self._cache.get(key)
        from_cache = cached is not None
        if not from_cache:
            rows, total = self._search(query, deadline)
            if rows:
                row, exact = pick_course(rows, query)
                cached = (build_course_data(row, rows, query, exact, total),)
            else:
                cached = (None,)
            self._cache.put(key, cached)

        # Phần phụ thuộc người hỏi (chuỗi họ gõ) được ghép sau, không nằm trong cache
        data = cached[0]
        if data is None:
            return None, f'Không tìm thấy học phần nào khớp với "{query}".', from_cache
        return {**data, "query": query}, "", from_cache

    def _search(self, query: str, deadline: float | None) -> tuple[list[dict[str, Any]], int]:
        deadline = time.monotonic() + REQUEST_BUDGET_SEC if deadline is None else deadline
        remaining = deadline - time.monotonic()
        if remaining < 1.0:
            # Request đã chờ quá lâu trong hàng đợi (API đang chậm): plugin sắp hết giờ chờ
            raise ApiError("Worker tra cứu đang quá tải, hãy thử lại sau.")
        # Chia ngân sách cho 2 pha trước khi có header: kết nối + chờ header luôn nằm trong `remaining`
        connect_timeout = min(HTTP_TIMEOUT[0], remaining / 2)
        header_timeout = max(0.1, min(HTTP_TIMEOUT[1], remaining - connect_timeout))
        try:
            with self._session().get(API_URL, params={"search": query}, timeout=(connect_timeout, header_timeout),
                                     stream=True) as response:
                if response.status_code != 200:
                    raise ApiError(f"Máy chủ dữ liệu học phần báo lỗi (HTTP {response.status_code}).")
                body = _read_body(response, deadline)
                total_header = response.headers.get("X-Total-Matches", "")
        except requests.Timeout as exc:
            raise ApiError(SLOW_API_MESSAGE) from exc
        except requests.RequestException as exc:
            raise ApiError("Không kết nối được máy chủ dữ liệu học phần, hãy thử lại sau.") from exc

        try:
            payload = json.loads(body.decode("utf-8-sig"))   # utf-8-sig: bỏ luôn BOM đầu body (nếu có)
        except (UnicodeDecodeError, ValueError, RecursionError) as exc:
            raise ApiError("Dữ liệu học phần trả về không đọc được.") from exc

        rows = extract_rows(payload)
        total = int(total_header) if total_header.strip().isdigit() else len(rows)
        return rows, total


def _read_body(response: requests.Response, deadline: float) -> bytes:
    """
    Đọc body nhưng không vượt quá `deadline`. timeout của requests chỉ áp cho TỪNG lần đọc socket và
    iter_content chỉ trả về khi gom đủ cả khối (body API thường < 64 KB), nên API gửi nhỏ giọt có thể
    kéo dài vô hạn. Ở đây trước mỗi lần đọc, timeout của socket được đặt lại bằng thời gian còn lại,
    và read1() trả về ngay khi có dữ liệu.
    """
    raw = response.raw                                        # urllib3.HTTPResponse (vì stream=True)
    body = bytearray()
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ApiError(SLOW_API_MESSAGE)
            sock = getattr(getattr(raw, "connection", None), "sock", None)   # None khi đã đọc xong
            if sock is not None:
                sock.settimeout(remaining)
            read1 = getattr(raw, "read1", None)          # read1() chỉ có từ urllib3 2.0
            chunk = read1(64 * 1024, decode_content=True) if read1 else raw.read(64 * 1024, decode_content=True)
            if not chunk:
                return bytes(body)
            body.extend(chunk)
            if len(body) > HTTP_MAX_BYTES:
                raise ApiError("Có quá nhiều kết quả, hãy nhập từ khóa cụ thể hơn.")
    except (urllib3.exceptions.TimeoutError, TimeoutError) as exc:
        # Header đã tới nên máy chủ vẫn liên lạc được: chỉ là quá chậm
        raise ApiError(SLOW_API_MESSAGE) from exc
    except (urllib3.exceptions.HTTPError, OSError) as exc:
        raise ApiError("Kết nối tới máy chủ dữ liệu học phần bị ngắt giữa chừng, hãy thử lại sau.") from exc


# ======================================================================
# Xử lý request (không phụ thuộc MQTT, dùng chung cho worker và --lookup)
# ======================================================================

def answer_query(req_id: str, query: Any, lookup: CourseLookup,
                 deadline: float | None = None) -> tuple[dict[str, Any], bool]:
    """Tra một chuỗi và đóng gói CourseResponse. Không bao giờ ném exception. Trả về (response, từ_cache)."""
    query = clean_text(query)
    if not MIN_QUERY_LENGTH <= len(query) <= MAX_QUERY_LENGTH:
        return build_response(
            req_id, error=f"Từ khóa phải dài từ {MIN_QUERY_LENGTH} đến {MAX_QUERY_LENGTH} ký tự."), False
    try:
        data, error, cached = lookup.lookup(query, deadline)
        return build_response(req_id, data=data, error=error), cached
    except ApiError as exc:
        log.warning("reqId=%s: %s (%s)", req_id, exc, exc.__cause__ or "")
        return build_response(req_id, error=str(exc)), False
    except Exception:
        log.exception("reqId=%s: lỗi không mong đợi khi tra cứu %r", req_id, query)
        return build_response(req_id, error="Worker gặp lỗi khi tra cứu, hãy thử lại sau."), False


def handle_request(payload: bytes, lookup: CourseLookup,
                   deadline: float | None = None) -> tuple[str, dict[str, Any], bool] | None:
    """
    Payload của minecraft/hust/v1/course/req -> (topic phản hồi, CourseResponse, từ_cache).
    Trả về None nếu request hỏng tới mức không biết trả lời về đâu (thiếu reqId/serverId).
    """
    try:
        request = json.loads(payload.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:   # JSONDecodeError là con của ValueError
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

    response, cached = answer_query(req_id, request.get("query"), lookup, deadline)
    return TOPIC_RESPONSE_PREFIX + server_id, response, cached


# ======================================================================
# Worker MQTT
# ======================================================================

class CourseWorker:
    def __init__(self, client: mqtt.Client, lookup: CourseLookup) -> None:
        self._client = client
        self._lookup = lookup
        self._executor = ThreadPoolExecutor(max_workers=WORKER_THREADS, thread_name_prefix="course")
        self._stopping = threading.Event()

    # --- callback của paho (thread mạng): chỉ nhận rồi giao cho thread pool, không gọi HTTP tại đây ---

    def on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        failed = getattr(reason_code, "is_failure", reason_code != 0)
        if failed:
            log.error("Broker từ chối kết nối: %s", reason_code)
            return
        log.info("Đã kết nối broker, subscribe '%s'", TOPIC_REQUEST)
        client.subscribe(TOPIC_REQUEST, qos=QOS)      # subscribe lại sau mỗi lần kết nối lại

    def on_connect_fail(self, client, userdata) -> None:
        log.warning("Chưa kết nối được broker, đang thử lại...")

    def on_disconnect(self, client, userdata, *args) -> None:
        if self._stopping.is_set():
            return
        # paho 2.x: (flags, reason_code, properties) | paho 1.x: (rc,)
        reason = args[1] if len(args) >= 2 else (args[0] if args else "?")
        log.warning("Mất kết nối broker (%s), đang tự kết nối lại...", reason)

    def on_message(self, client, userdata, message) -> None:
        if message.retain:
            log.warning("Bỏ qua request retained trên '%s' (request phải publish với retain=false)", message.topic)
            return
        try:
            self._executor.submit(self._process, bytes(message.payload), time.monotonic())
        except RuntimeError:
            pass   # executor đã tắt vì worker đang dừng

    def shutdown(self) -> None:
        """Bỏ các request còn trong hàng đợi và chờ request đang xử lý xong (tối đa ~REQUEST_BUDGET_SEC)."""
        self._stopping.set()
        self._executor.shutdown(wait=True, cancel_futures=True)

    # --- thread pool ---

    def _process(self, payload: bytes, received_at: float) -> None:
        # Future của executor nuốt mọi exception -> tự bắt và ghi log, không để lỗi biến mất
        try:
            if self._stopping.is_set():
                return
            result = handle_request(payload, self._lookup, received_at + REQUEST_BUDGET_SEC)
            if result is None or self._stopping.is_set():
                return
            topic, response, cached = result
            info = self._client.publish(topic, json.dumps(response, ensure_ascii=False), qos=QOS, retain=False)

            elapsed_ms = (time.monotonic() - received_at) * 1000   # tính cả thời gian chờ trong hàng đợi
            data = response["data"]
            outcome = (f"{data['code']} ({'khớp đúng mã' if data['exactMatch'] else 'kết quả đầu tiên'})"
                       if data else f"LỖI: {response['errorMessage']}")
            status = "" if info.rc == mqtt.MQTT_ERR_SUCCESS else f" [publish rc={info.rc}]"
            log.info("reqId=%s -> %s | %.0f ms%s -> %s%s",
                     response["reqId"], outcome, elapsed_ms, " (cache)" if cached else "", topic, status)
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
    client = create_client(f"vc-course-worker-{uuid.uuid4().hex[:8]}")
    worker = CourseWorker(client, CourseLookup())
    client.on_connect = worker.on_connect
    client.on_connect_fail = worker.on_connect_fail
    client.on_disconnect = worker.on_disconnect
    client.on_message = worker.on_message
    if username:
        client.username_pw_set(username, password or None)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    log.info("Course worker khởi động -> broker %s:%d (Ctrl+C để dừng)", host, port)
    client.connect_async(host, port, keepalive=KEEPALIVE_SEC)
    try:
        client.loop_forever(retry_first_connection=True)   # tự thử lại nếu broker chưa chạy
    except KeyboardInterrupt:
        log.info("Đang dừng worker (chờ các request đang xử lý, tối đa %.0f giây)...", REQUEST_BUDGET_SEC)
    finally:
        worker.shutdown()
        client.disconnect()
        log.info("Đã dừng.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Worker tra cứu học phần HUST qua MQTT (request/reply).")
    parser.add_argument("--host", default=BROKER_HOST, help=f"địa chỉ broker (mặc định {BROKER_HOST})")
    parser.add_argument("--port", type=int, default=BROKER_PORT, help=f"cổng broker (mặc định {BROKER_PORT})")
    parser.add_argument("--username", default="", help="tài khoản MQTT (nếu broker tắt allow_anonymous)")
    parser.add_argument("--password", default="", help="mật khẩu MQTT")
    parser.add_argument("--lookup", metavar="QUERY", help="chỉ tra thử một chuỗi và in JSON phản hồi, không dùng MQTT")
    parser.add_argument("--debug", action="store_true", help="in thêm log chi tiết")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="[%(asctime)s] [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")

    if args.lookup is not None:
        response, _ = answer_query("cli-test", args.lookup, CourseLookup())
        print(json.dumps(response, ensure_ascii=False, indent=2))
        return

    run_worker(args.host, args.port, args.username, args.password)


if __name__ == "__main__":
    main()

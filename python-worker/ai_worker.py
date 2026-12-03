#!/usr/bin/env python3
# File: python-worker/ai_worker.py
"""
Worker trợ lý ảo HUST (Google Gemini) theo mô hình Request-Reply qua MQTT (phục vụ lệnh /hoidap).

    Plugin ──publish──► minecraft/hust/v1/ai/req            {reqId, playerUuid, query, serverId}
                         │
                   Worker gọi Gemini với system prompt của trường → ép về 1 dòng, cắt ở trần 400 ký tự
                         │
    Plugin ◄──publish── minecraft/hust/v1/ai/res/{serverId} {reqId, success, data{answer}, errorMessage}

Cách chạy (Mosquitto/broker phải đang chạy):
    pip install -r requirements.txt
    set GEMINI_API_KEY=...                       # hoặc truyền --api-key
    python ai_worker.py                          # broker mặc định 127.0.0.1:1883
    python ai_worker.py --ask "Học phần IT3100 học những gì?"   # hỏi thử 1 câu, không cần MQTT
    python ai_worker.py --list-models            # xem API key của bạn dùng được model nào

Plugin chờ 15 giây, nên mỗi câu hỏi ở đây có ngân sách REQUEST_BUDGET_SEC ngắn hơn.
Model nào hết hạn mức hoặc không dùng được thì worker tự hạ cấp xuống model kế tiếp trong MODEL_CHAIN.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import threading
import time
import unicodedata
import uuid
import warnings
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import paho.mqtt.client as mqtt

# Gói google-generativeai đã ngừng phát triển và in FutureWarning ngay khi import; ẩn đi cho log sạch
# (cảnh báo được quy cho module GỌI nên phải chặn theo phạm vi, không lọc theo module được)
with warnings.catch_warnings():
    warnings.simplefilter("ignore", FutureWarning)
    import google.generativeai as genai  # noqa: E402
    from google.api_core import exceptions as google_exceptions  # noqa: E402
    from google.api_core import retry as google_retry  # noqa: E402

# Tránh lỗi Unicode khi in tiếng Việt ra console Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# --- MQTT ---
BROKER_HOST = "127.0.0.1"
BROKER_PORT = 1883
TOPIC_REQUEST = "minecraft/hust/v1/ai/req"
TOPIC_RESPONSE_PREFIX = "minecraft/hust/v1/ai/res/"
QOS = 1
KEEPALIVE_SEC = 30

# --- Gemini ---
DEFAULT_MODEL = "gemini-3.1-flash-lite"    # đổi bằng --model nếu API key không dùng được model này
# "Waterfall fallback": thử lần lượt từ model xịn nhất xuống, gặp lỗi hạn mức/không tương thích thì hạ cấp.
# Model do --model chỉ định luôn được thử TRƯỚC, phần còn lại của danh sách này là dự phòng.
MODEL_CHAIN = [
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.8-live",        # nhóm Live API: có thể không hỗ trợ generate_content -> sẽ tự bị bỏ qua
    "gemini-3-flash-live",
]
API_KEY_ENV = "GEMINI_API_KEY"
API_KEY = ""  # KHÔNG ghi key vào mã nguồn (repo công khai): đặt biến môi trường GEMINI_API_KEY hoặc dùng --api-key
REQUEST_BUDGET_SEC = 12.0             # plugin chờ 15 giây; chừa thời gian cho MQTT
MAX_OUTPUT_TOKENS = 1200               # càng ít token càng nhanh; đủ cho câu trả lời 150 ký tự
TEMPERATURE = 0.7
SYSTEM_PROMPT = (
    "Bạn là trợ lý ảo AI của trường Đại học Bách Khoa Hà Nội (HUST), trả lời sinh viên trong Minecraft. "
    "Hãy trả lời cực kỳ ngắn gọn, súc tích (TỐI ĐA 150 KÝ TỰ). Tuyệt đối không dùng markdown, KHÔNG viết "
    "nháp, KHÔNG có phần suy luận hay tiêu đề, đi thẳng vào đáp án. TUYỆT ĐỐI KHÔNG xuống dòng, viết liền "
    "thành một đoạn văn duy nhất."
)

# --- Xử lý dữ liệu ---
MIN_QUERY_LENGTH = 3
MAX_QUERY_LENGTH = 200
MAX_ANSWER_LENGTH = 400               # trần an toàn (prompt yêu cầu 150); plugin còn chặn thêm ở 600
MAX_REQUEST_BYTES = 64 * 1024         # request hợp lệ chỉ vài trăm byte
WORKER_THREADS = 2

SERVER_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")   # một cấp topic, không chứa / + #
MARKDOWN_PATTERN = re.compile(r"(\*\*|__|\*|`|^#{1,6}\s+)", re.MULTILINE)   # mô hình thỉnh thoảng vẫn chèn

log = logging.getLogger("ai_worker")


class AiError(Exception):
    """Lỗi khi gọi Gemini; thông điệp dùng được để hiển thị cho người chơi."""


class ModelUnavailable(Exception):
    """
    Lỗi chỉ ảnh hưởng MỘT model (hết hạn mức, model không tồn tại, không hỗ trợ generate_content...).

    Gặp lỗi này thì hạ cấp xuống model kế tiếp trong MODEL_CHAIN; `player_message` là câu sẽ hiển thị
    cho người chơi nếu cả danh sách đều hỏng.
    """

    def __init__(self, player_message: str) -> None:
        super().__init__(player_message)
        self.player_message = player_message


# ======================================================================
# Chuẩn hóa dữ liệu (hàm thuần, dễ kiểm thử)
# ======================================================================

def clean_text(value: Any) -> str:
    """None -> ""; dựng sẵn dấu (NFC), gộp mọi khoảng trắng/xuống dòng thành một dấu cách."""
    if value is None:
        return ""
    return " ".join(unicodedata.normalize("NFC", str(value)).split())


def shorten(text: str, limit: int = MAX_ANSWER_LENGTH) -> str:
    """Cắt còn tối đa `limit` ký tự (tính cả "..."), ưu tiên cắt ở ranh giới từ."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 3]
    space = cut.rfind(" ")
    if space >= limit * 2 // 3:
        cut = cut[:space]
    return cut.rstrip(" ,.;:-") + "..."


def tidy_answer(text: str) -> str:
    """Bỏ ký hiệu markdown còn sót (chat Minecraft không hiểu), gộp dòng, cắt còn 400 ký tự."""
    return shorten(clean_text(MARKDOWN_PATTERN.sub("", text or "")), MAX_ANSWER_LENGTH)


def build_response(req_id: str, *, answer: str = "", error: str = "") -> dict[str, Any]:
    """AiResponse đúng schema của plugin (Models.AiResponse)."""
    return {
        "reqId": req_id,
        "success": bool(answer),
        "data": {"answer": answer} if answer else None,
        "errorMessage": "" if answer else error,
    }


# ======================================================================
# Gọi Gemini
# ======================================================================

class GeminiClient:
    """Bọc google-generativeai: mỗi thread một model (thư viện không cam kết thread-safe)."""

    def __init__(self, api_key: str, model_name: str = DEFAULT_MODEL,
                 fallback_models: list[str] | None = None) -> None:
        if not api_key:
            raise SystemExit(f"[LỖI] Chưa có API key. Đặt biến môi trường {API_KEY_ENV} hoặc dùng --api-key.")
        genai.configure(api_key=api_key)
        self.model_name = model_name
        # Model được chọn đứng đầu, sau đó tới các model dự phòng; dict.fromkeys để bỏ trùng mà giữ thứ tự
        chain = [model_name, *(MODEL_CHAIN if fallback_models is None else fallback_models)]
        self.model_chain = list(dict.fromkeys(name for name in chain if name))
        self._local = threading.local()

    def _model(self, model_name: str) -> genai.GenerativeModel:
        """Mỗi thread giữ cache riêng cho từng model đã dùng (thư viện không cam kết thread-safe)."""
        cache = getattr(self._local, "models", None)
        if cache is None:
            cache = self._local.models = {}
        model = cache.get(model_name)
        if model is None:
            model = genai.GenerativeModel(
                model_name=model_name,
                system_instruction=SYSTEM_PROMPT,
                generation_config={"max_output_tokens": MAX_OUTPUT_TOKENS, "temperature": TEMPERATURE},
            )
            cache[model_name] = model
        return model

    def ask(self, query: str, deadline: float | None = None) -> str:
        """
        Câu hỏi -> câu trả lời đã làm sạch, thử lần lượt các model trong `model_chain`.

        Model nào hết hạn mức (429) / không tồn tại (404) / không hỗ trợ generate_content (400) thì ghi log
        cảnh báo rồi hạ cấp xuống model kế tiếp. Các lỗi KHÔNG thể cứu bằng cách đổi model (API key sai,
        hết thời gian) thì dừng ngay để không đốt nốt ngân sách 12 giây. Ném AiError khi cả danh sách hỏng.
        """
        deadline = time.monotonic() + REQUEST_BUDGET_SEC if deadline is None else deadline
        if deadline - time.monotonic() < 1.0:
            raise AiError("Trợ lý ảo đang quá tải, hãy thử lại sau.")

        last_message = "Không gọi được trợ lý ảo, hãy thử lại sau."
        for index, model_name in enumerate(self.model_chain):
            remaining = deadline - time.monotonic()
            if remaining < 1.0:                      # hết giờ giữa chừng: đừng thử model tiếp theo nữa
                log.warning("[WARN] Hết thời gian sau khi thử %d model, dừng hạ cấp.", index)
                raise AiError("Trợ lý ảo trả lời quá chậm, hãy thử lại.")
            try:
                return self._ask_one(model_name, query, remaining)
            except ModelUnavailable as exc:
                last_message = exc.player_message
                next_model = self.model_chain[index + 1] if index + 1 < len(self.model_chain) else None
                if next_model is None:
                    log.warning("[WARN] Model %s lỗi/hết hạn mức, đã hết model dự phòng.", model_name)
                    break
                log.warning("[WARN] Model %s lỗi/hết hạn mức, chuyển sang %s...", model_name, next_model)
                continue
        raise AiError(last_message)

    def _ask_one(self, model_name: str, query: str, remaining: float) -> str:
        """Gọi MỘT model. Ném ModelUnavailable nếu nên hạ cấp, AiError nếu đổi model cũng vô ích."""
        # request_options["timeout"] chỉ là hạn của TỪNG lần thử. Mặc định thư viện còn bọc ngoài một vòng
        # retry cho lỗi 503 với deadline 600 giây, nên một lần gọi có thể kéo dài 10 phút dù ngân sách là 12
        # giây. Phải truyền retry của riêng mình, giới hạn đúng bằng thời gian còn lại.
        bounded_retry = google_retry.Retry(
            predicate=google_retry.if_exception_type(google_exceptions.ServiceUnavailable),
            initial=0.5, maximum=2.0, multiplier=2.0, timeout=remaining,
        )
        try:
            response = self._model(model_name).generate_content(
                query, request_options={"timeout": remaining, "retry": bounded_retry})
        except google_exceptions.NotFound as exc:
            # 404: tên model không có thật hoặc API key này không được cấp quyền dùng nó
            log.debug("Model %s: 404 (%s)", model_name, exc)
            raise ModelUnavailable(
                f"Không dùng được model '{model_name}' (xem 'python ai_worker.py --list-models').") from exc
        except google_exceptions.ResourceExhausted as exc:
            # 429: hết hạn mức của riêng model này -> model khác vẫn có thể còn
            log.debug("Model %s: 429 hết hạn mức (%s)", model_name, exc)
            raise ModelUnavailable("Trợ lý ảo đã hết hạn ngạch, hãy thử lại sau ít phút.") from exc
        except (google_exceptions.PermissionDenied, google_exceptions.Unauthenticated) as exc:
            raise AiError("API key của trợ lý ảo không hợp lệ hoặc bị từ chối.") from exc
        except (google_exceptions.DeadlineExceeded, google_exceptions.RetryError, TimeoutError) as exc:
            # RetryError: hết thời gian trong lúc thử lại vì server trả 503 (đang quá tải)
            raise AiError("Trợ lý ảo trả lời quá chậm, hãy thử lại.") from exc
        except google_exceptions.InvalidArgument as exc:
            # API key sai trả về 400 INVALID_ARGUMENT chứ không phải 401/403, nên phải tách riêng ở đây
            if "API key not valid" in str(exc) or "API_KEY_INVALID" in str(exc):
                raise AiError("API key của trợ lý ảo không hợp lệ hoặc bị từ chối.") from exc
            # 400 còn lại: model nhóm Live API không nhận generate_content, hoặc tham số không hợp lệ với nó
            log.debug("Model %s: 400 không tương thích (%s)", model_name, exc)
            raise ModelUnavailable("Câu hỏi không hợp lệ với mô hình.") from exc
        except google_exceptions.GoogleAPIError as exc:
            log.debug("Model %s: lỗi API (%s)", model_name, exc)
            raise ModelUnavailable("Không gọi được trợ lý ảo, hãy thử lại sau.") from exc

        answer = tidy_answer(_extract_text(response))
        if not answer:
            # Rỗng vì bị bộ lọc chặn, hoặc model "biết suy nghĩ" tiêu hết token vào phần suy luận -> thử model khác
            log.debug("Model %s trả về rỗng", model_name)
            raise ModelUnavailable("Trợ lý ảo không trả lời câu này (có thể bị bộ lọc nội dung chặn).")
        return answer


def _one_line(text: str) -> str:
    """Triệt tiêu xuống dòng ngay tại nguồn: chat Minecraft vỡ giao diện nếu câu trả lời nhiều dòng."""
    return (text or "").replace("\n", " ").replace("\r", "").strip()


def _extract_text(response: Any) -> str:
    """response.text ném ValueError khi câu trả lời bị chặn hoặc rỗng -> lấy thủ công, không để vỡ."""
    try:
        # KHÔNG gọi thẳng response.text.replace(...): thuộc tính này ném ValueError khi câu trả lời bị
        # bộ lọc chặn hoặc bị cắt vì hết token, nên phải bọc trong try rồi mới dọn chuỗi.
        return _one_line(response.text)
    except (ValueError, AttributeError):
        pass
    parts: list[str] = []
    for candidate in getattr(response, "candidates", None) or []:
        for part in getattr(getattr(candidate, "content", None), "parts", None) or []:
            text = _one_line(getattr(part, "text", ""))
            if text:
                parts.append(text)
    return " ".join(parts)


# ======================================================================
# Xử lý request (không phụ thuộc MQTT, dùng chung cho worker và --ask)
# ======================================================================

def answer_question(req_id: str, query: Any, client: GeminiClient,
                    deadline: float | None = None) -> dict[str, Any]:
    """Trả lời một câu hỏi và đóng gói AiResponse. Không bao giờ ném exception."""
    query = clean_text(query)
    if not MIN_QUERY_LENGTH <= len(query) <= MAX_QUERY_LENGTH:
        return build_response(req_id, error=f"Câu hỏi phải dài từ {MIN_QUERY_LENGTH} đến {MAX_QUERY_LENGTH} ký tự.")
    try:
        return build_response(req_id, answer=client.ask(query, deadline))
    except AiError as exc:
        log.warning("reqId=%s: %s (%s)", req_id, exc, exc.__cause__ or "")
        return build_response(req_id, error=str(exc))
    except Exception:
        log.exception("reqId=%s: lỗi không mong đợi khi hỏi trợ lý ảo", req_id)
        return build_response(req_id, error="Trợ lý ảo gặp lỗi, hãy thử lại sau.")


def handle_request(payload: bytes, client: GeminiClient,
                   deadline: float | None = None) -> tuple[str, dict[str, Any]] | None:
    """
    Payload của minecraft/hust/v1/ai/req -> (topic phản hồi, AiResponse).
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
    return TOPIC_RESPONSE_PREFIX + server_id, answer_question(req_id, request.get("query"), client, deadline)


# ======================================================================
# Worker MQTT
# ======================================================================

class AiWorker:
    def __init__(self, client: mqtt.Client, gemini: GeminiClient) -> None:
        self._client = client
        self._gemini = gemini
        self._executor = ThreadPoolExecutor(max_workers=WORKER_THREADS, thread_name_prefix="ai")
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
        # paho 2.x: (flags, reason_code, properties) | paho 1.x: (rc,)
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
            result = handle_request(payload, self._gemini, received_at + REQUEST_BUDGET_SEC)
            if result is None or self._stopping.is_set():
                return
            topic, response = result
            info = self._client.publish(topic, json.dumps(response, ensure_ascii=False), qos=QOS, retain=False)

            elapsed_ms = (time.monotonic() - received_at) * 1000
            data = response["data"]
            outcome = f"{len(data['answer'])} ký tự" if data else f"LỖI: {response['errorMessage']}"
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


def run_worker(args: argparse.Namespace, gemini: GeminiClient) -> None:
    client = create_client(f"vc-ai-worker-{uuid.uuid4().hex[:8]}")
    worker = AiWorker(client, gemini)
    client.on_connect = worker.on_connect
    client.on_connect_fail = worker.on_connect_fail
    client.on_disconnect = worker.on_disconnect
    client.on_message = worker.on_message
    if args.username:
        client.username_pw_set(args.username, args.password or None)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    log.info("AI worker khởi động -> broker %s:%d, model %s (dự phòng: %s) (Ctrl+C để dừng)",
             args.host, args.port, gemini.model_chain[0],
             ", ".join(gemini.model_chain[1:]) or "không có")
    client.connect_async(args.host, args.port, keepalive=KEEPALIVE_SEC)
    try:
        client.loop_forever(retry_first_connection=True)   # tự thử lại nếu broker chưa chạy
    except KeyboardInterrupt:
        log.info("Đang dừng worker (chờ câu hỏi đang xử lý, tối đa %.0f giây)...", REQUEST_BUDGET_SEC)
    finally:
        worker.shutdown()
        client.disconnect()
        log.info("Đã dừng.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Worker trợ lý ảo HUST (Google Gemini) qua MQTT.")
    parser.add_argument("--host", default=BROKER_HOST, help=f"địa chỉ broker (mặc định {BROKER_HOST})")
    parser.add_argument("--port", type=int, default=BROKER_PORT, help=f"cổng broker (mặc định {BROKER_PORT})")
    parser.add_argument("--username", default="", help="tài khoản MQTT (broker của thầy: dunglm)")
    parser.add_argument("--password", default="", help="mật khẩu MQTT")
    # Thứ tự ưu tiên: --api-key > biến môi trường > hằng API_KEY ghi trong file này
    parser.add_argument("--api-key", default=os.environ.get(API_KEY_ENV, "") or API_KEY,
                        help=f"Gemini API key (mặc định lấy từ biến môi trường {API_KEY_ENV})")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"tên model (mặc định {DEFAULT_MODEL})")
    parser.add_argument("--ask", metavar="CÂU_HỎI", help="hỏi thử một câu rồi thoát, không cần MQTT")
    parser.add_argument("--list-models", action="store_true", help="liệt kê model mà API key này dùng được")
    parser.add_argument("--debug", action="store_true", help="in thêm log chi tiết")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="[%(asctime)s] [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")

    if args.list_models:
        if not args.api_key:
            raise SystemExit(f"[LỖI] Chưa có API key. Đặt biến môi trường {API_KEY_ENV} hoặc dùng --api-key.")
        genai.configure(api_key=args.api_key)
        for model in genai.list_models():
            if "generateContent" in getattr(model, "supported_generation_methods", []):
                print(model.name)
        return

    gemini = GeminiClient(args.api_key, args.model)
    if args.ask is not None:
        print(json.dumps(answer_question("cli-test", args.ask, gemini), ensure_ascii=False, indent=2))
        return
    run_worker(args, gemini)


if __name__ == "__main__":
    main()

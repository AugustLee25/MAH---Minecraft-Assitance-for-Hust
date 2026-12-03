#!/usr/bin/env python3
# File: python-worker/rss_worker.py
"""
Worker tin nóng: cào RSS HUST -> phân loại category/priority -> publish minecraft/hust/v1/news/breaking (QoS 1, retain=False).

    RSS HUST ──(60 giây/lần)──► feedparser ──► lọc tin đã xử lý (sent_news.json)
                                                    │  bài sắp gửi: đọc thêm trang bài viết (tóm tắt, giờ đăng chính xác)
                                                    ▼
                               phân loại category/priority ──► BreakingNews JSON ──► Mosquitto ──► MyMqttPlugin

Cách chạy (Mosquitto phải đang chạy):
    pip install -r requirements.txt
    python rss_worker.py                          # chạy liên tục, quét RSS mỗi 60 giây
    python rss_worker.py --once --dry-run         # quét 1 lần, chỉ in JSON sẽ gửi (không cần MQTT, không ghi state)
    python rss_worker.py --feed D:/feed.xml --max-age-hours 0   # đọc RSS từ file (mock), không giới hạn tuổi
    python tests/test_rss_worker.py               # kịch bản test với feed mẫu tự sinh (phân loại, chống trùng)

Chống gửi lặp: GUID (hoặc URL nếu bài không có GUID) của mọi bài đã xử lý được lưu trong sent_news.json
và được nạp lại khi khởi động. Bài cũ hơn --max-age-hours (mặc định 24 giờ, khớp max-age-minutes = 1440
của plugin) được ghi nhận là đã xử lý nhưng không gửi, nên lần chạy đầu tiên không làm tràn khung chat.
Chỉ một worker được dùng một file state tại một thời điểm (khóa sent_news.json.lock).
"""

from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import logging
import os
import re
import sys
import tempfile
import time
import unicodedata
import uuid
import warnings
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

import bs4
import feedparser
import paho.mqtt.client as mqtt
import requests
import urllib3
from bs4 import BeautifulSoup

# Tránh lỗi Unicode khi in tiếng Việt ra console Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# Chuỗi ngắn không có thẻ HTML khiến BeautifulSoup cảnh báo "trông giống URL/tên file"
if hasattr(bs4, "MarkupResemblesLocatorWarning"):
    warnings.filterwarnings("ignore", category=bs4.MarkupResemblesLocatorWarning)

# --- Nguồn tin ---
DEFAULT_FEEDS = ["https://hust.edu.vn/vi/news/rss/"]
POLL_INTERVAL_SEC = 60
MAX_AGE_HOURS = 24.0                  # khớp news.breaking.max-age-minutes = 1440 của plugin
MAX_PUBLISH_PER_CYCLE = 5             # sau thời gian tắt worker, tin tồn được gửi rải qua nhiều chu kỳ
RSS_TIME_TOLERANCE_SEC = 3600         # pubDate của NukeViet đúng GIỜ nhưng sai PHÚT (xem refine_from_article)

# --- HTTP: (kết nối, chờ mỗi lần đọc) + hạn tổng cho phần BODY (pha kết nối/header chỉ bị giới hạn bởi timeout
#     từng lần đọc). Trên Windows, Ctrl+C chỉ có tác dụng khi lần đọc socket đang chờ kết thúc, nên timeout ngắn.
FEED_TIMEOUT = (5, 10)
FEED_DEADLINE_SEC = 20
PAGE_TIMEOUT = (5, 8)                 # hust.edu.vn đôi khi chờ > 5 giây mới trả header trang bài viết
PAGE_DEADLINE_SEC = 10
ENRICH_BUDGET_SEC = 30                # tổng thời gian đọc trang bài viết trong một chu kỳ
HTTP_MAX_BYTES = 5 * 1024 * 1024
HTTP_USER_AGENT = "Mozilla/5.0 (HustVirtualCampus-RssWorker/1.0)"

# --- MQTT ---
BROKER_HOST = "127.0.0.1"
BROKER_PORT = 1883
TOPIC_BREAKING = "minecraft/hust/v1/news/breaking"
QOS = 1
KEEPALIVE_SEC = 30
PUBLISH_ACK_TIMEOUT_SEC = 5

# --- Dữ liệu ---
STATE_FILE = Path(__file__).resolve().with_name("sent_news.json")
MAX_STATE_ENTRIES = 2000              # đủ cho vài năm tin HUST; file không phình vô hạn
TITLE_MAX_LENGTH = 200                # plugin tự cắt tiếp còn 120 ký tự khi hiển thị
SUMMARY_MAX_LENGTH = 300
DEFAULT_CATEGORY = "thongbao"
SAFE_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
INVISIBLE_PATTERN = re.compile("[%s]" % "".join(map(chr, (0xFEFF, 0x200B, 0x200C, 0x200D, 0x2060, 0x00AD))))

# Mức ưu tiên: tiêu đề chứa một trong các từ này -> HIGH (nguyên từ, có dấu: "bão" khác "báo")
HIGH_PRIORITY_KEYWORDS = ("khẩn", "nghỉ học", "bão")

# Chuyên mục theo TIÊU ĐỀ (mã phải có trong news.breaking.categories của plugin). Duyệt theo thứ tự, luật
# đầu tiên khớp thắng: (mã, từ khóa - nguyên từ, có dấu, không phân biệt hoa thường; cụm loại trừ).
# Cụm loại trừ bị xóa khỏi tiêu đề trước khi xét luật đó ("tuyển sinh viên" là tin việc làm, không phải tuyển sinh).
CATEGORY_RULES: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("hocbong", ("học bổng",), ()),
    ("tuyensinh", ("tuyển sinh", "xét tuyển", "nhập học", "tân sinh viên", "thí sinh", "điểm chuẩn", "điểm sàn",
                   "trúng tuyển", "ngưỡng đầu vào"),
     ("tuyển sinh viên",)),
    ("daotao", ("đào tạo", "lịch thi", "đăng ký học", "học phần", "học kỳ", "tốt nghiệp", "thời khóa biểu",
                "chương trình học", "khóa luận"), ()),
    ("nghiencuu", ("nghiên cứu", "khoa học", "đề tài", "công bố khoa học", "công bố quốc tế", "sáng chế",
                   "phòng thí nghiệm"), ()),
    ("thongbao", ("nghỉ lễ", "nghỉ tết", "lịch nghỉ"), ()),        # trước "sukien" để "nghỉ lễ" không thành sự kiện
    ("sukien", ("sự kiện", "hội thảo", "hội nghị", "cuộc thi", "ngày hội", "lễ", "giải thưởng", "đạt giải",
                "giành giải", "chào đón", "kỷ niệm", "triển lãm"), ()),
    ("thongbao", ("thông báo",), ()),
)

# Chuyên mục theo MỤC trong URL (khi tiêu đề không có từ khóa). Chỉ xét các cấp thư mục, KHÔNG xét slug bài viết
# (slug là tiêu đề bỏ dấu, đã xét ở trên). None = mục chung của HUST, không suy ra được chuyên mục.
SECTION_CATEGORIES: dict[str, str | None] = {
    "khoa-hoc-cong-nghe-dmst": "nghiencuu",
    "tuyen-sinh-dao-tao-cong-tac-sinh-vien": "daotao",
    "tin-tuc-su-kien": None,
    "hoat-dong-chung": None,
    "hop-tac-doi-ngoai-truyen-thong": None,
    "kiem-dinh-xep-hang": None,
}
# Mục lạ (feed khác thêm bằng --feed): đoán theo slug của mục
SECTION_SLUG_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("hocbong", ("hoc-bong",)),
    ("tuyensinh", ("tuyen-sinh",)),
    ("daotao", ("dao-tao", "lich-thi")),
    ("nghiencuu", ("nghien-cuu", "khoa-hoc")),
    ("sukien", ("su-kien", "hoi-thao")),
    ("thongbao", ("thong-bao",)),
)

log = logging.getLogger("rss_worker")


class FeedError(Exception):
    """Không tải hoặc không đọc được một nguồn RSS / trang bài viết."""


class StateError(Exception):
    """Không dùng được file state (không đọc được, là thư mục...): dừng hẳn thay vì gửi lại tin cũ."""


@dataclass(frozen=True)
class FeedItem:
    key: str             # GUID; nếu bài không có GUID thì dùng URL
    link: str            # "" nếu không phải http(s)
    title: str
    summary: str
    published_at: int    # epoch giây (UTC), 0 = không rõ
    exact_time: bool = False                         # True khi giờ đăng lấy từ trang bài viết
    position: int = field(default=0, compare=False)  # vị trí trong feed (0 = mới nhất)
    source: str = field(default="", compare=False)   # nguồn RSS chứa bài


# ======================================================================
# Làm sạch & phân loại (hàm thuần, dễ kiểm thử)
# ======================================================================

def clean_text(value: Any) -> str:
    """None -> ""; bỏ ký tự vô hình, dựng sẵn dấu (NFC), gộp mọi khoảng trắng/xuống dòng."""
    if value is None:
        return ""
    text = INVISIBLE_PATTERN.sub("", str(value))
    return " ".join(unicodedata.normalize("NFC", text).split())


def html_to_text(html: Any) -> str:
    """Bỏ thẻ HTML (ảnh, link, định dạng...) bằng BeautifulSoup, giải mã &nbsp; &amp;..., gộp khoảng trắng."""
    if not html:
        return ""
    soup = BeautifulSoup(str(html), "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return clean_text(soup.get_text(" "))


def shorten(text: str, limit: int) -> str:
    """Cắt còn tối đa `limit` ký tự (tính cả "..."), ưu tiên cắt ở ranh giới từ."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 3]
    space = cut.rfind(" ")
    if space >= limit * 2 // 3:
        cut = cut[:space]
    return cut.rstrip(" ,.;:-") + "..."


# Hai cách viết tiếng Việt cùng tồn tại: bỏ dấu kiểu cũ "khoá, hoà, thuý" / kiểu mới "khóa, hòa, thúy", và
# "kì, kí, kỉ" / "kỳ, ký, kỷ". Đưa cả tiêu đề lẫn từ khóa về một dạng trước khi so khớp.
_OLD_TONE = {"oá": "óa", "oà": "òa", "oả": "ỏa", "oã": "õa", "oạ": "ọa", "oé": "óe", "oè": "òe", "oẻ": "ỏe",
             "oẽ": "õe", "oẹ": "ọe", "uý": "úy", "uỳ": "ùy", "uỷ": "ủy", "uỹ": "ũy", "uỵ": "ụy"}
_OLD_TONE_PATTERN = re.compile("(%s)(?!\\w)" % "|".join(_OLD_TONE))
_K_I = {"ì": "ỳ", "í": "ý", "ỉ": "ỷ", "ĩ": "ỹ", "ị": "ỵ"}
_K_I_PATTERN = re.compile("(?<!\\w)k([%s])(?!\\w)" % "".join(_K_I))


def canonical(text: str) -> str:
    """Dạng chuẩn chỉ dùng để so khớp từ khóa: chữ thường, NFC, một kiểu bỏ dấu, "kì" -> "kỳ"."""
    text = clean_text(text).lower()
    text = _OLD_TONE_PATTERN.sub(lambda match: _OLD_TONE[match.group(1)], text)
    return _K_I_PATTERN.sub(lambda match: "k" + _K_I[match.group(1)], text)


def _word_pattern(keywords: Iterable[str]) -> re.Pattern[str] | None:
    """Regex khớp NGUYÊN TỪ (không dính chữ cái/số ở hai đầu) trên dạng canonical()."""
    words = [canonical(keyword) for keyword in keywords]
    if not words:
        return None
    alternatives = "|".join(re.escape(word) for word in sorted(words, key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)")


HIGH_PRIORITY_PATTERN = _word_pattern(HIGH_PRIORITY_KEYWORDS)
CATEGORY_PATTERNS = tuple((category, _word_pattern(include), _word_pattern(exclude))
                          for category, include, exclude in CATEGORY_RULES)


def classify_priority(title: str) -> str:
    """HIGH nếu tiêu đề có "khẩn", "nghỉ học" hoặc "bão"; còn lại NORMAL."""
    return "HIGH" if HIGH_PRIORITY_PATTERN.search(canonical(title)) else "NORMAL"


def classify_category(title: str, link: str) -> str:
    """Từ khóa trong tiêu đề được xét trước (cụ thể hơn), sau đó tới mục trong URL; không khớp -> thongbao."""
    text = canonical(title)
    for category, include, exclude in CATEGORY_PATTERNS:
        candidate = exclude.sub(" ", text) if exclude else text
        if include.search(candidate):
            return category
    return _category_from_url(link) or DEFAULT_CATEGORY


def _category_from_url(link: str) -> str | None:
    segments = [segment for segment in urlparse(link).path.lower().split("/") if segment]
    for segment in reversed(segments[:-1]):          # bỏ slug bài viết, xét mục sâu nhất trước
        if segment in SECTION_CATEGORIES:
            return SECTION_CATEGORIES[segment]
        for category, slugs in SECTION_SLUG_RULES:
            if any(slug in segment for slug in slugs):
                return category
    return None


def news_id(item: FeedItem) -> str:
    """id ổn định qua các lần khởi động lại (plugin chống trùng theo id): "rss-news_656049"."""
    if SAFE_ID.match(item.key):
        return f"rss-{item.key}"
    return "rss-" + hashlib.sha1(item.key.encode("utf-8")).hexdigest()[:16]


def build_breaking_news(item: FeedItem) -> dict[str, Any]:
    """Đóng gói đúng Data Schema BreakingNews (PROJECT_STATE.md mục 4)."""
    return {
        "id": news_id(item),
        "title": item.title,
        "summary": item.summary,
        "url": item.link,
        "category": classify_category(item.title, item.link),
        "priority": classify_priority(item.title),
        "audience": {"roles": [], "worlds": []},
        "publishedAt": item.published_at,
    }


def _is_web_url(url: str) -> bool:
    return url.lower().startswith(("https://", "http://"))


def _struct_time_to_epoch(value: Any) -> int:
    """feedparser trả về time.struct_time theo UTC."""
    try:
        return int(calendar.timegm(value)) if value else 0
    except (TypeError, ValueError, OverflowError):
        return 0


# Tham chiếu ký tự không hợp lệ (nửa cặp surrogate "&#55357;", > U+10FFFF) làm feedparser ném exception
# và bỏ cả feed; thay bằng U+FFFD để các bài khác vẫn đọc được.
_CHAR_REF = re.compile(rb"&#(?:[xX]0*([0-9a-fA-F]+)|0*([0-9]+));")


def _fix_char_ref(match: re.Match[bytes]) -> bytes:
    hex_digits, dec_digits = match.group(1), match.group(2)
    # Quá dài thì chắc chắn > U+10FFFF: không gọi int() (Python giới hạn 4300 chữ số khi đổi chuỗi thập phân)
    if (hex_digits and len(hex_digits) > 6) or (dec_digits and len(dec_digits) > 7):
        return b"&#xFFFD;"
    value = int(hex_digits, 16) if hex_digits else int(dec_digits)
    return b"&#xFFFD;" if value == 0 or 0xD800 <= value <= 0xDFFF or value > 0x10FFFF else match.group(0)


def _entry_text(entry: Any, name: str, limit: int) -> str:
    """Tiêu đề/tóm tắt: chỉ bóc HTML khi feedparser báo là HTML/XHTML ("a < b" dạng text giữ nguyên)."""
    value = entry.get(name)
    detail = entry.get(f"{name}_detail") or {}
    text = html_to_text(value) if "html" in detail.get("type", "text/html") else clean_text(value)
    return shorten(text, limit)


def parse_feed(content: bytes, source: str) -> list[FeedItem]:
    """Nội dung RSS/Atom -> danh sách bài (bỏ bài thiếu tiêu đề hoặc thiếu cả GUID lẫn URL)."""
    try:
        parsed = feedparser.parse(_CHAR_REF.sub(_fix_char_ref, content))
    except Exception as exc:                          # feedparser có thể ném exception với dữ liệu hỏng
        raise FeedError(f"{source}: lỗi phân tích RSS ({exc!r})") from exc
    if parsed.get("bozo") and not parsed.entries:
        raise FeedError(f"{source}: không đọc được RSS ({parsed.get('bozo_exception')})")
    items = []
    for position, entry in enumerate(parsed.entries):
        link = clean_text(entry.get("link"))
        link = link if _is_web_url(link) else ""
        key = clean_text(entry.get("id")) or link
        title = _entry_text(entry, "title", TITLE_MAX_LENGTH)
        if not key or not title:
            continue
        published = entry.get("published_parsed") or entry.get("updated_parsed")
        items.append(FeedItem(key=key, link=link, title=title,
                              summary=_entry_text(entry, "summary", SUMMARY_MAX_LENGTH),
                              published_at=_struct_time_to_epoch(published), position=position, source=source))
    return items


# NukeViet ghi "2026-09-21+0716:20:00" (ngày + múi giờ +07 + giờ); chấp nhận cả ISO 8601 chuẩn
_NUKEVIET_TIME = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\+(\d{2})(\d{2}):(\d{2})(?::(\d{2}))?$")


def parse_article_time(value: str) -> int:
    """Thời gian đăng trong thẻ meta article:published_time -> epoch giây; không đọc được -> 0."""
    value = clean_text(value)
    match = _NUKEVIET_TIME.match(value)
    try:
        if match:
            year, month, day, offset, hour, minute, second = match.groups()
            tz = timezone(timedelta(hours=int(offset)))
            moment = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second or 0), tzinfo=tz)
        else:
            moment = datetime.fromisoformat(value)
            if moment.tzinfo is None:
                return 0
        return int(moment.timestamp())
    except ValueError:
        return 0


def refine_from_article(item: FeedItem, html: bytes) -> FeedItem:
    """
    Bổ sung từ trang bài viết của HUST:
      - summary: đoạn đầu nội dung bài (RSS của HUST chỉ có ảnh trong <description>)
      - published_at: giờ đăng chính xác. pubDate của NukeViet đúng GIỜ (UTC) nhưng PHÚT bị ghi thành số tháng
        (bài đăng 16:20 +07 hiện "09:09 GMT"); chỉ nhận giờ mới nếu lệch RSS dưới 2 giờ.
    """
    soup = BeautifulSoup(html, "html.parser")
    summary = item.summary
    if not summary:
        body = soup.select_one("#news-bodyhtml, .bodytext")
        summary = shorten(html_to_text(str(body)), SUMMARY_MAX_LENGTH) if body else ""

    published_at, exact = item.published_at, item.exact_time
    meta = soup.find("meta", attrs={"property": "article:published_time"})
    article_time = parse_article_time(meta.get("content", "")) if meta else 0
    if article_time and (published_at == 0 or abs(article_time - published_at) < 2 * 3600):
        published_at, exact = article_time, True
    return replace(item, summary=summary, published_at=published_at, exact_time=exact)


# ======================================================================
# Lưu các tin đã xử lý (sent_news.json)
# ======================================================================

# Byte chỉ gồm khoảng trắng / BOM UTF-8 / BOM UTF-16 / NUL: coi như file rỗng
EMPTY_FILE_BYTES = b" \t\r\n\x00\xef\xbb\xbf\xff\xfe"


class SentStore:
    """
    Danh sách GUID/URL đã xử lý, nạp lại khi khởi động để không gửi lặp tin cũ.

    {"version": 1, "items": [{"key": "news_656049", "url": "https://...", "title": "...",
                              "status": "sent" | "skipped-old", "at": 1790000000}, ...]}

    read_only=True (--dry-run): không bao giờ ghi, đổi tên hay tạo file; bản ghi mới chỉ nằm trong bộ nhớ.
    """

    def __init__(self, path: Path, max_entries: int = MAX_STATE_ENTRIES, read_only: bool = False) -> None:
        self.path = path
        self.read_only = read_only
        self.is_new = False            # True nếu chưa có file: lần chạy đầu tiên
        self.dirty = False
        self._max = max_entries
        self._items: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._urls: set[str] = set()

    def load(self) -> None:
        if not self.path.exists():
            self.is_new = True
            log.info("Chưa có %s: lần chạy đầu, tin cũ hơn giới hạn tuổi sẽ chỉ được ghi nhận", self.path.name)
            return
        if not self.path.is_file():
            raise StateError(f"{self.path} không phải là file")
        try:
            raw = self.path.read_bytes()
        except OSError as exc:
            # KHÔNG coi là file hỏng: bắt đầu với danh sách rỗng sẽ gửi lại mọi tin trong 24 giờ qua
            raise StateError(f"Không đọc được {self.path}: {exc}") from exc
        try:
            # json.loads(bytes) tự nhận UTF-8 (cả BOM) và UTF-16/32: file sửa tay bằng PowerShell vẫn đọc được
            data = json.loads(raw) if raw.strip(EMPTY_FILE_BYTES) else []
            if isinstance(data, dict):
                if "items" not in data:
                    raise ValueError("thiếu trường 'items' (không phải file sent_news)")
                data = data["items"]
            if not isinstance(data, list):
                raise ValueError("danh sách tin không phải là mảng JSON")
            records = data
        except (ValueError, RecursionError) as exc:             # gồm cả UnicodeDecodeError
            self._set_aside_corrupt(exc)
            return
        for record in records:
            if isinstance(record, str):                       # định dạng đơn giản: danh sách GUID/URL
                record = {"key": record}
            if isinstance(record, dict) and clean_text(record.get("key")):
                self._remember(dict(record))
        log.info("Đã nạp %d tin đã xử lý từ %s", len(self._items), self.path.name)

    def __len__(self) -> int:
        return len(self._items)

    def seen(self, item: FeedItem) -> bool:
        return item.key in self._items or (bool(item.link) and item.link in self._urls)

    def add(self, item: FeedItem, status: str) -> None:
        self._remember({"key": item.key, "url": item.link, "title": item.title, "status": status,
                        "at": int(time.time())})
        self.dirty = True

    def save(self) -> None:
        """Ghi ra file tạm (tên riêng) rồi thay thế: file không bao giờ bị ghi dở nếu worker bị tắt đột ngột."""
        if self.read_only or not self.dirty:
            return
        payload = json.dumps({"version": 1, "items": list(self._items.values())}, ensure_ascii=False, indent=1)
        fd, temp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(temp, self.path)
        except BaseException:
            try:
                os.unlink(temp)
            except OSError:
                pass
            raise
        self.dirty = False

    def _set_aside_corrupt(self, error: Exception) -> None:
        self.is_new = True             # bắt đầu lại từ đầu: áp dụng luật lần chạy đầu (baseline)
        if self.read_only:
            log.error("%s bị hỏng (%s); dry-run: bỏ qua, không đổi tên file", self.path.name, error)
            return
        backup = self.path.with_name(f"{self.path.name}.corrupt-{int(time.time())}")
        try:
            self.path.replace(backup)
        except OSError as exc:
            raise StateError(f"{self.path.name} bị hỏng ({error}) và không đổi tên được ({exc})") from exc
        log.error("%s bị hỏng (%s) -> đã đổi tên thành %s, bắt đầu danh sách mới", self.path.name, error, backup.name)

    def _remember(self, record: dict[str, Any]) -> None:
        key = clean_text(record.get("key"))
        record["key"] = key
        self._items.pop(key, None)
        self._items[key] = record
        url = clean_text(record.get("url"))
        if url:
            self._urls.add(url)
        while len(self._items) > self._max:                       # bỏ bản ghi cũ nhất
            _, oldest = self._items.popitem(last=False)
            self._urls.discard(clean_text(oldest.get("url")))


class InstanceLock:
    """Khóa độc quyền file `<state>.lock` suốt thời gian chạy: hai worker cùng một state sẽ gửi mọi tin hai lần."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._handle = None

    def acquire(self) -> bool:
        handle = open(self.path, "a+b")
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self._handle.seek(0)
                msvcrt.locking(self._handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass                                   # hệ điều hành tự nhả khóa khi đóng file / tắt tiến trình
        self._handle.close()
        self._handle = None


# ======================================================================
# Tải RSS / trang bài viết
# ======================================================================

class Fetcher:
    """HTTP GET có timeout, hạn tổng, giới hạn dung lượng và GET có điều kiện (ETag/Last-Modified)."""

    def __init__(self) -> None:
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": HTTP_USER_AGENT})
        # Mỗi nguồn: header cho GET có điều kiện + nội dung lần tải trước (dùng lại khi máy chủ trả 304)
        self._cache: dict[str, tuple[dict[str, str], bytes]] = {}

    def fetch_feed(self, source: str) -> bytes:
        """
        Nội dung feed (URL hoặc đường dẫn file). Khi máy chủ trả 304 (không đổi) thì dùng lại nội dung lần
        trước, vì có thể vẫn còn tin chưa gửi (vượt MAX_PUBLISH_PER_CYCLE hoặc broker mất kết nối).
        """
        if not _is_web_url(source):
            try:
                return Path(source).read_bytes()
            except OSError as exc:
                raise FeedError(f"{source}: không đọc được file ({exc})") from exc
        validators, previous = self._cache.get(source, ({}, b""))
        try:
            with self._session.get(source, headers=validators, timeout=FEED_TIMEOUT, stream=True) as response:
                if response.status_code == 304 and previous:
                    log.debug("%s: không đổi (HTTP 304), dùng lại nội dung lần trước", source)
                    return previous
                if response.status_code != 200:
                    raise FeedError(f"{source}: HTTP {response.status_code}")
                body = _read_limited(response, source, FEED_TIMEOUT[1], FEED_DEADLINE_SEC)
                validators = {}
                if response.headers.get("ETag"):
                    validators["If-None-Match"] = response.headers["ETag"]
                if response.headers.get("Last-Modified"):
                    validators["If-Modified-Since"] = response.headers["Last-Modified"]
        except requests.RequestException as exc:
            raise FeedError(f"{source}: không tải được ({exc})") from exc
        self._cache[source] = (validators, body)
        return body

    def fetch_page(self, url: str, deadline_sec: float = PAGE_DEADLINE_SEC) -> bytes:
        try:
            with self._session.get(url, timeout=PAGE_TIMEOUT, stream=True) as response:
                if response.status_code != 200:
                    raise FeedError(f"{url}: HTTP {response.status_code}")
                return _read_limited(response, url, PAGE_TIMEOUT[1], deadline_sec)
        except requests.RequestException as exc:
            raise FeedError(f"{url}: không tải được ({exc})") from exc

    def close(self) -> None:
        self._session.close()


def _read_limited(response: requests.Response, source: str, read_timeout: float, deadline_sec: float) -> bytes:
    """
    Đọc body với hạn TỔNG `deadline_sec`. timeout của requests chỉ áp cho từng lần đọc socket, nên máy chủ
    gửi nhỏ giọt có thể kéo dài vô hạn: trước mỗi lần đọc, timeout socket được đặt lại theo thời gian còn lại
    và read1() trả về ngay khi có dữ liệu.
    """
    deadline = time.monotonic() + deadline_sec
    raw = response.raw                                         # urllib3.HTTPResponse (vì stream=True)
    body = bytearray()
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise FeedError(f"{source}: tải quá {deadline_sec} giây")
            sock = getattr(getattr(raw, "connection", None), "sock", None)   # None khi đã đọc xong
            if sock is not None:
                sock.settimeout(min(read_timeout, remaining))
            read1 = getattr(raw, "read1", None)          # read1() chỉ có từ urllib3 2.0
            chunk = read1(64 * 1024, decode_content=True) if read1 else raw.read(64 * 1024, decode_content=True)
            if not chunk:
                return bytes(body)
            body.extend(chunk)
            if len(body) > HTTP_MAX_BYTES:
                raise FeedError(f"{source}: dữ liệu lớn hơn {HTTP_MAX_BYTES // 1024 // 1024} MB")
    except (urllib3.exceptions.TimeoutError, TimeoutError) as exc:
        raise FeedError(f"{source}: máy chủ phản hồi quá chậm") from exc
    except (urllib3.exceptions.HTTPError, OSError) as exc:
        raise FeedError(f"{source}: kết nối bị ngắt giữa chừng ({exc})") from exc


# ======================================================================
# MQTT
# ======================================================================

class Publisher:
    """Kết nối broker ở thread nền của paho (tự kết nối lại); publish chờ PUBACK để biết chắc tin đã tới broker."""

    def __init__(self, host: str, port: int, username: str = "", password: str = "") -> None:
        client_id = f"vc-rss-worker-{uuid.uuid4().hex[:8]}"
        if hasattr(mqtt, "CallbackAPIVersion"):                  # paho-mqtt 2.x
            self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id, clean_session=True)
        else:                                                     # paho-mqtt 1.x
            self._client = mqtt.Client(client_id=client_id, clean_session=True)
        if username:
            self._client.username_pw_set(username, password or None)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._host, self._port = host, port
        self._stopping = False

    def start(self) -> None:
        log.info("Kết nối broker %s:%d, topic '%s' ...", self._host, self._port, TOPIC_BREAKING)
        self._client.connect_async(self._host, self._port, keepalive=KEEPALIVE_SEC)
        self._client.loop_start()

    def wait_connected(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while not self._client.is_connected() and time.monotonic() < deadline:
            time.sleep(0.1)
        return self._client.is_connected()

    def is_connected(self) -> bool:
        return self._client.is_connected()

    def publish(self, payload: dict[str, Any]) -> bool:
        """True khi broker đã xác nhận (PUBACK). False -> chưa đánh dấu đã gửi, chu kỳ sau thử lại."""
        if not self._client.is_connected():
            return False
        info = self._client.publish(TOPIC_BREAKING, json.dumps(payload, ensure_ascii=False), qos=QOS, retain=False)
        try:
            info.wait_for_publish(timeout=PUBLISH_ACK_TIMEOUT_SEC)
        except (RuntimeError, ValueError) as exc:               # mất kết nối ngay lúc gửi, hàng đợi đầy...
            log.warning("Gửi thất bại: %s", exc)
            return False
        return info.is_published()

    def stop(self) -> None:
        self._stopping = True
        self._client.disconnect()
        self._client.loop_stop()

    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        if getattr(reason_code, "is_failure", reason_code != 0):
            log.error("Broker từ chối kết nối: %s", reason_code)
        else:
            log.info("Đã kết nối broker")

    def _on_disconnect(self, client, userdata, *args) -> None:
        if not self._stopping:
            # paho 2.x: (flags, reason_code, properties) | paho 1.x: (rc,)
            reason = args[1] if len(args) >= 2 else (args[0] if args else "?")
            log.warning("Mất kết nối broker (%s), đang tự kết nối lại...", reason)


# ======================================================================
# Worker
# ======================================================================

@dataclass
class CycleResult:
    sources_ok: int = 0
    sources_failed: int = 0
    fetched: int = 0
    new: int = 0
    sent: int = 0
    skipped_old: int = 0
    pending: int = 0


class RssWorker:
    def __init__(self, feeds: list[str], store: SentStore, fetcher: Fetcher, publisher: Publisher | None,
                 max_age_hours: float = MAX_AGE_HOURS, enrich: bool = True) -> None:
        self._feeds = feeds
        self._store = store
        self._fetcher = fetcher
        self._publisher = publisher          # None = dry-run: chỉ in JSON, không gửi
        self._max_age_sec = max_age_hours * 3600
        self._enrich = enrich
        # Lần chạy đầu (chưa có state): bài không rõ giờ đăng coi như tin cũ, tránh gửi cả feed một lúc.
        # Theo từng nguồn: một nguồn chỉ thoát baseline sau lần đầu tải được bài của nó.
        self._baseline_sources = set(feeds) if store.is_new else set()

    def run_cycle(self) -> CycleResult:
        result = CycleResult()
        items = self._collect(result)
        new_items = [item for item in items if not self._store.seen(item)]
        result.new = len(new_items)

        fresh = []
        for item in new_items:
            baseline = item.source in self._baseline_sources
            if self._too_old(item) or (baseline and not item.published_at):
                self._store.add(item, "skipped-old")
                result.skipped_old += 1
            else:
                fresh.append(item)
        self._baseline_sources -= {item.source for item in items}
        # Gửi theo thứ tự thời gian (cũ trước) để khung chat đọc xuôi. Giờ trong RSS có thể trùng nhau (NukeViet
        # sai phút) -> bài đứng sau trong feed là bài cũ hơn. Bài không rõ giờ đi sau cùng.
        fresh.sort(key=lambda item: (item.published_at or sys.maxsize, -item.position))

        if fresh and self._publisher is not None and not self._publisher.is_connected():
            log.warning("Chưa kết nối broker: chưa gửi được %d tin mới", len(fresh))
            result.pending = len(fresh)
            fresh = []

        enrich_deadline = time.monotonic() + ENRICH_BUDGET_SEC
        for index, item in enumerate(fresh):
            if result.sent >= MAX_PUBLISH_PER_CYCLE:
                result.pending += len(fresh) - index
                break
            remaining = enrich_deadline - time.monotonic()
            if self._enrich and item.link and remaining >= sum(PAGE_TIMEOUT):
                item = self._refine(item, remaining)
            if self._too_old(item, strict=True):     # plugin xét đúng publishedAt sẽ gửi, không dung sai
                self._store.add(item, "skipped-old")
                result.skipped_old += 1
                continue
            payload = build_breaking_news(item)
            if self._publisher is None:
                print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)
                self._store.add(item, "previewed")   # chỉ trong bộ nhớ: dry-run không ghi file
                result.sent += 1
                continue
            if not self._publisher.publish(payload):
                log.warning("Broker chưa xác nhận tin %s: sẽ gửi lại ở chu kỳ sau", payload["id"])
                result.pending += len(fresh) - index
                break
            self._store.add(item, "sent")
            result.sent += 1
            log.info("Đã gửi [%s|%s] %s", payload["priority"], payload["category"], payload["title"])

        self._store.save()
        return result

    def _too_old(self, item: FeedItem, strict: bool = False) -> bool:
        if self._max_age_sec <= 0 or not item.published_at:
            return False
        tolerance = 0 if strict or item.exact_time else RSS_TIME_TOLERANCE_SEC
        return time.time() - item.published_at > self._max_age_sec + tolerance

    def _collect(self, result: CycleResult) -> list[FeedItem]:
        """Gộp bài của mọi nguồn, bỏ trùng giữa các nguồn (cùng GUID hoặc cùng URL). Nguồn lỗi không chặn nguồn khác."""
        items: list[FeedItem] = []
        keys: set[str] = set()
        for source in self._feeds:
            try:
                parsed = parse_feed(self._fetcher.fetch_feed(source), source)
            except FeedError as exc:
                log.warning("%s", exc)
                result.sources_failed += 1
                continue
            except Exception as exc:
                log.warning("%s: lỗi không mong đợi (%r)", source, exc, exc_info=log.isEnabledFor(logging.DEBUG))
                result.sources_failed += 1
                continue
            result.sources_ok += 1
            result.fetched += len(parsed)
            for item in parsed:
                if item.key in keys or (item.link and item.link in keys):
                    continue
                keys.update(filter(None, (item.key, item.link)))
                items.append(item)
        return items

    def _refine(self, item: FeedItem, budget: float) -> FeedItem:
        try:
            page = self._fetcher.fetch_page(item.link, min(PAGE_DEADLINE_SEC, budget))
            return refine_from_article(item, page)
        except Exception as exc:            # chỉ là bổ sung: lỗi thì vẫn gửi với dữ liệu từ RSS
            log.warning("Không đọc thêm được trang bài viết (%s), dùng dữ liệu RSS", exc)
            return item


def run(args: argparse.Namespace) -> int:
    """
    Trả về mã thoát: 0 = bình thường; 1 = (--once) còn tin chưa gửi hoặc mọi nguồn lỗi; 2 = không khởi động được;
    130 = --once bị Ctrl+C.
    """
    feeds = args.feed or DEFAULT_FEEDS
    store = SentStore(Path(args.state).resolve(), read_only=args.dry_run)
    lock = None
    if not args.dry_run:
        lock = InstanceLock(store.path.with_name(store.path.name + ".lock"))
        try:
            locked = lock.acquire()
        except OSError as exc:
            log.error("Không tạo được file khóa %s: %s", lock.path, exc)
            return 2
        if not locked:
            log.error("Đã có một rss_worker khác đang chạy với %s -> thoát để không gửi tin hai lần", store.path)
            return 2
    try:
        store.load()
    except StateError as exc:
        log.error("%s", exc)
        if lock is not None:
            lock.release()
        return 2

    fetcher = Fetcher()
    publisher = None if args.dry_run else Publisher(args.host, args.port, args.username, args.password)
    worker = RssWorker(feeds, store, fetcher, publisher, max_age_hours=args.max_age_hours, enrich=not args.no_enrich)
    log.info("RSS worker: %d nguồn, quét mỗi %d giây%s (Ctrl+C để dừng)", len(feeds), args.interval,
             ", DRY-RUN" if args.dry_run else "")
    for source in feeds:
        log.info("  - %s", source)

    exit_code = 0
    cycle = 0
    try:
        if publisher is not None:
            publisher.start()
            if not publisher.wait_connected(10):
                log.warning("Chưa kết nối được broker sau 10 giây, vẫn quét RSS và thử kết nối lại")
        while True:
            cycle += 1
            started = time.perf_counter()
            result = None
            try:
                result = worker.run_cycle()
                log.info("Chu kỳ #%d: %d bài trong RSS, %d bài mới -> gửi %d, bỏ qua %d bài cũ, còn chờ %d | %.0f ms",
                         cycle, result.fetched, result.new, result.sent, result.skipped_old, result.pending,
                         (time.perf_counter() - started) * 1000)
            except Exception:
                log.exception("Chu kỳ #%d lỗi không mong đợi, thử lại ở chu kỳ sau", cycle)
            if args.once:
                if result is None or result.pending or not result.sources_ok:
                    exit_code = 1
                break
            time.sleep(args.interval)        # time.sleep ngắt được bằng Ctrl+C trên cả Windows
    except KeyboardInterrupt:
        log.info("Đang dừng worker...")
        if args.once:
            exit_code = 130                  # --once bị ngắt giữa chừng: không báo là thành công
    finally:
        try:
            store.save()
        except OSError as exc:
            log.error("Không ghi được %s: %s", store.path, exc)
        if publisher is not None:
            publisher.stop()
        fetcher.close()
        if lock is not None:
            lock.release()
        log.info("Đã dừng.")
    return exit_code


def main() -> None:
    parser = argparse.ArgumentParser(description="Cào RSS HUST và publish tin nóng lên MQTT (minecraft/hust/v1/news/breaking).")
    parser.add_argument("--feed", action="append", metavar="URL_HOẶC_FILE",
                        help=f"nguồn RSS, dùng nhiều lần để thêm nguồn (mặc định {DEFAULT_FEEDS[0]})")
    parser.add_argument("--interval", type=int, default=POLL_INTERVAL_SEC,
                        help=f"số giây giữa hai lần quét (mặc định {POLL_INTERVAL_SEC})")
    parser.add_argument("--max-age-hours", type=float, default=MAX_AGE_HOURS,
                        help=f"bỏ qua bài cũ hơn N giờ, 0 = không giới hạn (mặc định {MAX_AGE_HOURS:g})")
    parser.add_argument("--state", default=str(STATE_FILE), help=f"file lưu tin đã gửi (mặc định {STATE_FILE.name})")
    parser.add_argument("--once", action="store_true", help="quét một lần rồi thoát (mã thoát 1 nếu còn tin chưa gửi)")
    parser.add_argument("--dry-run", action="store_true",
                        help="chỉ in JSON sẽ gửi: không kết nối MQTT, không đọc/ghi thay đổi file state")
    parser.add_argument("--no-enrich", action="store_true", help="không đọc thêm trang bài viết (tóm tắt, giờ đăng)")
    parser.add_argument("--host", default=BROKER_HOST, help=f"địa chỉ broker (mặc định {BROKER_HOST})")
    parser.add_argument("--port", type=int, default=BROKER_PORT, help=f"cổng broker (mặc định {BROKER_PORT})")
    parser.add_argument("--username", default="", help="tài khoản MQTT (nếu broker tắt allow_anonymous)")
    parser.add_argument("--password", default="", help="mật khẩu MQTT")
    parser.add_argument("--debug", action="store_true", help="in thêm log chi tiết")
    args = parser.parse_args()
    if args.interval < 5:
        parser.error("--interval phải >= 5 giây")

    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO,
                        format="[%(asctime)s] [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    if not args.debug:
        logging.getLogger("urllib3").setLevel(logging.WARNING)
    sys.exit(run(args))


if __name__ == "__main__":
    main()

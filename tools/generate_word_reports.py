# -*- coding: utf-8 -*-
"""
Sinh báo cáo Word (.docx) cho đồ án Virtual Campus từ hai bản Markdown trong docs/.

    docs/BaoCao_TongQuan.md  ->  docs/BaoCao_TongQuan.docx
    docs/BaoCao_ChiTiet.md   ->  docs/BaoCao_ChiTiet.docx

Nội dung chỉ có một nguồn là file Markdown: script đọc từng khối (tiêu đề, đoạn văn, danh sách,
bảng, khối mã, hình, chú thích hình) rồi đưa vào add_heading / add_paragraph / add_table /
add_picture của python-docx. Sửa báo cáo = sửa file .md rồi chạy lại script.

Cách chạy (từ thư mục gốc của đồ án):
    pip install python-docx
    python tools/generate_word_reports.py

Script chỉ đọc docs/*.md, docs/hinh/*.png và chỉ ghi hai file .docx trong docs/.
"""
from __future__ import annotations

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):          # console Windows: tránh lỗi in tiếng Việt
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

if importlib.util.find_spec("docx") is None:  # tự cài thư viện nếu máy chưa có
    print("Chưa có python-docx, đang cài: python -m pip install python-docx")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "python-docx"])

from docx import Document                              # noqa: E402
from docx.enum.table import WD_TABLE_ALIGNMENT         # noqa: E402
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK  # noqa: E402
from docx.oxml import OxmlElement                      # noqa: E402
from docx.oxml.ns import qn                            # noqa: E402
from docx.shared import Cm, Pt, RGBColor               # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"

# (file Markdown, file Word, có mục lục không, chữ ở đầu trang)
REPORTS = [
    ("BaoCao_TongQuan.md", "BaoCao_TongQuan.docx", False, "Virtual Campus – Báo cáo tổng quan đồ án"),
    ("BaoCao_ChiTiet.md", "BaoCao_ChiTiet.docx", True, "Virtual Campus – Báo cáo chi tiết đồ án"),
]

CONTENT_MARKER = "<!-- NOI-DUNG -->"        # phần trước dấu này là thông tin trang bìa
UNIVERSITY = "ĐẠI HỌC BÁCH KHOA HÀ NỘI"
SCHOOL = "TRƯỜNG CÔNG NGHỆ THÔNG TIN VÀ TRUYỀN THÔNG"
CITY = "Hà Nội"

BODY_FONT = "Times New Roman"
CODE_FONT = "Consolas"
BODY_SIZE = Pt(13)
TEXT_WIDTH_CM = 16.0                        # A4 21 cm - lề trái 3 cm - lề phải 2 cm
PRIMARY = RGBColor(0x1F, 0x38, 0x64)        # xanh đậm cho tiêu đề
MUTED = RGBColor(0x59, 0x59, 0x59)
CODE_FILL = "F3F5F7"
TABLE_HEADER_FILL = "DCE6F2"

INLINE_TOKEN = re.compile(r"(\*\*.+?\*\*|`[^`]+`|\*[^*\s][^*]*\*)")
IMAGE_LINE = re.compile(r"^!\[(?P<alt>[^\]]*)\]\((?P<src>[^)]+)\)\s*$")
CAPTION_LINE = re.compile(r"^\*(?P<text>(Hình|Bảng)\s.+)\*\s*$")
META_LINE = re.compile(r"^\*\*(?P<key>[^*]+?):\*\*\s*(?P<value>.+?)\s*$")

# Thứ tự phần tử con bắt buộc theo schema OOXML: chèn sai thứ tự thì Word có thể báo file lỗi.
PPR_ORDER = (
    "w:pStyle", "w:keepNext", "w:keepLines", "w:pageBreakBefore", "w:framePr", "w:widowControl",
    "w:numPr", "w:suppressLineNumbers", "w:pBdr", "w:shd", "w:tabs", "w:suppressAutoHyphens",
    "w:kinsoku", "w:wordWrap", "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN",
    "w:bidi", "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing",
    "w:mirrorIndents", "w:suppressOverlap", "w:jc", "w:textDirection", "w:textAlignment",
    "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange",
)
RPR_ORDER = (
    "w:rStyle", "w:rFonts", "w:b", "w:bCs", "w:i", "w:iCs", "w:caps", "w:smallCaps", "w:strike",
    "w:dstrike", "w:outline", "w:shadow", "w:emboss", "w:imprint", "w:noProof", "w:snapToGrid",
    "w:vanish", "w:webHidden", "w:color", "w:spacing", "w:w", "w:kern", "w:position", "w:sz",
    "w:szCs", "w:highlight", "w:u", "w:effect", "w:bdr", "w:shd", "w:fitText", "w:vertAlign",
    "w:rtl", "w:cs", "w:em", "w:lang", "w:eastAsianLayout", "w:specVanish", "w:oMath",
)
TCPR_ORDER = (
    "w:cnfStyle", "w:tcW", "w:gridSpan", "w:hMerge", "w:vMerge", "w:tcBorders", "w:shd", "w:noWrap",
    "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark",
)
# Các phần tử của settings.xml phải đứng sau w:updateFields
SETTINGS_AFTER_UPDATE_FIELDS = (
    "w:hdrShapeDefaults", "w:footnotePr", "w:endnotePr", "w:compat", "w:docVars", "w:rsids",
    "m:mathPr", "w:attachedSchema", "w:themeFontLang", "w:clrSchemeMapping",
    "w:doNotIncludeSubdocsInStats", "w:doNotAutoCompressPictures", "w:forceUpgrade", "w:captions",
    "w:readModeInkLockDown", "w:smartTagType", "sl:schemaLibrary", "w:shapeDefaults",
    "w:doNotEmbedSmartTags", "w:decimalSymbol", "w:listSeparator",
)
ORDER_BY_PARENT = {"pPr": PPR_ORDER, "rPr": RPR_ORDER, "tcPr": TCPR_ORDER}


# ======================================================================
# Tiện ích định dạng
# ======================================================================

def insert_ordered(parent, child) -> None:
    """Chèn phần tử con vào pPr/rPr/tcPr đúng vị trí schema quy định (không append bừa ở cuối)."""
    order = ORDER_BY_PARENT[parent.tag.rsplit("}", 1)[-1]]
    tags = [qn(name) for name in order]
    existing = parent.find(child.tag)
    if existing is not None:
        parent.remove(existing)
    successors = order[tags.index(child.tag) + 1:]
    parent.insert_element_before(child, *successors)


def set_run_font(run, name: str, size=None, bold=None, italic=None, color=None) -> None:
    run.font.name = name
    r_pr = run._element.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        r_fonts.set(qn(attr), name)
    if size is not None:
        run.font.size = size
    if bold is not None:
        run.font.bold = bold
    if italic is not None:
        run.font.italic = italic
    if color is not None:
        run.font.color.rgb = color


def shade(element_pr, fill: str) -> None:
    """Tô nền cho rPr/pPr/tcPr (ShadingType CLEAR, không dùng SOLID)."""
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    insert_ordered(element_pr, shd)


def paragraph_borders(paragraph, sides: dict[str, int], color: str, size: int = 4) -> None:
    """Viền đoạn văn; sides = {cạnh: khoảng cách tới chữ (pt)}. Các đoạn liền nhau cùng viền
    được Word gộp thành một khung (dùng cho khối mã)."""
    borders = OxmlElement("w:pBdr")
    for side in ("top", "left", "bottom", "right"):
        if side in sides:
            edge = OxmlElement(f"w:{side}")
            edge.set(qn("w:val"), "single")
            edge.set(qn("w:sz"), str(size))
            edge.set(qn("w:space"), str(sides[side]))
            edge.set(qn("w:color"), color)
            borders.append(edge)
    insert_ordered(paragraph._element.get_or_add_pPr(), borders)


def add_inline(paragraph, text: str, size=None, base_bold=False, base_italic=False) -> None:
    """Đoạn chữ có **đậm**, *nghiêng* và `mã` theo cú pháp Markdown."""
    for token in INLINE_TOKEN.split(text):
        if not token:
            continue
        if token.startswith("**") and token.endswith("**") and len(token) > 4:
            add_inline(paragraph, token[2:-2], size, True, base_italic)
        elif token.startswith("`") and token.endswith("`") and len(token) > 2:
            run = paragraph.add_run(token[1:-1])
            set_run_font(run, CODE_FONT, size=Pt((size.pt if size else BODY_SIZE.pt) - 1.5),
                         bold=base_bold, italic=False, color=RGBColor(0x24, 0x29, 0x2F))
            shade(run._element.get_or_add_rPr(), "EEF1F4")
        elif token.startswith("*") and token.endswith("*") and len(token) > 2:
            add_inline(paragraph, token[1:-1], size, base_bold, True)
        else:
            run = paragraph.add_run(token)
            set_run_font(run, BODY_FONT, size=size, bold=base_bold or None, italic=base_italic or None)


def add_field(paragraph, instruction: str, placeholder: str = "") -> None:
    """Chèn field Word (PAGE, TOC...) vào đoạn văn."""
    def fld_char(kind: str):
        run = paragraph.add_run()
        char = OxmlElement("w:fldChar")
        char.set(qn("w:fldCharType"), kind)
        run._element.append(char)
        return run

    fld_char("begin")
    instr_run = paragraph.add_run()
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {instruction} "
    instr_run._element.append(instr)
    fld_char("separate")
    if placeholder:
        set_run_font(paragraph.add_run(placeholder), BODY_FONT, size=Pt(10), color=MUTED)
    fld_char("end")


def bottom_border(paragraph, color: str = "1F3864", size: int = 12) -> None:
    paragraph_borders(paragraph, {"bottom": 4}, color, size)


# ======================================================================
# Thiết lập tài liệu
# ======================================================================

def setup_document(header_text: str) -> Document:
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21.0), Cm(29.7)       # A4
    section.top_margin, section.bottom_margin = Cm(2.5), Cm(2.5)
    section.left_margin, section.right_margin = Cm(3.0), Cm(2.0)
    section.header_distance = section.footer_distance = Cm(1.2)

    normal = doc.styles["Normal"]
    normal.font.name = BODY_FONT
    normal.font.size = BODY_SIZE
    r_pr = normal.element.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        r_fonts.set(qn(attr), BODY_FONT)
    lang = OxmlElement("w:lang")
    lang.set(qn("w:val"), "vi-VN")
    r_pr.append(lang)
    normal.paragraph_format.line_spacing = 1.25
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.widow_control = True      # không để một dòng lẻ ở đầu/cuối trang

    zoom = doc.settings.element.find(qn("w:zoom"))    # template mặc định thiếu thuộc tính bắt buộc
    if zoom is not None and zoom.get(qn("w:percent")) is None:
        zoom.set(qn("w:percent"), "100")

    for name, size, space_before in (("Heading 1", 15, 16), ("Heading 2", 13.5, 10), ("Heading 3", 13, 8)):
        style = doc.styles[name]
        style.font.name = BODY_FONT
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.italic = False
        style.font.color.rgb = PRIMARY
        h_fonts = style.element.get_or_add_rPr().find(qn("w:rFonts"))
        if h_fonts is None:
            h_fonts = OxmlElement("w:rFonts")
            style.element.get_or_add_rPr().insert(0, h_fonts)
        for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
            h_fonts.set(qn(attr), BODY_FONT)
        for theme_attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            if h_fonts.get(qn(theme_attr)) is not None:
                del h_fonts.attrib[qn(theme_attr)]
        style.paragraph_format.space_before = Pt(space_before)
        style.paragraph_format.space_after = Pt(6)
        style.paragraph_format.keep_with_next = True

    # Trang bìa không có đầu trang / số trang
    section.different_first_page_header_footer = True
    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    set_run_font(header.add_run(header_text), BODY_FONT, size=Pt(9.5), italic=True, color=MUTED)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_field(footer, "PAGE", "1")
    return doc


# ======================================================================
# Trang bìa và mục lục
# ======================================================================

def parse_front(front: str) -> tuple[str, str, list[tuple[str, str]]]:
    kind, title, meta = "", "", []
    for line in front.splitlines():
        line = line.strip()
        if line.startswith("## "):
            title = line[3:].strip()
        elif line.startswith("# "):
            kind = line[2:].strip()
        else:
            match = META_LINE.match(line)
            if match:
                meta.append((match["key"].strip(), match["value"].strip()))
    return kind, title, meta


def centered(doc: Document, text: str, size: float, bold=False, color=None, space_after=0, italic=False):
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_after = Pt(space_after)
    set_run_font(paragraph.add_run(text), BODY_FONT, size=Pt(size), bold=bold, italic=italic, color=color)
    return paragraph


def add_cover(doc: Document, kind: str, title: str, meta: list[tuple[str, str]]) -> None:
    centered(doc, UNIVERSITY, 14, bold=True, space_after=2)
    school = centered(doc, SCHOOL, 13, bold=True, space_after=0)
    bottom_border(school)
    for _ in range(5):
        doc.add_paragraph()
    centered(doc, kind, 22, bold=True, color=PRIMARY, space_after=14)
    title_paragraph = centered(doc, title, 16, bold=True, space_after=0)
    title_paragraph.paragraph_format.line_spacing = 1.25
    for _ in range(4):
        doc.add_paragraph()

    time_text = next((value for key, value in meta if key.lower().startswith("thời gian")), "")
    rows = [(key, value) for key, value in meta if not key.lower().startswith("thời gian")]
    table = doc.add_table(rows=len(rows), cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for row, (key, value) in zip(table.rows, rows):
        widths = (Cm(5.2), Cm(9.8))
        for cell, width in zip(row.cells, widths):
            cell.width = width
        key_paragraph = row.cells[0].paragraphs[0]
        set_run_font(key_paragraph.add_run(key + ":"), BODY_FONT, size=Pt(13), bold=True)
        value_paragraph = row.cells[1].paragraphs[0]
        set_run_font(value_paragraph.add_run(value), BODY_FONT, size=Pt(13))
    for _ in range(7):
        doc.add_paragraph()
    date_text = f"{CITY}, {time_text[0].lower() + time_text[1:]}" if time_text else CITY
    centered(doc, date_text, 13, italic=True)
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def add_toc(doc: Document, headings: list[tuple[int, str]]) -> None:
    """Mục lục là field TOC; Word tự cập nhật số trang khi mở file (updateFields)."""
    centered(doc, "MỤC LỤC", 15, bold=True, color=PRIMARY, space_after=10)
    first = doc.add_paragraph()
    add_field_multi(doc, first, 'TOC \\o "1-2" \\h \\z \\u', headings)
    settings = doc.settings.element
    if settings.find(qn("w:updateFields")) is None:
        update = OxmlElement("w:updateFields")
        update.set(qn("w:val"), "true")
        settings.insert_element_before(update, *SETTINGS_AFTER_UPDATE_FIELDS)
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


def add_field_multi(doc: Document, first, instruction: str, headings: list[tuple[int, str]]) -> None:
    """Field TOC có kết quả tạm là danh sách tiêu đề (hiện đúng cả khi chưa cập nhật field)."""
    def fld(paragraph, kind: str) -> None:
        char = OxmlElement("w:fldChar")
        char.set(qn("w:fldCharType"), kind)
        paragraph.add_run()._element.append(char)

    fld(first, "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {instruction} "
    first.add_run()._element.append(instr)
    fld(first, "separate")
    paragraphs = [first] + [doc.add_paragraph() for _ in headings[1:]]
    for paragraph, (level, text) in zip(paragraphs, headings):
        paragraph.paragraph_format.left_indent = Cm(0.8 * (level - 1))
        paragraph.paragraph_format.space_after = Pt(2)
        set_run_font(paragraph.add_run(text), BODY_FONT, size=Pt(12.5), bold=(level == 1))
    fld(paragraphs[-1], "end")


# ======================================================================
# Chuyển nội dung Markdown sang Word
# ======================================================================

def split_row(line: str) -> list[str]:
    cells = line.strip().strip("|").split("|")
    return [cell.strip() for cell in cells]


TABLE_FONT_PT = 11.0
CELL_PADDING_CM = 0.45                      # lề trái + phải mặc định của ô (~0,38 cm) + dự phòng
PT_TO_CM = 2.54 / 72


def measure_cell(text: str, bold: bool) -> tuple[float, float]:
    """Ước lượng (bề rộng cả ô trên một dòng, bề rộng từ dài nhất) theo cm.

    Hệ số em/ký tự hiệu chỉnh theo Times New Roman; từ ngắn nhiều chữ hoa (QoS, Worker) rộng hơn
    trung bình nên bề rộng tối thiểu dùng hệ số lớn hơn. Mã (Consolas) tính 0,6 em cho an toàn."""
    full = longest = 0.0
    for token in INLINE_TOKEN.split(text):
        if not token:
            continue
        if token.startswith("`") and token.endswith("`") and len(token) > 2:
            content, size, avg, word = token[1:-1], TABLE_FONT_PT - 1.5, 0.60, 0.60
        else:
            is_bold = bold or token.startswith("**")
            content = token.strip("*")
            size, avg, word = TABLE_FONT_PT, (0.49 if is_bold else 0.46), (0.62 if is_bold else 0.58)
        em_cm = size * PT_TO_CM
        full += len(content) * avg * em_cm
        for piece in content.split():
            longest = max(longest, len(piece) * word * em_cm)
    return full, longest


def column_widths(rows: list[list[str]], total_cm: float = TEXT_WIDTH_CM) -> list[float]:
    """Chia bề rộng cột theo lượng chữ, nhưng cột nào cũng đủ chứa từ dài nhất (không bẻ đôi
    'Retain' thành 'Reta/in') và cột nhãn ngắn không xuống dòng giữa cụm từ khi còn đủ chỗ."""
    columns = len(rows[0])
    minimum, preferred = [0.0] * columns, [0.0] * columns
    for row_index, row in enumerate(rows):
        for col in range(columns):
            full, longest = measure_cell(row[col] if col < len(row) else "", bold=(row_index == 0))
            minimum[col] = max(minimum[col], longest + CELL_PADDING_CM)
            preferred[col] = max(preferred[col], full + CELL_PADDING_CM, minimum[col])
    if sum(minimum) >= total_cm:                         # quá chật: thu nhỏ theo tỉ lệ
        return [width * total_cm / sum(minimum) for width in minimum]

    floor = list(minimum)
    if sum(preferred) > total_cm:                        # cột nhãn ngắn (vd. "Kết quả tra cứu")
        trial = [pref if pref <= 0.22 * total_cm else low for pref, low in zip(preferred, minimum)]
        if sum(trial) <= total_cm:
            floor = trial

    # "Đổ nước": mọi cột co giãn cùng một tỉ lệ so với lượng chữ, cột nào xuống dưới mức sàn
    # thì giữ ở mức sàn rồi chia lại phần còn lại cho các cột khác.
    fixed: set[int] = set()
    while True:
        free = [col for col in range(columns) if col not in fixed]
        budget = total_cm - sum(floor[col] for col in fixed)
        if not free or budget <= 0:
            return [width * total_cm / sum(floor) for width in floor]
        scale = budget / sum(preferred[col] for col in free)
        below = {col for col in free if preferred[col] * scale < floor[col]}
        if not below:
            return [floor[col] if col in fixed else preferred[col] * scale for col in range(columns)]
        fixed |= below


def add_table(doc: Document, rows: list[list[str]]) -> None:
    header, body = rows[0], rows[1:]
    columns = len(header)
    table = doc.add_table(rows=1 + len(body), cols=columns)
    table.style = doc.styles["Table Grid"]
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False

    widths = column_widths(rows)
    for index, column in enumerate(table.columns):
        column.width = Cm(widths[index])

    # "Chống hàng mồ côi" cho bảng: tiêu đề + 2 hàng đầu và 2 hàng cuối luôn đi liền nhau, nên bảng
    # chỉ ngắt trang khi mỗi phần còn ít nhất 2 hàng dữ liệu (bảng 3 hàng trở xuống không bị ngắt).
    last = len(body)
    keep_rows = {0, 1, last - 1} - {last}
    for row_index, cells in enumerate([header] + body):
        row = table.rows[row_index]
        tr_pr = row._tr.get_or_add_trPr()
        tr_pr.append(OxmlElement("w:cantSplit"))         # một hàng không bị cắt ngang qua hai trang
        for col_index in range(columns):
            cell = row.cells[col_index]
            cell.width = Cm(widths[col_index])
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.line_spacing = 1.1
            paragraph.paragraph_format.keep_with_next = row_index in keep_rows
            text = cells[col_index] if col_index < len(cells) else ""
            add_inline(paragraph, text, size=Pt(TABLE_FONT_PT), base_bold=(row_index == 0))
            if row_index == 0:
                shade(cell._element.get_or_add_tcPr(), TABLE_HEADER_FILL)
    # Lặp lại hàng tiêu đề nếu bảng sang trang
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    table.rows[0]._tr.get_or_add_trPr().append(repeat)
    doc.add_paragraph().paragraph_format.space_after = Pt(0)


def add_code_block(doc: Document, lines: list[str]) -> None:
    """Khối mã: mỗi dòng một đoạn cùng nền và viền mảnh, Word gộp thành một khung có lề trong.
    keep_with_next giữ cả khối trên cùng một trang."""
    last = len(lines) - 1
    for index, line in enumerate(lines):
        paragraph = doc.add_paragraph()
        fmt = paragraph.paragraph_format
        fmt.space_before = Pt(6) if index == 0 else Pt(0)
        fmt.space_after = Pt(8) if index == last else Pt(0)
        fmt.line_spacing = 1.0
        fmt.left_indent = Cm(0.25)
        fmt.right_indent = Cm(0.1)
        fmt.keep_with_next = index < last
        fmt.keep_together = True
        paragraph_borders(paragraph, {"top": 4, "left": 6, "bottom": 4, "right": 6}, "D0D7DE")
        shade(paragraph._element.get_or_add_pPr(), CODE_FILL)
        set_run_font(paragraph.add_run(line if line else " "), CODE_FONT, size=Pt(9.5),
                     color=RGBColor(0x24, 0x29, 0x2F))


def add_image(doc: Document, source: str, markdown_path: Path) -> None:
    image = (markdown_path.parent / source).resolve()
    if not image.is_file():
        print(f"  [CẢNH BÁO] Không thấy hình {source}, bỏ qua")
        return
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.keep_with_next = True
    paragraph.paragraph_format.space_before = Pt(6)
    paragraph.add_run().add_picture(str(image), width=Cm(15.5))


def add_caption(doc: Document, text: str) -> None:
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_after = Pt(10)
    paragraph.paragraph_format.keep_with_next = text.startswith("Bảng")   # tên bảng đặt trên bảng
    add_inline(paragraph, text, size=Pt(11), base_italic=True)


def add_paragraph(doc: Document, text: str, bullet: bool = False) -> None:
    if bullet:
        paragraph = doc.add_paragraph(style="List Bullet")
        paragraph.paragraph_format.space_after = Pt(4)
    else:
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    # Câu dẫn kết thúc bằng dấu hai chấm luôn đi cùng khối ngay sau (bảng, khối mã, danh sách)
    paragraph.paragraph_format.keep_with_next = text.rstrip().endswith(":")
    add_inline(paragraph, text)


def collect_headings(body: str) -> list[tuple[int, str]]:
    headings = []
    in_code = False
    for line in body.splitlines():
        if line.startswith("```"):
            in_code = not in_code
        elif not in_code and line.startswith("### "):
            headings.append((2, line[4:].strip()))
        elif not in_code and line.startswith("## "):
            headings.append((1, line[3:].strip()))
    return headings


def render_body(doc: Document, body: str, markdown_path: Path) -> None:
    lines = body.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index].rstrip()
        stripped = line.strip()
        if not stripped:
            index += 1
            continue
        if stripped.startswith("```"):
            code = []
            index += 1
            while index < len(lines) and not lines[index].strip().startswith("```"):
                code.append(lines[index].rstrip())
                index += 1
            add_code_block(doc, code)
            index += 1
            continue
        if stripped.startswith("|"):
            rows = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                row = lines[index].strip()
                if not re.fullmatch(r"\|?[\s:|-]+\|?", row):       # bỏ dòng phân cách |---|
                    rows.append(split_row(row))
                index += 1
            add_table(doc, rows)
            continue
        if stripped.startswith("### "):
            doc.add_heading(stripped[4:].strip(), level=2)
        elif stripped.startswith("## "):
            doc.add_heading(stripped[3:].strip(), level=1)
        elif IMAGE_LINE.match(stripped):
            add_image(doc, IMAGE_LINE.match(stripped)["src"], markdown_path)
        elif CAPTION_LINE.match(stripped):
            add_caption(doc, CAPTION_LINE.match(stripped)["text"])
        elif stripped.startswith("- "):
            add_paragraph(doc, stripped[2:], bullet=True)
        else:
            add_paragraph(doc, stripped)
        index += 1


def count_words(doc: Document, first_paragraph: int = 0, first_table: int = 0) -> int:
    """Đếm chữ từ đoạn/bảng thứ first_* trở đi (bỏ qua trang bìa và mục lục)."""
    words = sum(len(p.text.split()) for p in doc.paragraphs[first_paragraph:])
    for table in doc.tables[first_table:]:
        for row in table.rows:
            for cell in row.cells:
                words += sum(len(p.text.split()) for p in cell.paragraphs)
    return words


def build_report(markdown_name: str, docx_name: str, with_toc: bool, header_text: str) -> tuple[Path, int]:
    """Sinh một file Word; trả về (đường dẫn, số chữ phần nội dung)."""
    markdown_path = DOCS / markdown_name
    if not markdown_path.is_file():
        raise SystemExit(f"[LỖI] Không tìm thấy {markdown_path.relative_to(ROOT)}")
    text = markdown_path.read_text(encoding="utf-8")
    front, body = text.split(CONTENT_MARKER, 1) if CONTENT_MARKER in text else ("", text)
    kind, title, meta = parse_front(front)

    doc = setup_document(header_text)
    doc.core_properties.title = f"{kind} – {title}" if kind else title
    doc.core_properties.author = "Lê Minh Dũng"
    doc.core_properties.subject = "Đồ án Virtual Campus – Đại học Bách khoa Hà Nội"
    doc.core_properties.language = "vi-VN"

    if kind or title:
        add_cover(doc, kind, title, meta)
    if with_toc:
        add_toc(doc, collect_headings(body))
    body_start = (len(doc.paragraphs), len(doc.tables))
    render_body(doc, body, markdown_path)

    output = DOCS / docx_name
    doc.save(output)
    return output, count_words(doc, *body_start)


def main() -> None:
    print("=" * 64)
    print(" SINH BÁO CÁO WORD – VIRTUAL CAMPUS")
    print("=" * 64)
    created: list[tuple[Path, str]] = []
    for markdown_name, docx_name, with_toc, header_text in REPORTS:
        markdown_path = DOCS / markdown_name
        output, words = build_report(markdown_name, docx_name, with_toc, header_text)
        created.append((markdown_path, ""))
        created.append((output, f"{words} chữ phần nội dung"))
        print(f"  Đã sinh {output.relative_to(ROOT).as_posix()}")

    print("-" * 64)
    print(" XÁC NHẬN CÁC FILE BÁO CÁO:")
    ok = True
    for path, note in created:
        exists = path.is_file() and path.stat().st_size > 0
        ok &= exists
        size_kb = path.stat().st_size / 1024 if exists else 0
        extra = f", {note}" if note else ""
        print(f"  [{'OK' if exists else 'THIẾU'}] {path.relative_to(ROOT).as_posix()} ({size_kb:.1f} KB{extra})")
    print("-" * 64)
    if ok:
        print(" HOÀN TẤT: đã tạo thành công 4 file (2 .md, 2 .docx) trong thư mục docs/.")
    else:
        print(" CÓ LỖI: thiếu file, xem danh sách ở trên.")
        sys.exit(1)


if __name__ == "__main__":
    main()

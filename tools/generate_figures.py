"""
Sinh các hình minh họa cho báo cáo đồ án Virtual Campus (lưu vào docs/hinh/).

    python tools/generate_figures.py

- hinh1_kien_truc.png      Kiến trúc MQTT microservices
- hinh2_dither.png         Lượng tử hóa ảnh về bảng màu bản đồ Minecraft (dùng đúng hàm của halloffame_worker.py)
- hinh3_request_reply.png  Trình tự một yêu cầu khứ hồi /hocphan

Cần: matplotlib, Pillow (và các thư viện mà halloffame_worker.py import: requests, paho-mqtt).
Script chỉ ĐỌC mã nguồn worker, không ghi gì ngoài thư mục docs/hinh/.
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "hinh"
FONT = "DejaVu Sans"            # có đủ dấu tiếng Việt, có sẵn cùng matplotlib
DPI = 200

INK = "#1F2A37"
MUTED = "#5B6675"
LINE = "#8A94A3"
C_SOURCE = ("#F3F4F6", "#9CA3AF")
C_WORKER = ("#E8F1FB", "#3B78C3")
C_BROKER = ("#FFF4E0", "#D98C1F")
C_PLUGIN = ("#E9F6EE", "#2F8F5B")
C_PLAYER = ("#F4ECFB", "#8A5CC2")
PUSH = "#3B78C3"
REQ = "#D98C1F"
MAIN = "#2F8F5B"

plt.rcParams["font.family"] = FONT


def fitted_text(ax, x, y, text, max_width_in, size, **kwargs):
    """Vẽ chữ, tự giảm cỡ chữ (tối thiểu 7pt) cho vừa bề rộng cho phép (đơn vị inch trên hình)."""
    fig = ax.figure
    renderer = fig.canvas.get_renderer()
    artist = ax.text(x, y, text, fontsize=size, **kwargs)
    while size > 7:
        width_in = artist.get_window_extent(renderer=renderer).width / fig.dpi
        if width_in <= max_width_in:
            break
        size -= 0.25
        artist.set_fontsize(size)
    return artist


def box(ax, cx, cy, w, h, lines, colors, size=10.0, radius=0.08):
    """Hộp bo góc; lines = [(chữ, cỡ, đậm)] hoặc một chuỗi."""
    face, edge = colors
    ax.add_patch(FancyBboxPatch((cx - w / 2, cy - h / 2), w, h,
                                boxstyle=f"round,pad=0.015,rounding_size={radius}",
                                facecolor=face, edgecolor=edge, linewidth=1.3))
    if isinstance(lines, str):
        lines = [(line, size, False) for line in lines.split("\n")]
    step = 0.2
    top = cy + step * (len(lines) - 1) / 2
    for i, (text, line_size, bold) in enumerate(lines):
        fitted_text(ax, cx, top - i * step, text, w - 0.12, line_size, ha="center", va="center",
                    color=INK if bold or line_size >= 10 else MUTED, weight="bold" if bold else "normal")


def arrow(ax, x1, y1, x2, y2, color, dashed=False, rad=0.0):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=12,
                                 color=color, linewidth=1.4, linestyle=(0, (4, 3)) if dashed else "-",
                                 connectionstyle=f"arc3,rad={rad}", shrinkA=1, shrinkB=1))


def label(ax, x, y, text, color, size=9.5, ha="center"):
    """Nhãn có nền trắng để đường kẻ phía sau không cắt qua chữ."""
    ax.text(x, y, text, ha=ha, va="center", fontsize=size, color=color,
            bbox=dict(boxstyle="round,pad=0.12", facecolor="white", edgecolor="none"))


def new_canvas(width_in, height_in):
    """Hình vẽ theo đơn vị inch (1 đơn vị trục = 1 inch) để dễ kiểm soát cỡ chữ khi in."""
    fig = plt.figure(figsize=(width_in, height_in), dpi=DPI)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, width_in)
    ax.set_ylim(0, height_in)
    ax.axis("off")
    return fig, ax


def figure_architecture() -> Path:
    # Rộng 8,8 inch, chèn vào Word rộng 15,5 cm: chữ 10pt khi in còn khoảng 7pt
    fig, ax = new_canvas(8.8, 5.3)
    cols = {"src": (0.68, 1.22), "wrk": (2.3, 1.62), "brk": (4.42, 2.0), "plg": (6.58, 1.82), "out": (8.22, 1.02)}
    headers = [("src", "Nguồn dữ liệu"), ("wrk", "Worker Python"), ("brk", "Broker MQTT"),
               ("plg", "Plugin Java"), ("out", "Trong game")]
    for key, text in headers:
        cx, w = cols[key]
        fitted_text(ax, cx, 5.05, text, w + (0.3 if key != "out" else 0.08), 11.5, ha="center", va="center",
                    weight="bold", color=MUTED)

    rows = [3.95, 2.65, 1.35]
    sources = ["RSS\nhust.edu.vn", "API Toolhub\nHocPhan", "API Toolhub\nanhdaidien"]
    workers = [[("Worker RSS", 10.5, True), ("rss_worker.py", 9, False)],
               [("Worker học phần", 10.5, True), ("course_worker.py", 9, False)],
               [("Worker vinh danh", 10.5, True), ("halloffame_worker.py", 9, False)]]
    (sx, sw), (wx, ww) = cols["src"], cols["wrk"]
    for y, source, worker in zip(rows, sources, workers):
        box(ax, sx, y, sw, 0.62, source, C_SOURCE, size=10)
        box(ax, wx, y, ww, 0.62, worker, C_WORKER)
        arrow(ax, sx + sw / 2, y, wx - ww / 2, y, LINE)

    # Broker
    bx, bw = cols["brk"]
    ax.add_patch(FancyBboxPatch((bx - bw / 2, 0.85), bw, 3.75, boxstyle="round,pad=0.015,rounding_size=0.1",
                                facecolor=C_BROKER[0], edgecolor=C_BROKER[1], linewidth=1.3))
    fitted_text(ax, bx, 4.35, "mqtt.toolhub.app:1883", bw - 0.14, 10,
                ha="center", va="center", weight="bold", color=INK)
    fitted_text(ax, bx, 4.08, "ACL: chỉ topic minecraft/#", bw - 0.14, 9, ha="center", va="center", color=MUTED)
    fitted_text(ax, bx, 3.62, "minecraft/hust/v1/…", bw - 0.14, 9.5, ha="center", va="center", color=MUTED,
                style="italic")
    topics = ["news/breaking", "news/board (retained)", "course/req", "course/res/{serverId}",
              "halloffame/req", "halloffame/res/{serverId}"]
    for i, topic in enumerate(topics):
        fitted_text(ax, bx - bw / 2 + 0.14, 3.25 - i * 0.37, "• " + topic, bw - 0.2, 10, ha="left", va="center",
                    color=INK)

    for y in rows:
        arrow(ax, wx + ww / 2, y + 0.1, bx - bw / 2, y + 0.1, PUSH)
    for y in rows[1:]:
        arrow(ax, bx - bw / 2, y - 0.14, wx + ww / 2, y - 0.14, REQ, dashed=True)

    # Plugin
    px, pw = cols["plg"]
    ax.add_patch(FancyBboxPatch((px - pw / 2, 0.85), pw, 3.75, boxstyle="round,pad=0.015,rounding_size=0.1",
                                facecolor=C_PLUGIN[0], edgecolor=C_PLUGIN[1], linewidth=1.3))
    fitted_text(ax, px, 4.35, "VirtualCampus_DungLM", pw - 0.14, 10, ha="center", va="center", weight="bold", color=INK)
    inner_w = pw - 0.28
    box(ax, px, 3.9, inner_w, 0.36, "MqttService", ("#FFFFFF", C_PLUGIN[1]), size=10)
    box(ax, px, 3.38, inner_w, 0.36, "TopicRouter", ("#FFFFFF", C_PLUGIN[1]), size=10)
    arrow(ax, px, 3.72, px, 3.56, C_PLUGIN[1])
    arrow(ax, px, 3.2, px, 3.04, C_PLUGIN[1])
    handlers = ["BreakingNewsHandler", "BoardHandler", "CourseLookupHandler", "HallOfFameHandler"]
    handler_y = [2.83 - i * 0.45 for i in range(4)]
    for y, name in zip(handler_y, handlers):
        box(ax, px, y, inner_w, 0.34, name, ("#FFFFFF", "#7FBF9B"), size=10)
    fitted_text(ax, px, 1.08, "/hocphan, /vinhdanh", pw - 0.14, 9.5, ha="center", va="center", color=REQ)

    arrow(ax, bx + bw / 2, 3.38, px - pw / 2, 3.38, PUSH)
    arrow(ax, px - pw / 2, 1.08, bx + bw / 2, 1.08, REQ, dashed=True)

    # Kết quả trong game
    ox, ow = cols["out"]
    outputs = ["Chat, title\nâm thanh", "Bảng tin 3D", "Thẻ học phần", "Bản đồ ảnh"]
    output_y = [3.95, 3.0, 2.05, 1.1]
    for y, text, hy in zip(output_y, outputs, handler_y):
        box(ax, ox, y, ow, 0.62, text, C_PLAYER, size=10)
        arrow(ax, px + inner_w / 2, hy, ox - ow / 2, y, MAIN)

    legend = [(LINE, "-", "HTTP"), (PUSH, "-", "publish / subscribe"), (REQ, "--", "yêu cầu khứ hồi"),
              (MAIN, "-", "runTask() trên main thread")]
    x = 0.2
    for color, style, text in legend:
        ax.plot([x, x + 0.4], [0.38, 0.38], color=color, linestyle=style, linewidth=1.8)
        artist = ax.text(x + 0.5, 0.38, text, va="center", fontsize=9.5, color=MUTED)
        width = artist.get_window_extent(renderer=fig.canvas.get_renderer()).width / fig.dpi
        x += 0.5 + width + 0.35

    path = OUT / "hinh1_kien_truc.png"
    fig.savefig(path, dpi=DPI, facecolor="white")
    plt.close(fig)
    return path


def figure_dither() -> Path:
    """So sánh cùng một ảnh thử (dải màu mượt) khi lượng tử hóa không dither và dither Floyd–Steinberg."""
    import numpy as np
    from PIL import Image

    sys.dont_write_bytecode = True          # không sinh __pycache__ trong python-worker/
    sys.path.insert(0, str(ROOT / "python-worker"))
    import halloffame_worker as worker      # dùng đúng bảng màu và hàm của worker

    size = 128
    x = np.linspace(0, 1, size)
    y = np.linspace(0, 1, size)
    xx, yy = np.meshgrid(x, y)
    # Dải màu kiểu chân dung: da người ở giữa, nền chuyển xanh - tím, sáng dần từ trên xuống
    cx, cy = 0.5, 0.48
    r = np.sqrt((xx - cx) ** 2 + ((yy - cy) * 0.85) ** 2)
    face = np.clip(1 - (r / 0.34) ** 2, 0, 1)[..., None]
    skin = np.array([236, 188, 160]) * (0.78 + 0.22 * (1 - yy))[..., None]
    bg = np.stack([60 + 120 * xx, 110 + 60 * yy, 190 - 40 * xx], axis=-1)
    rgb = (face * skin + (1 - face) * bg).clip(0, 255).astype("uint8")
    original = Image.fromarray(rgb, "RGB")

    plain = worker.preview_image(worker.to_map_bytes(original, dither=False))
    dithered = worker.preview_image(worker.to_map_bytes(original, dither=True))

    fig, axes = plt.subplots(1, 3, figsize=(8.8, 3.35))
    titles = ["Ảnh gốc 128×128", "Lượng tử hóa, không dither", "Floyd–Steinberg (worker dùng)"]
    for axis, image, title in zip(axes, [original, plain, dithered], titles):
        axis.imshow(image, interpolation="nearest")
        axis.set_title(title, fontsize=10.5, color=INK, pad=6)
        axis.set_xticks([])
        axis.set_yticks([])
        for spine in axis.spines.values():
            spine.set_color("#C9CED6")
    fig.tight_layout()
    path = OUT / "hinh2_dither.png"
    fig.savefig(path, dpi=DPI, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def figure_request_reply() -> Path:
    fig, ax = new_canvas(8.8, 6.2)
    names = ["Người chơi", "Plugin\n(main thread)", "Plugin\n(luồng MQTT)", "Broker", "Worker\nhọc phần",
             "API Toolhub"]
    colors = [C_PLAYER, C_PLUGIN, C_PLUGIN, C_BROKER, C_WORKER, C_SOURCE]
    xs = [0.74 + i * 1.464 for i in range(6)]
    top, bottom = 5.55, 1.0
    for x, name, col in zip(xs, names, colors):
        box(ax, x, 5.82, 1.3, 0.5, [(line, 10, True) for line in name.split("\n")], col)
        ax.plot([x, x], [top, bottom], color="#C9CED6", linewidth=1.1, linestyle=(0, (3, 3)), zorder=0)
    P, M, T, B, W, A = xs
    steps = [
        (P, M, "/hocphan IT3100", INK, False),
        (M, M, "track(reqId), hẹn giờ 10 s", MAIN, False),
        (M, B, "publish course/req", REQ, False),
        (B, W, "giao yêu cầu", REQ, False),
        (W, A, "GET HocPhan?search=…", LINE, False),
        (A, W, "JSON", LINE, True),
        (W, W, "chọn mã khớp, lưu cache", PUSH, False),
        (W, B, "publish course/res/{serverId}", PUSH, False),
        (B, T, "giao phản hồi", PUSH, False),
        (T, T, "claim(reqId), dựng thẻ", MAIN, False),
        (T, M, "runTask()", MAIN, False),
        (M, P, "thẻ học phần", INK, True),
    ]
    y = 5.2
    for x1, x2, text, color, dashed in steps:
        if x1 == x2:
            ax.add_patch(FancyArrowPatch((x1, y + 0.06), (x1, y - 0.2), arrowstyle="-|>", mutation_scale=10,
                                         color=color, linewidth=1.3, connectionstyle="arc3,rad=-1.3"))
            label(ax, x1 + 0.2, y - 0.07, text, color, ha="left")
            y -= 0.42
        else:
            arrow(ax, x1, y, x2, y, color, dashed=dashed)
            label(ax, (x1 + x2) / 2, y + 0.13, text, color)
            y -= 0.36
    ax.add_patch(FancyBboxPatch((0.15, 0.12), 8.5, 0.72, boxstyle="round,pad=0.015,rounding_size=0.06",
                                facecolor="#FFF7F7", edgecolor="#E3A0A0", linewidth=1.0))
    ax.text(4.4, 0.48, "Hết 10 giây chưa có phản hồi: bộ hẹn giờ trên main thread gọi claim(reqId) trước và báo lỗi.\n"
            "Phản hồi đến sau thấy null và bị bỏ qua, nên người chơi chỉ nhận đúng một thông báo.",
            ha="center", va="center", fontsize=9.5, color="#9B3B3B", linespacing=1.45)
    path = OUT / "hinh3_request_reply.png"
    fig.savefig(path, dpi=DPI, facecolor="white")
    plt.close(fig)
    return path


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for build in (figure_architecture, figure_dither, figure_request_reply):
        print("Đã tạo", build().relative_to(ROOT))


if __name__ == "__main__":
    main()

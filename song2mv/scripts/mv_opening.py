"""Optional opening title and context, timed on the song timeline."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from mv import frame, integer

SCALE = 4


def _ink(name, text, font, width, *, stroke_width=0):
    if not isinstance(text, str) or not text.strip() or text.splitlines() != [text]:
        raise ValueError(f"opening.{name} 必须是非空单行文字")
    missing = bytes(font.getmask("\uffff"))
    too_long = f"opening.{name} 超出片头安全区，请精简文字或改用较窄的字体"
    # Measure tracked glyphs on one baseline, then trim the actual ink bearings.
    pen = left = top = right = bottom = 0
    glyphs = []
    for ch in text.strip():
        if not ch.isspace() and bytes(font.getmask(ch)) == missing:
            raise ValueError(f"opening.{name} 字体缺字 {ch!r}，请更换字体或检查字体索引")
        x = round(pen)
        a, b, c, d = font.getbbox(ch, anchor="ls", stroke_width=stroke_width)
        left, top = min(left, x + a), min(top, b)
        right, bottom = max(right, x + c), max(bottom, d)
        if right - left > width * SCALE + 2 * font.size:
            raise ValueError(too_long)
        glyphs.append((x, ch))
        pen += font.getlength(ch) + font.size * (-.30 if ch in "，。" else .06)
    mask = Image.new("L", (right - left, bottom - top))
    draw = ImageDraw.Draw(mask)
    for x, ch in glyphs:
        draw.text((x - left, -top), ch, fill=255, font=font, anchor="ls",
                  stroke_width=stroke_width, stroke_fill=255)
    bounds = mask.getbbox()
    if not bounds:
        raise ValueError(f"opening.{name} 未显示任何文字，请检查字体和内容")
    mask = mask.crop(bounds)
    if mask.width > width * SCALE:
        raise ValueError(too_long)
    size = tuple(max(1, round(n / SCALE)) for n in mask.size)
    return mask.resize(size, Image.Resampling.LANCZOS)


def prepare_opening(d):
    """Return (start, end_exclusive, paint) or None. Paint updates a PIL RGB frame."""
    opt = d.get("opening")
    if opt is None:
        return None
    if not isinstance(opt, dict) or "end" not in opt:
        raise ValueError("opening 应为包含 end 的对象")
    fps, w, h = d["fps"], d["width"], d["height"]
    start, end = frame(opt.get("start", 0), fps), frame(opt["end"], fps)
    if not 0 <= start < end <= d["end"] - d.get("black_tail", 0):
        raise ValueError("opening 起止时码须递增且在有效画面内")
    if d["cues"] and end > d["cues"][0][0]:
        raise ValueError("opening.end 不得晚于首句歌词起点")
    limit = (end - start - 1) // 2
    fade = integer(opt.get("fade_frames", min(fps, limit)), "opening.fade_frames")
    if fade > limit:
        raise ValueError("opening.fade_frames 过长，淡入淡出之间须保留至少一帧")

    def load_font(key, ratio):
        path = opt.get(key)
        if not isinstance(path, str) or not path.strip():
            raise ValueError(f"请设置 opening.{key} 为本地字体文件")
        path = (d["root"] / Path(path).expanduser()).resolve()
        if not path.is_file():
            raise ValueError(f"opening.{key} 文件不存在 {path}")
        index = integer(opt.get(key + "_index", 0), f"opening.{key}_index")
        try:
            with path.open("rb") as source:
                return ImageFont.truetype(source, round(h * ratio * SCALE), index=index)
        except (OSError, OverflowError) as e:
            raise ValueError(f"无法加载 opening.{key}，请检查文件及 {key}_index") from e

    rows = [("title", .759, load_font("title_font", .124), (255, 248, 229))]
    body = [key for key in ("intro", "summary") if key in opt]
    if body:
        font = load_font("body_font", .0375)
        centers = (.8625, .92) if len(body) == 2 else (.876,)
        rows.extend((key, cy, font, (255, 253, 242)) for key, cy in zip(body, centers))
    layers = []
    x, bottom = round(w * .0516), 0
    for name, cy, font, color in rows:
        mask = _ink(name, opt.get(name, d["title"]), font, round(w * .88))
        y = round(h * cy) - mask.height // 2
        if y < bottom or y + mask.height > h:
            raise ValueError(f"opening.{name} 文字重叠或越界，请更换字体")
        layers.append((x, y, mask, color))
        bottom = y + mask.height

    def paint(image, t):
        if not start <= t < end:
            return image
        weight = min(1, (t - start) / fade, (end - 1 - t) / fade) if fade else 1
        alpha = weight * weight * (3 - 2 * weight)
        if alpha:
            for x, y, mask, color in layers:
                image.paste(color, (x, y), mask if alpha == 1 else mask.point(lambda a: a * alpha))
        return image

    return start, end, paint

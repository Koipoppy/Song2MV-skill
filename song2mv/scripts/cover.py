"""Typeset a standalone MV cover on a still or zero-based video frame."""
import argparse
from pathlib import Path

import av
from PIL import Image, ImageFont, ImageOps

from mv_opening import SCALE, _ink


def background(path, frame):
    if frame is None:
        with Image.open(path) as im:
            return ImageOps.exif_transpose(im).convert("RGB")
    if frame < 0:
        raise ValueError("原片帧号从 0 开始")
    with av.open(str(path)) as stream:
        for i, picture in enumerate(stream.decode(video=0)):
            if i == frame:
                return picture.to_image()
    raise ValueError(f"原片中找不到帧 {frame}")


def compose(base, mask, color, width):
    if not 0 < width < 1:
        raise ValueError("片名宽度比例必须在 0 和 1 之间")
    bounds = mask.point(lambda a: 255 if a > 10 else 0).getbbox()
    if not bounds:
        raise ValueError("没有可见片名")
    mask = mask.crop(bounds)
    ratio = min(base.width * width / mask.width, base.height * .24 / mask.height)
    size = tuple(max(1, round(x * ratio)) for x in mask.size)
    mask = mask.resize(size, Image.Resampling.LANCZOS)
    xy = tuple((a - b) // 2 for a, b in zip(base.size, size))
    result = base.copy()
    result.paste(color, xy, mask)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--frame", type=int, help="zero-based frame in an uncaptioned clip")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--lettering", type=Path, help="transparent title artwork")
    modes.add_argument("--font", type=Path)
    parser.add_argument("--title")
    parser.add_argument("--embolden", type=float, default=0,
                        help="extra stroke thickness in em, for --font only (e.g. 0.024)")
    parser.add_argument("--width", type=float, default=.42)
    parser.add_argument("--color", required=True, help="RRGGBB")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".png":
        parser.error("输出必须为新的 PNG 文件")
    if bool(args.font) != bool(args.title):
        parser.error("--font 与 --title 配套使用，透明字层只需 --lettering")
    if args.lettering and args.embolden:
        parser.error("--embolden 只用于 --font，透明字层保留原字重")
    if not 0 <= args.embolden <= .06:
        parser.error("--embolden 须在 0 至 0.06 之间，单位为 em")
    try:
        color = tuple(bytes.fromhex(args.color.removeprefix("#")))
        if len(color) != 3:
            parser.error("颜色格式为 RRGGBB")
        base = background(args.source, args.frame)
        if args.lettering:
            with Image.open(args.lettering) as layer:
                mask = layer.convert("RGBA").getchannel("A")
            if mask.getextrema()[0] > 10:
                parser.error("字层需要透明背景")
        else:
            with args.font.open("rb") as source:
                font = ImageFont.truetype(source, 192 * SCALE)
            # Expand both sides at the oversampled font size before measuring the title.
            stroke = round(font.size * args.embolden / 2)
            mask = _ink("title", args.title, font, 192 * (len(args.title) + 1),
                        stroke_width=stroke)
        result = compose(base, mask, color, args.width)
        with args.output.open("xb") as out:
            result.save(out, format="PNG", icc_profile=base.info.get("icc_profile"))
        print(args.output, *result.size)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

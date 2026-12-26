"""Native-size edits with optional dissolves, titles, timed lyrics and shot review."""
from __future__ import annotations

import csv
import heapq
import itertools
import math
import re
import tempfile
from contextlib import ExitStack, closing
from fractions import Fraction
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from mv import stamp
from mv_opening import prepare_opening
from scan import summarize

MOVIES = ("master.mp4", "review.mp4")


def sequence(folder):
    # Lexicographic sort would put frame 10 before frame 2.
    numbered = []
    for p in folder.iterdir():
        if p.suffix.lower() == ".png" and p.is_file():
            key = re.search(r"(\d+)\D*$", p.stem)
            if not key:
                raise ValueError(f"PNG 名称缺少帧号 {p.name}")
            numbered.append((int(key[1]), p))
    numbered.sort()
    if any(b[0] != a[0] + 1 for a, b in zip(numbered, numbered[1:])):
        raise ValueError(f"PNG 帧序列缺帧或编号重复 {folder}")
    return [p for _, p in numbered]


def frames(s, d):
    path = s["take"]
    start, count = s["in_frame"], s["source_frames"]
    shape = (d["width"], d["height"])

    def size(actual):
        if actual != shape:
            raise ValueError(f"{s['id']} 原片 {actual} 与画幅 {shape} 不符，请重新生成或另行准备等尺寸镜头")

    if path.is_dir():
        files = sequence(path)
        if start + count > len(files):
            raise ValueError(f"{s['id']} PNG 不足，需要至少 {start + count} 帧，实有 {len(files)}")
        for p in files[start:start + count]:
            with Image.open(p) as im:
                size(im.size)
                if im.mode != "RGB":
                    raise ValueError(f"请先将 {p.name} 转成无透明通道的 8 位 RGB")
                yield np.array(im)
    else:
        with av.open(str(path)) as c:
            if not c.streams.video:
                raise ValueError(f"{path} 没有视频轨")
            v = c.streams.video[0]
            size((v.codec_context.width, v.codec_context.height))
            if v.average_rate != d["fps"]:
                raise ValueError(f"{s['id']} 需要 {d['fps']} fps，实为 {v.average_rate}")
            v.codec_context.thread_count = 4
            first = None
            used = 0
            for j, f in enumerate(itertools.islice(c.decode(video=0), start + count)):
                size((f.width, f.height))
                if f.pts is None:
                    raise ValueError(f"{s['id']} 缺少视频帧时码")
                if first is None:
                    first = f.pts
                if abs((f.pts - first) * f.time_base * d["fps"] - j) > Fraction(1, 10):
                    raise ValueError(f"{s['id']} 时码不连续，请准备恒定帧率原片")
                if j >= start:
                    used += 1
                    yield f.to_ndarray(format="rgb24")
            if used != count:
                raise ValueError(f"{s['id']} 原片不足，入点后需要 {count} 帧，实有 {used}")


def extended(s):
    """Extend the media read only. Nominal shot and lyric times stay fixed."""
    return dict(s, in_frame=s["in_frame"] - s["pre_roll"],
                source_frames=s["source_frames"] + s["pre_roll"] + s["post_roll"])


def dissolve(left, right, position, length):
    # Blend at frame centres. A gentle power curve keeps moonlit midtones visible.
    u = (position + .5) / length
    w = u * (.16 + .84 * u * (3 - 2*u))
    x = (np.arange(256, dtype=np.float32) / 255) ** 1.32
    lut = np.rint(255 * ((1-w)*x[:, None] + w*x[None, :]) ** (1/1.32)).astype(np.uint8)
    return lut[left, right]


def timeline(d):
    """Stream the non-black picture in order, keeping at most two decoders open."""
    shots = d["shots"]
    with ExitStack() as stack:
        previous = None
        for i, s in enumerate(shots):
            take = extended(s)
            current = stack.enter_context(closing(frames(take, d)))
            incoming = s["dissolve_frames"]
            outgoing = shots[i+1]["dissolve_frames"] if i+1 < len(shots) else 0
            for k in range(incoming):
                yield dissolve(next(previous), next(current), k, incoming)
            if previous is not None:
                previous.close()
            yield from itertools.islice(current, take["source_frames"] - incoming - outgoing)
            previous = current


def overlay(d, text, badge=False):
    """Rasterize once per cue, return a bounded RGB sprite and alpha mask."""
    w, h = d["width"], d["height"]
    scale = 3
    px = max(9, round(min(h * .053, w * .043))) if badge else d["font_size"]
    if badge:
        font = ImageFont.load_default(size=px * scale)
    else:
        if not d["font"]:
            raise ValueError("有歌词时请设置 font，指向覆盖歌词字符的字体文件")
        font = ImageFont.truetype(str(d["font"]), px * scale, index=d["font_index"])
        missing = bytes(font.getmask("\uffff"))
        for ch in set(text):
            if not ch.isspace() and bytes(font.getmask(ch)) == missing:
                raise ValueError(f"字体缺字 {ch!r}，请更换 font 或检查 font_index")
    pad = round(px * scale * (.38 if badge else .48))
    draw = ImageDraw.Draw(Image.new("L", (1, 1)))
    style = dict(font=font, spacing=round(px * scale * .18), align="center")
    x, y, right, bottom = draw.multiline_textbbox((0, 0), text, **style)
    size = (right - x + pad * 2, bottom - y + pad * 2)
    sw, sh = (math.ceil(n / scale) for n in size)
    left = round(w * .045) if badge else (w - sw) // 2
    top = round(h * .05) if badge else h - sh - round(h * .045)
    if sw > w * (.65 if badge else .94) or sh > h * .43 or top < 0:
        raise ValueError("文字超出安全区，请调整字号、分行或缩短镜号")
    sprite = Image.new("RGBA", size)
    pos = (pad - x, pad - y)
    if badge:
        ImageDraw.Draw(sprite).rounded_rectangle((0, 0, size[0]-1, size[1]-1),
                                                 radius=pad // 2, fill=(11, 17, 22, 214))
    else:
        shadow = Image.new("L", size)
        ImageDraw.Draw(shadow).multiline_text(
            (pos[0], pos[1] + round(px * .12)), text, fill=205,
            stroke_width=max(1, round(px * .13)), **style)
        sprite.putalpha(shadow.filter(ImageFilter.GaussianBlur(px * .14)))
    ImageDraw.Draw(sprite).multiline_text(pos, text, fill=(255, 252, 243), **style)
    sprite = np.array(sprite.resize((sw, sh), Image.Resampling.LANCZOS))
    return (slice(top, top + sh), slice(left, left + sw)), sprite[:, :, :3], sprite[:, :, 3:] / np.float32(255)


def apply(rgb, layer, alpha=1):
    roi, ink, mask = layer
    area = rgb[roi]
    area[:] = np.rint(area + (ink.astype(np.float32) - area) * (mask * alpha))


def badge(s, d):
    return overlay(d, f"{s['id']} / {len(d['shots'])}", True)


def prepare(d):
    if d["info"]["channels"] not in (1, 2):
        raise ValueError("请先提供单声道或立体声混音")
    if d["info"]["rate"] not in av.codec.Codec("aac", "w").audio_rates:
        raise ValueError("请提供 AAC 支持的采样率，例如 44100 或 48000 Hz")
    for s in d["shots"]:
        badge(s, d)
    for _, _, text in d["cues"]:
        overlay(d, text)
    return prepare_opening(d)


def check(d, scan=False):
    prepare(d)
    for s in d["shots"]:
        take = extended(s)
        source = frames(take, d)
        summary = summarize(source, take["in_frame"]) if scan else f"{sum(1 for _ in source)} frames"
        print(f"{s['id']} OK  {summary}", flush=True)


def sound(d, dest):
    """Encode one continuous master from the original recording, ignoring take audio."""
    rate = d["info"]["rate"]
    layout = "mono" if d["info"]["channels"] == 1 else "stereo"
    resampler = av.AudioResampler(format="fltp", layout=layout, rate=rate)
    with av.open(str(d["audio"])) as src, av.open(str(dest), "w", options={"movie_timescale": str(rate)}) as c:
        a = c.add_stream("aac", rate=rate)
        a.codec_context.layout = layout
        a.codec_context.bit_rate = 256000 if layout == "stereo" else 128000
        at = 0
        for block in itertools.chain(src.decode(audio=0), [None]):
            for f in resampler.resample(block):
                f.pts, f.time_base = at, Fraction(1, rate)
                at += f.samples
                c.mux(a.encode(f))
        c.mux(a.encode())
    if at != d["info"]["samples"]:
        raise ValueError("音频重采样前后长度不符")


def video_writer(stack, path, d, crf):
    c = stack.enter_context(av.open(str(path), "w"))
    v = c.add_stream("libx264", rate=d["fps"])
    vc = v.codec_context
    vc.width, vc.height, vc.pix_fmt = d["width"], d["height"], "yuv420p"
    vc.colorspace = vc.color_trc = vc.color_primaries = 1
    vc.color_range = 1
    vc.gop_size = 3 * d["fps"]
    vc.options = dict(crf=str(crf), preset="medium", threads="5", **{"forced-idr": "1"})
    return c, v


def put(writer, rgb, fps, index, key):
    c, v = writer
    vf = av.VideoFrame.from_ndarray(rgb, format="rgb24")
    vf = vf.reformat(format="yuv420p", dst_colorspace="ITU709",
                     src_color_range="JPEG", dst_color_range="MPEG")
    vf.pts, vf.time_base = index, Fraction(1, fps)
    if key:
        vf.pict_type = av.video.frame.PictureType.I
    c.mux(v.encode(vf))


def picture(d, folder, clips, opening=None):
    with ExitStack() as stack:
        source = stack.enter_context(closing(timeline(d)))
        writers = [video_writer(stack, folder / f"v{i}.mp4", d, 12 + 2*i) for i in range(2)]
        if clips:
            (folder / "clips").mkdir()
        cue = iter(d["cues"])
        active = next(cue, None)
        layer = None
        last = d["end"] - d["black_tail"]
        for s in d["shots"]:
            print(f"Editing {s['id']} @ {stamp(s['start_frame'], d['fps'])}", flush=True)
            label = badge(s, d)
            if clips:
                clip_stack = stack.enter_context(ExitStack())
                path = folder / "clips" / f"shot-{s['id']}.mp4"
                clip = video_writer(clip_stack, path, d, 12)
            for t in range(s["start_frame"], s["end_frame"]):
                if t < last:
                    rgb = next(source)
                    if clips:
                        put(clip, rgb, d["fps"], t - s["start_frame"], t == s["start_frame"])
                    fade = min(1, t / d["fade_in"] if d["fade_in"] else 1,
                               (last - 1 - t) / d["fade_out"] if d["fade_out"] else 1)
                    if fade < 1:
                        rgb[:] = np.rint(rgb * np.float32(fade * fade * (3 - 2*fade)))
                else:
                    rgb = np.zeros((d["height"], d["width"], 3), dtype=np.uint8)
                if opening and opening[0] <= t < opening[1]:
                    rgb = np.array(opening[2](Image.fromarray(rgb), t))
                if active and t >= active[1]:
                    active = next(cue, None)
                    layer = None
                if active and active[0] <= t < active[1]:
                    layer = layer or overlay(d, active[2])
                    apply(rgb, layer)
                for i, writer in enumerate(writers):
                    if i:
                        apply(rgb, label)
                    put(writer, rgb, d["fps"], t, t == s["start_frame"])
            if clips:
                clip[0].mux(clip[1].encode())
                clip_stack.close()
        for c, v in writers:
            c.mux(v.encode())


def packets(container, stream):
    return (p for p in container.demux(stream) if p.dts is not None and p.size)


def mux(folder, d, i):
    timescale = math.lcm(d["info"]["rate"], d["fps"])
    options = {"movflags": "+faststart", "movie_timescale": str(timescale)}
    with av.open(str(folder / f"v{i}.mp4")) as video, av.open(str(folder / "song.m4a")) as audio, \
            av.open(str(folder / MOVIES[i]), "w", options=options) as dest:
        v, a = video.streams.video[0], audio.streams.audio[0]
        tv, ta = dest.add_stream_from_template(v), dest.add_stream_from_template(a)
        for p in heapq.merge(packets(video, v), packets(audio, a), key=lambda p: p.dts * p.time_base):
            if p.stream.type == "audio":
                p.duration = min(p.duration, d["info"]["samples"] - p.pts)
                p.stream = ta
            else:
                p.stream = tv
            dest.mux(p)


def verify_audio(left, right):
    """Require the same encoded song and timing, including the final short packet."""
    def track(c):
        for p in packets(c, c.streams.audio[0]):
            yield p.pts * p.time_base, p.duration * p.time_base, bytes(p)

    if len(left.streams.audio) != 1 or len(right.streams.audio) != 1:
        raise ValueError("两版各需一条音轨")
    if any(a != b for a, b in itertools.zip_longest(track(left), track(right))):
        raise ValueError("两版音轨不一致")


def verify(d, folder):
    with ExitStack() as stack:
        files = [stack.enter_context(av.open(str(folder / name))) for name in MOVIES]
        for c in files:
            v, a = c.streams.video[0], c.streams.audio[0]
            if (v.frames, v.average_rate, v.codec_context.width, v.codec_context.height) != (
                    d["end"], d["fps"], d["width"], d["height"]):
                raise ValueError(f"画幅、帧数或帧率不符 {c.name}")
            if a.start_time != 0 or round(a.duration * a.time_base * d["info"]["rate"]) != d["info"]["samples"]:
                raise ValueError(f"原唱长度或起点不符 {c.name}")
            v.codec_context.thread_count = 4
        streams = [c.decode(video=0) for c in files]
        for s in d["shots"]:
            roi, ink, alpha = badge(s, d)
            weight = alpha[:, :, 0]
            y = 16 + ink.astype(np.float32) @ np.array([.2126, .7152, .0722], "f") * (219/255)
            # Compare the rendered badge with the prediction from the same unnumbered frame.
            for t in range(s["start_frame"], s["end_frame"]):
                pair = [next(it, None) for it in streams]
                if any(f is None or f.pts * f.time_base * d["fps"] != t for f in pair):
                    raise ValueError(f"视频时码错误，帧 {t}")
                if t == s["start_frame"] and not all(f.key_frame for f in pair):
                    raise ValueError(f"剪辑点缺少关键帧 {t}")
                orig, marked = [np.frombuffer(f.planes[0], np.uint8).reshape(f.height, -1)[roi] for f in pair]
                predicted = orig * (1-weight) + y*weight
                # One wrong digit can be a tiny fraction of a long label. Check
                # local 2x2 blocks too, allowing for H.264 quantization noise.
                diff = abs(predicted - marked)
                blocks = diff[1:, :] + diff[:-1, :]
                if diff.mean() > 8 or (blocks[:, 1:] + blocks[:, :-1]).max() > 4 * 40:
                    raise ValueError(f"审片编号与镜头 {s['id']} 不符，帧 {t}")
        if any(next(it, None) is not None for it in streams):
            raise ValueError("帧数超过时间线")
    with av.open(str(folder / MOVIES[0])) as left, av.open(str(folder / MOVIES[1])) as right:
        verify_audio(left, right)
    print(f"Verified {d['end']} frames per version, {len(d['shots'])} cuts incl. first, matching audio")


def render(d, dest, clips=False):
    from review import build_review

    if dest.exists():
        raise ValueError(f"请选择尚不存在的新输出目录，保留已审版本 {dest}")
    opening = prepare(d)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        folder = Path(temp)
        sound(d, folder / "song.m4a")
        picture(d, folder, clips, opening)
        for i in range(2):
            mux(folder, d, i)
        verify(d, folder)
        mixes = any(s["dissolve_frames"] for s in d["shots"])
        with (folder / "cuts.csv").open("w", encoding="utf-8-sig", newline="") as out:
            table = csv.writer(out)
            table.writerow(["id", "timeline_in", "timeline_out_exclusive", "source_in",
                            "source_out_exclusive", "black_tail"] +
                           (["pre_handle", "post_handle"] if mixes else []))
            for s in d["shots"]:
                table.writerow([s["id"], s["start_frame"], s["end_frame"], s["in_frame"],
                                s["in_frame"]+s["source_frames"], s["frames"]-s["source_frames"]] +
                               ([s["pre_roll"], s["post_roll"]] if mixes else []))
        if mixes:
            with (folder / "transitions.csv").open("w", encoding="utf-8-sig", newline="") as out:
                table = csv.writer(out)
                table.writerow(["from", "to", "start", "middle", "end_exclusive", "frames", "fps"])
                for a, b in zip(d["shots"], d["shots"][1:]):
                    if b["dissolve_frames"]:
                        cut = b["start_frame"]
                        times = (cut - b["pre_roll"], cut, cut + a["post_roll"])
                        table.writerow([a["id"], b["id"], *(stamp(t, d["fps"]) for t in times),
                                        b["dissolve_frames"], d["fps"]])
        if d["cues"]:
            lines = [f"{i}\n{stamp(a, d['fps'])} --> {stamp(b, d['fps'])}\n{text}\n\n"
                     for i, (a, b, text) in enumerate(d["cues"], 1)]
            (folder / "lyrics.srt").write_text("".join(lines), encoding="utf-8-sig")
        page_plan = d
        if clips:
            page_plan = dict(d, shots=[dict(s, take=folder / "clips" / f"shot-{s['id']}.mp4")
                                       for s in d["shots"]])
        build_review(page_plan, folder / MOVIES[1], folder / "review.html")
        for name in ("song.m4a", "v0.mp4", "v1.mp4"):
            (folder / name).unlink()
        folder.rename(dest)
    print(dest)

"""Frame-accurate song and shot planning. Times belong to the song, never a take."""
from __future__ import annotations

import argparse
import json
import re
from fractions import Fraction
from pathlib import Path

import av


def integer(value, name, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} 必须是至少为 {minimum} 的整数")
    return value


def frame(value, fps):
    """Absolute time in seconds, mm:ss.xxx, hh:mm:ss.xxx or f123 (zero based)."""
    s = str(value).strip()
    if re.fullmatch(r"f\d+", s):
        return int(s[1:])
    if not re.fullmatch(r"(?:\d+:){0,2}\d+(?:[.,]\d+)?", s):
        raise ValueError(f"无效时码 {s!r}")
    parts = s.replace(",", ".").split(":")
    total = Fraction()
    for i, item in enumerate(parts):
        num = Fraction(item)
        if i and num >= 60:
            raise ValueError(f"无效时码 {s!r}")
        total = total * 60 + num
    return round(total * fps)


def stamp(index, fps):
    ms = round(Fraction(index * 1000, fps))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def probe(path):
    """Count decoded samples, including codec delay/trimming, not container time."""
    with av.open(str(path)) as c:
        if not c.streams.audio:
            raise ValueError(f"{path} 没有音轨")
        a = c.streams.audio[0].codec_context
        rate, channels = a.sample_rate, a.channels
        count = 0
        for f in c.decode(audio=0):
            if f.sample_rate != rate or len(f.layout.channels) != channels:
                raise ValueError("原唱中途改变采样率或声道数，请先统一音频格式")
            count += f.samples
    if not count or not rate:
        raise ValueError("音轨为空")
    return dict(samples=count, rate=rate, channels=channels, seconds=round(count / rate, 6))


def read_cues(path, fps, end):
    if not path:
        return []
    text = path.read_text(encoding="utf-8-sig").strip()
    result = []
    suffix = path.suffix.lower()
    if suffix == ".srt":
        for block in re.split(r"\n[ \t]*\n+", text):
            lines = block.splitlines()
            if lines and lines[0].strip().isdigit():
                lines.pop(0)
            if not lines or "-->" not in lines[0]:
                raise ValueError("SRT 缺少时间行")
            start, stop = lines[0].split("-->")
            result.append((frame(start, fps), frame(stop, fps), "\n".join(lines[1:]).strip()))
    elif suffix == ".tsv":
        for line in text.splitlines():
            if line.strip():
                start, stop, body = line.split("\t", 2)
                result.append((frame(start, fps), frame(stop, fps), body.strip()))
    elif suffix == ".lrc":
        entries = []
        for line in text.splitlines():
            line = line.strip()
            if not line or re.fullmatch(r"\[(?:ar|al|ti|by|re|ve|length|au):.*\]", line, re.I):
                continue
            if re.fullmatch(r"\[offset:[+-]?0+\]", line, re.I):
                continue
            tags = re.findall(r"\[(\d+:\d+(?:\.\d+)?)\]", line)
            if not tags or not line.startswith("[" + tags[0] + "]"):
                raise ValueError("仅支持逐行 LRC。请校准非零 offset 或特殊标签，转成 SRT / TSV")
            body = re.sub(r"^(?:\[\d+:\d+(?:\.\d+)?\])+", "", line).strip()
            entries.extend((frame(tag, fps), body) for tag in tags)
        entries.sort()
        for i, (at, body) in enumerate(entries):
            stop = entries[i + 1][0] if i + 1 < len(entries) else end
            if body:
                result.append((at, stop, body))
    else:
        raise ValueError("歌词请使用 UTF-8 SRT、TSV 或逐行 LRC")
    last = 0
    for i, (a, b, body) in enumerate(result, 1):
        if not last <= a < b <= end or not body or len(body.splitlines()) > 2:
            raise ValueError(f"第 {i} 条歌词空白、重叠、越界或超过两行")
        last = b
    if not result:
        raise ValueError("未读到有效歌词")
    return result


def load_plan(path):
    path = Path(path).expanduser().resolve()
    root = path.parent
    data = json.loads(path.read_text(encoding="utf-8-sig"))

    def local(name):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("素材路径必须为非空字符串")
        return (root / Path(name).expanduser()).resolve()

    fps = integer(data.get("fps", 24), "fps", 1)
    width = integer(data["width"], "width", 128)
    height = integer(data["height"], "height", 96)
    if width % 2 or height % 2:
        raise ValueError("H.264 4:2:0 的宽高需要偶数")
    audio = local(data["audio"])
    info = probe(audio)
    end = round(Fraction(info["samples"] * fps, info["rate"]))
    tail = integer(data.get("black_tail", 0), "black_tail")
    fade_in = integer(data.get("fade_in", 0), "fade_in")
    fade_out = integer(data.get("fade_out", 0), "fade_out")
    if fade_in + fade_out > end - tail:
        raise ValueError("淡入、淡出和黑尾超过全曲长度")
    shots, ids = [], set()
    for i, row in enumerate(data["shots"], 1):
        sid = row["id"]
        if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,15}", sid):
            raise ValueError(f"第 {i} 镜请用 1–16 位字母数字、连字符或下划线作镜号")
        if sid.casefold() in ids:
            raise ValueError(f"镜号重复 {sid}")
        ids.add(sid.casefold())
        start = frame(row["at"], fps)
        if start >= end - tail or (not shots and start) or (shots and start <= shots[-1]["start_frame"]):
            raise ValueError(f"镜头 {sid} 入点错误。首镜从 0 开始，后续递增，均应位于有效画面区间")
        n = integer(row.get("dissolve_frames", 0), "dissolve_frames")
        if n and (not shots or n < 2):
            raise ValueError(f"{sid} 叠化须填在后镜上，长度至少 2 帧")
        s = dict(id=sid, start_frame=start, in_frame=integer(row["in_frame"], "in_frame"),
                 dissolve_frames=n, pre_roll=n // 2, post_roll=0,
                 image=local(row["image"]) if row.get("image") else None,
                 last_image=local(row["last_image"]) if row.get("last_image") else None,
                 take=local(row["take"]), motion=str(row.get("motion", "")),
                 description=str(row.get("description", "")))
        if s["in_frame"] < s["pre_roll"]:
            raise ValueError(f"{sid} 叠化需要入点前至少 {s['pre_roll']} 帧，请重选 in_frame 或缩短叠化")
        if n:
            shots[-1]["post_roll"] = n - s["pre_roll"]
        if "seed" in row:
            s["seed"] = integer(row["seed"], "seed")
        shots.append(s)
    if not shots:
        raise ValueError("缺少镜头")
    for i, s in enumerate(shots):
        last = i + 1 == len(shots)
        s["end_frame"] = end if last else shots[i + 1]["start_frame"]
        s["frames"] = s["end_frame"] - s["start_frame"]
        s["source_frames"] = s["frames"] - (tail if last else 0)
        # Both sides of a cut use live motion. No three-way blends or black holds.
        incoming = s["dissolve_frames"] - s["pre_roll"]
        outgoing = 0 if last else shots[i + 1]["pre_roll"]
        if incoming + outgoing > s["source_frames"]:
            raise ValueError(f"{s['id']} 叠化区间重叠或越出有效画面，请缩短叠化")
    lyrics = local(data["lyrics"]) if data.get("lyrics") else None
    return dict(root=root, title=str(data.get("title") or audio.stem), audio=audio,
                info=info, fps=fps, width=width, height=height, end=end, black_tail=tail,
                fade_in=fade_in, fade_out=fade_out, shots=shots, cues=read_cues(lyrics, fps, end),
                opening=data.get("opening"),
                font=local(data["font"]) if data.get("font") else None,
                font_index=integer(data.get("font_index", 0), "font_index"),
                font_size=integer(data.get("font_size", round(min(height * .065, width * .046))),
                                  "font_size", 6))


def main():
    p = argparse.ArgumentParser(description="歌曲量时、校验分镜、原生画幅剪辑和审片")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("probe", help="解码量取歌曲时长").add_argument("audio", type=Path)
    for name, message in (("plan", "计算镜头长度，不要求原片已生成"),
                          ("check", "检查原片尺寸、帧数与字幕"),
                          ("render", "输出两版 MV 及离线反馈页"),
                          ("verify", "重新校验现有成片")):
        arg = sub.add_parser(name, help=message)
        arg.add_argument("plan", type=Path)
        if name == "check":
            arg.add_argument("--scan", action="store_true", help="逐镜报告亮度、相邻帧变化与最大变化位置")
        if name in ("render", "verify"):
            arg.add_argument("--out", type=Path, required=True)
        if name == "render":
            arg.add_argument("--clips", action="store_true", help="为审片页另存无字幕、无声的入选镜头")
    args = p.parse_args()
    if args.cmd == "probe":
        print(json.dumps(probe(args.audio.expanduser().resolve()), ensure_ascii=False))
        return
    d = load_plan(args.plan)
    print(f"{d['title']} | {d['end']} frames @ {d['fps']} fps | "
          f"{d['width']}x{d['height']} | {len(d['shots'])} shots | {len(d['cues'])} cues")
    if args.cmd == "plan":
        print("id\tstart\tend(excl)\tselected\tmin_take_frames\tpre_roll\tpost_roll")
        for s in d["shots"]:
            print(s["id"], s["start_frame"], s["end_frame"], s["source_frames"],
                  s["in_frame"] + s["source_frames"] + s["post_roll"],
                  s["pre_roll"], s["post_roll"], sep="\t")
        return
    from edit import check, render, verify
    if args.cmd == "check":
        check(d, scan=args.scan)
    elif args.cmd == "render":
        render(d, args.out.expanduser().resolve(), clips=args.clips)
    else:
        verify(d, args.out.expanduser().resolve())


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, OSError, RuntimeError, TypeError) as e:
        raise SystemExit(f"song2mv: {e}") from e

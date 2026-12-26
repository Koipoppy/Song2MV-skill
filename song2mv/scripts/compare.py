"""为只替换画面的修订生成本地双屏对照页。使用两版现有编号视频。"""
import argparse
import csv
import json
import os
from pathlib import Path
from urllib.parse import quote

import av

from edit import verify_audio
from mv import load_plan, read_cues


def check_cuts(folder, plan, selected):
    """Check each edit against the same song clock. Only selected source trims may change."""
    with (folder / "cuts.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != len(plan["shots"]):
        raise ValueError(f"{folder} 镜头数量不同")
    for row, shot in zip(rows, plan["shots"]):
        sid = shot["id"]
        if (row["id"] != sid or int(row["timeline_in"]) != shot["start_frame"]
                or int(row["timeline_out_exclusive"]) != shot["end_frame"]
                or int(row.get("pre_handle", 0)) != shot["pre_roll"]
                or int(row.get("post_handle", 0)) != shot["post_roll"]
                or int(row["black_tail"]) != shot["frames"] - shot["source_frames"]):
            raise ValueError(f"{folder} 的 {sid} 镜号、剪口或叠化与清单不一致")
        start = int(row["source_in"])
        if (start < shot["pre_roll"] or int(row["source_out_exclusive"]) - start != shot["source_frames"]
                or (sid not in selected and start != shot["in_frame"])):
            raise ValueError(f"{folder} 的 {sid} 原片选段与修订范围不符")
    lyrics = folder / "lyrics.srt"
    cues = read_cues(lyrics, plan["fps"], plan["end"]) if lyrics.exists() else []
    if cues != plan["cues"]:
        raise ValueError(f"{folder} 歌词或字幕时码已变动")


def pair(plan_path, before, after, ids, target):
    d = load_plan(plan_path)
    wanted = [s.strip() for s in ids.split(",")]
    shots = [dict(id=s["id"], desc=s["description"], a=s["start_frame"], b=s["end_frame"])
             for s in d["shots"] if s["id"] in wanted]
    if len(shots) != len(wanted):
        raise ValueError(f"{d['title']} 请检查镜号是否存在或重复 {ids}")
    old, new = (Path(p).expanduser().resolve() for p in (before, after))
    videos = [p / "review.mp4" for p in (old, new)]
    if videos[0].samefile(videos[1]):
        raise ValueError("两版指向同一个审片视频")
    check_cuts(old, d, wanted)
    check_cuts(new, d, ())
    with av.open(str(videos[0])) as left, av.open(str(videos[1])) as right:
        for c in (left, right):
            if len(c.streams.video) != 1:
                raise ValueError(f"审片视频应有一条视频轨 {c.name}")
            v = c.streams.video[0]
            if (v.frames, v.average_rate, v.width, v.height, v.start_time) != (
                    d["end"], d["fps"], d["width"], d["height"], 0):
                raise ValueError(f"审片视频与时间线不符 {c.name}")
        verify_audio(left, right)

    def relative(path):
        return quote(Path(os.path.relpath(path, target.parent)).as_posix())

    notes = new / "review.html"
    return dict(title=d["title"], fps=d["fps"], end=d["end"], shots=shots,
                urls=[relative(v) for v in videos], notes=relative(notes) if notes.is_file() else "")


def build(pairs, out):
    target = Path(out).expanduser()
    # Normalize Windows short names on both sides before deriving movable links.
    target = target.parent.resolve() / target.name
    if target.suffix.lower() != ".html" or target.exists():
        raise ValueError("请选择新的 .html 文件，保留已有审片页")
    data = [pair(*args, target) for args in pairs]
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    page = Path(__file__).with_suffix(".html").read_text(encoding="utf8")
    target.parent.mkdir(exist_ok=True, parents=True)
    with target.open("x", encoding="utf8") as f:
        f.write(page.replace("@DATA@", payload))
    return target


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pair", action="append", nargs=4, required=True,
                   metavar=("新版清单", "旧输出目录", "新输出目录", "逗号分隔镜号"),
                   help="每首歌一组，镜号保留前导零。可重复")
    p.add_argument("--out", required=True, type=Path, help="新建本地对照页")
    args = p.parse_args()
    try:
        print(build(args.pair, args.out))
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise SystemExit(f"compare: {e}") from e

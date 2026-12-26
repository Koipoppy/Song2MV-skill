"""Offline integration tests. Never upload data or start a generation queue."""
import csv
import json
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import av
import numpy as np
from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / "song2mv" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import comfy_i2v
from edit import check, render, timeline, verify
from mv import frame, load_plan, read_cues


class Project(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "plan.json"
        rate = 48000
        self.samples = rate + 113
        with wave.open(str(self.root / "song.wav"), "wb") as music:
            music.setparams((1, 2, rate, 0, "NONE", "NONE"))
            wavelet = np.sin(2*np.pi*397*np.arange(self.samples)/rate) * 6000
            music.writeframes(wavelet.astype("<i2").tobytes())
        for name in ("a", "b"):
            folder = self.root / name
            folder.mkdir()
            for k in range(16):
                color = (210, 20+k, 30) if name == "a" else (10, 50+k, 220)
                Image.new("RGB", (320, 160), color).save(folder / f"frame_{k}.png")
        self.data = dict(title="渡口</script>", width=320, height=160, fps=24, audio="song.wav",
                         black_tail=2, shots=[
                             dict(id="01", at=0, take="a", image="a/frame_1.png",
                                  motion="风掠过窗帘", in_frame=3),
                             dict(id="02", at="00:00.455", take="b", in_frame=2)])
        self.dest = self.root / "result"

    def plan(self):
        self.path.write_text(json.dumps(self.data), encoding="utf8")
        return load_plan(self.path)

    def test_real_edit(self):
        d = self.plan()
        self.assertEqual(d["end"], 24)
        check(d)
        render(d, self.dest, clips=True)
        verify(d, self.dest)
        with (self.dest / "cuts.csv").open(encoding="utf-8-sig", newline="") as f:
            self.assertEqual(list(csv.reader(f))[1:], [
                ["01", "0", "11", "3", "14", "0"], ["02", "11", "24", "2", "13", "2"]])
        with av.open(str(self.dest / "master.mp4")) as c:
            img = [f.to_ndarray(format="rgb24")[80, 160] for f in c.decode(video=0)]
            self.assertGreater(img[10][0], 185)
            self.assertGreater(img[11][2], 190)
            self.assertLess(img[22].max(), 5)
        with av.open(str(self.dest / "review.mp4")) as c:
            audio = np.concatenate([f.to_ndarray()[0] for f in c.decode(audio=0)])
            with wave.open(str(self.root / "song.wav"), "rb") as src:
                raw = np.frombuffer(src.readframes(self.samples), "<i2")
            self.assertGreater(np.corrcoef(audio[:self.samples], raw)[0, 1], .99)
        with av.open(str(self.dest / "clips/shot-02.mp4")) as c:
            self.assertFalse(c.streams.audio)
            self.assertEqual(c.streams.video[0].frames, 11)
        html = (self.dest / "review.html").read_text(encoding="utf8")
        self.assertIn("clips/shot-02.mp4", html)
        self.assertNotIn("渡口</script>", html)
        self.assertNotIn(str(self.root), html)
        with self.assertRaises(ValueError):
            render(d, self.dest)

    def test_dissolve_and_review(self):
        self.data["shots"][1]["dissolve_frames"] = 4
        d = self.plan()
        check(d, scan=True)
        frames = [p[0, 0].tolist() for p in timeline(d)]
        self.assertEqual(len(frames), 22)
        self.assertEqual(frames[8], [210, 31, 30])
        self.assertEqual(frames[13], [10, 54, 220])
        for i in range(9, 14):
            self.assertLess(frames[i][0], frames[i-1][0])
            self.assertGreater(frames[i][2], frames[i-1][2])
        render(d, self.dest, clips=True)
        with (self.dest / "transitions.csv").open(encoding="utf-8-sig", newline="") as f:
            self.assertEqual(list(csv.reader(f))[1:], [
                ["01", "02", "00:00:00,375", "00:00:00,458", "00:00:00,542", "4", "24"]])
        with (self.dest / "cuts.csv").open(encoding="utf-8-sig", newline="") as f:
            self.assertEqual(list(csv.reader(f))[1:], [
                ["01", "0", "11", "3", "14", "0", "0", "2"],
                ["02", "11", "24", "2", "13", "2", "2", "0"]])
        with av.open(str(self.dest / "master.mp4")) as c:
            rgb = [f.to_ndarray(format="rgb24")[80, 160] for f in c.decode(video=0)]
        self.assertEqual(len(rgb), 24)
        self.assertTrue(all(55 < p[0] < 185 and 75 < p[2] < 200 for p in rgb[10:12]))
        self.assertLess(rgb[22].max(), 5)
        # A video take must use the same motion handles as a PNG sequence.
        d["shots"][0].update(take=self.dest / "master.mp4", in_frame=0)
        self.assertEqual(len(list(timeline(d))), 22)

    def test_opening_then_lyric_across_dissolve(self):
        from test_opening import FONT
        if not FONT:
            self.skipTest("No local test font")
        text = "1\n00:00:00,375 --> 00:00:00,625\nWind\n"
        (self.root / "song.srt").write_text(text, encoding="utf8")
        self.data.update(lyrics="song.srt", font=str(FONT),
                         opening=dict(title="River", title_font=str(FONT), body_font=str(FONT),
                                      intro="Band", summary="A long walk", end="f9", fade_frames=0))
        self.data["shots"][1]["dissolve_frames"] = 4
        render(self.plan(), self.dest, clips=True)
        self.assertEqual((self.dest / "lyrics.srt").read_text(encoding="utf-8-sig").strip(), text.strip())
        with av.open(str(self.dest / "master.mp4")) as c:
            pixels = [f.to_ndarray(format="gray") for f in c.decode(video=0)]
        # Title on the left, then an independent centred lyric across the original cut.
        self.assertGreater(pixels[8][105:, :100].max(), 195)
        self.assertLess(pixels[9][105:, :100].max(), 145)
        self.assertTrue(all(p[105:, 130:190].max() > 165 for p in pixels[9:15]))
        self.assertLess(pixels[15][105:].max(), 145)
        with av.open(str(self.dest / "clips/shot-01.mp4")) as c:
            self.assertTrue(all(f.to_ndarray(format="gray")[105:].max() < 145
                                for f in c.decode(video=0)))

    def test_dissolve_motion_and_odd_chain(self):
        # All sources share an advancing green channel. Repeats or shifts are visible.
        self.data["shots"] = [
            dict(id="a", at=0, take="a", in_frame=0),
            dict(id="b", at="f6", take="b", in_frame=2, dissolve_frames=5),
            dict(id="c", at="f11", take="a", in_frame=2, dissolve_frames=4)]
        for name, offset in (("a", 0), ("b", 4)):
            for i in range(16):
                Image.new("RGB", (320, 160), (10, i + offset, 30)).save(
                    self.root / name / f"frame_{i}.png")
        # The two blends in b touch exactly, c starts on a different green phase.
        d = self.plan()
        result = [int(p[0, 0, 1]) for p in timeline(d)]
        self.assertEqual(result[:9], list(range(9)))
        self.assertEqual(result[13:], list(range(4, 13)))
        self.data["shots"][2]["at"] = "f10"
        with self.assertRaisesRegex(ValueError, "重叠"):
            self.plan()

    def test_dissolve_handles(self):
        a, b = self.data["shots"]
        for row, n in ((a, 2), (b, 1), (b, 6), (b, -2), (b, 2.5)):
            row["dissolve_frames"] = n
            with self.subTest(n=n), self.assertRaises(ValueError):
                self.plan()
            del row["dissolve_frames"]
        b["dissolve_frames"] = 5
        with self.assertRaisesRegex(ValueError, "至少 17 帧"):
            check(self.plan())
        b.update(at="f20", in_frame=2)
        with self.assertRaisesRegex(ValueError, "有效画面"):
            self.plan()

    def test_cues(self):
        lyrics = self.root / "timed.lrc"
        lyrics.write_text("[00:00.00][00:00.50]再见\n[00:00.75]\n", encoding="utf8")
        self.assertEqual(read_cues(lyrics, 24, 24), [(0, 12, "再见"), (12, 18, "再见")])
        lyrics = self.root / "timed.srt"
        lyrics.write_text("1\n00:00:00,125 --> 00:00:00,875\n甲\n乙\n", encoding="utf8")
        self.assertEqual(read_cues(lyrics, 24, 24), [(3, 21, "甲\n乙")])
        self.assertEqual(frame("01:02:03.125", 24), 89355)
        self.assertEqual(frame("f91", 24), 91)
        lyrics = self.root / "timed.tsv"
        lyrics.write_text("0\t0.7\ta\n0.6\t0.8\tb", encoding="utf8")
        with self.assertRaises(ValueError):
            read_cues(lyrics, 24, 24)

    def test_wrong_badge(self):
        d = self.plan()
        render(d, self.dest)
        d["shots"][1]["id"] = "03"
        with self.assertRaisesRegex(ValueError, "审片编号"):
            verify(d, self.dest)

    def test_compare_retakes(self):
        from compare import build
        old, new = self.root / "原版 #1", self.root / "new"
        self.data["shots"][1]["dissolve_frames"] = 4
        render(self.plan(), old)
        self.data["shots"][0].update(in_frame=1, take="b", description="车窗")
        render(self.plan(), new)
        out = self.root / "review" / "pair.html"
        pair = (self.path, old, new, "01")
        with self.assertRaisesRegex(ValueError, "修订范围"):
            build([(self.path, old, new, "02")], out)
        for ids in ("1", "01,01", "01,03"):
            with self.assertRaisesRegex(ValueError, "镜号"):
                build([(self.path, old, new, ids)], out)
        self.assertFalse(out.exists())
        build([pair], out)
        html = out.read_text("utf8")
        self.assertIn("%20%231/review.mp4", html)
        self.assertIn("../new/review.mp4", html)
        self.assertNotIn(str(self.root), html)
        self.assertNotIn("渡口</script>", html)
        self.assertIn("车窗", html)
        with self.assertRaises(ValueError):
            build([pair], out)
        self.assertEqual(out.read_text("utf8"), html)
        bad = self.root / "bad.html"
        self.data["shots"][1]["dissolve_frames"] = 2
        self.plan()
        with self.assertRaisesRegex(ValueError, "叠化"):
            build([pair], bad)
        self.data["shots"][1]["dissolve_frames"] = 4
        self.plan()
        (new / "lyrics.srt").write_text("1\n00:00:00,000 --> 00:00:00,500\n改词\n", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "字幕"):
            build([pair], bad)
        self.assertFalse(bad.exists())

    def test_compare_rejects_different_recording_of_same_length(self):
        from compare import build
        render(self.plan(), self.dest)
        with wave.open(str(self.root / "other.wav"), "wb") as f:
            f.setparams((1, 2, 48000, 0, "NONE", "NONE"))
            f.writeframes(bytes(self.samples * 2))
        self.data["audio"] = "other.wav"
        render(self.plan(), self.root / "new")
        with self.assertRaisesRegex(ValueError, "音轨"):
            build([(self.path, self.dest, self.root / "new", "02")], self.root / "pair.html")

    def test_invalid_edits(self):
        d = self.plan()
        d["width"] *= 2
        with self.assertRaises(ValueError):
            check(d)
        self.data["shots"][1]["in_frame"] = 12
        with self.assertRaises(ValueError):
            check(self.plan())
        self.data["shots"][1]["at"] = .002
        with self.assertRaises(ValueError):
            self.plan()
        self.data["shots"][1]["at"] = .55
        self.data["shots"][1]["id"] = "01"
        with self.assertRaises(ValueError):
            self.plan()

    def test_h3_dry_run(self):
        self.plan()
        subprocess.run([sys.executable, str(SCRIPTS / "comfy_i2v.py"), str(self.path),
                        "--dry-run", "--shot", "01"], check=True)
        graph, = (self.root / ".song2mv").glob("*.graph.json")
        nodes = json.loads(graph.read_bytes())
        by_type = {n["class_type"]: n["inputs"] for n in nodes.values()}
        v = by_type["MiniMaxH3ImageToVideo"]
        self.assertEqual((v["width"], v["height"], v["length"]), (320, 160, 124))
        self.assertNotIn("last_frame", v)
        self.assertNotIn("15", nodes)
        self.assertFalse(any("upscale" in k.lower() for k in by_type))
        self.assertIn("SaveImage", by_type)

    def test_h3_last_image(self):
        row = self.data["shots"][0]
        row.update(last_image="b/frame_0.png", take="retake")
        self.plan()
        argv = ["comfy_i2v.py", str(self.path), "--shot", "01", "--dry-run"]
        with patch.object(sys, "argv", argv):
            comfy_i2v.main()
        path, = (self.root / ".song2mv").glob("*.graph.json")
        g = json.loads(path.read_bytes())
        self.assertEqual(g["7"]["inputs"]["last_frame"], ["15", 0])
        self.assertEqual(g["15"]["class_type"], "LoadImage")
        uploaded, requests = [], []

        def call(endpoint, body=None, *args):
            if endpoint == "object_info":
                info = {n["class_type"]: {"input": {"required": {}}} for n in g.values()}
                info["MiniMaxH3ImageToVideo"]["input"]["optional"] = {"last_frame": ["IMAGE"]}
                return info
            if endpoint == "upload/image":
                node = ("1", "15")[len(uploaded)]
                filename = g[node]["inputs"]["image"]
                self.assertIn(filename.encode(), body)
                uploaded.append(body)
                return {"name": filename}
            if endpoint == "prompt":
                requests.append(json.loads(body))
                return requests[-1]
            self.assertEqual(endpoint, "history/" + requests[0]["prompt_id"])
            raise TimeoutError("模拟查询中断")

        argv[-1] = "--run"
        with patch.object(sys, "argv", argv), patch.object(comfy_i2v.LocalAPI, "call", side_effect=call):
            for _ in range(2):
                with self.assertRaises(TimeoutError):
                    comfy_i2v.main()
            self.assertEqual(len(requests), 1)
            self.assertIn((self.root / row["image"]).read_bytes(), uploaded[0])
            self.assertIn((self.root / row["last_image"]).read_bytes(), uploaded[1])
            row["last_image"] = "b/frame_1.png"
            self.plan()
            with self.assertRaisesRegex(ValueError, "新的 take"):
                comfy_i2v.main()
            Image.new("RGB", (64, 64)).save(self.root / row["last_image"])
            with self.assertRaisesRegex(ValueError, "尾图.*小于"):
                comfy_i2v.main()

    def test_h3_preflight_mixed_batch(self):
        self.data["shots"][1].update(image="b/frame_1.png", last_image="b/frame_2.png", motion="抬手")
        self.plan()
        with patch.object(sys, "argv", ["comfy_i2v.py", str(self.path), "--dry-run"]):
            comfy_i2v.main()
        graph = next((self.root / ".song2mv").glob("01-*.graph.json"))
        info = {n["class_type"]: {"input": {"required": {}}}
                for n in json.loads(graph.read_bytes()).values()}
        for mode in ("--check", "--run"):
            with patch.object(sys, "argv", ["comfy_i2v.py", str(self.path), mode]), \
                    patch.object(comfy_i2v.LocalAPI, "call", return_value=info) as call:
                with self.assertRaisesRegex(ValueError, "last_frame"):
                    comfy_i2v.main()
                call.assert_called_once_with("object_info")

    def test_h3_head_and_tail(self):
        self.data["shots"][0]["in_frame"] = 109
        self.data["shots"][1]["dissolve_frames"] = 4
        self.plan()
        subprocess.run([sys.executable, str(SCRIPTS / "comfy_i2v.py"), str(self.path),
                        "--dry-run", "--shot", "01"], check=True)
        graph, = (self.root / ".song2mv").glob("*.graph.json")
        # 109 + 11 + 2 live frames + 4 spare = 126, rounded up to 17k + 5.
        self.assertEqual(json.loads(graph.read_bytes())["7"]["inputs"]["length"], 141)


if __name__ == "__main__":
    unittest.main()

"""Offline integration tests. Never upload data or start a generation queue."""
import csv
import json
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import av
import numpy as np
from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / "song2mv" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from edit import check, render, verify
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
        self.assertFalse(any("upscale" in k.lower() for k in by_type))
        self.assertIn("SaveImage", by_type)


if __name__ == "__main__":
    unittest.main()

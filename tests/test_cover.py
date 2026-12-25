import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import av
from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "song2mv" / "scripts"))
import cover


class Cover(unittest.TestCase):
    def test_uneven_padding_and_existing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            bg, ink, out = (Path(tmp) / name for name in ("bg.png", "ink.png", "cover.png"))
            base = Image.new("RGB", (321, 120), "navy")
            base.save(bg)
            layer = Image.new("RGBA", (170, 100))
            layer.paste("white", (6, 3, 106, 23))
            layer.save(ink)
            cmd = [sys.executable, cover.__file__, bg, out, "--lettering", ink, "--color", "FFF2CF"]
            subprocess.run(cmd, check=True)
            with Image.open(out) as im:
                l, t, r, b = ImageChops.difference(base, im).getbbox()
                self.assertLessEqual(abs(l + r - base.width), 1)
                self.assertLessEqual(abs(t + b - base.height), 1)
                self.assertEqual(im.getpixel((160, 60)), (255, 242, 207))
            out.write_bytes(b"keep")
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            self.assertEqual(out.read_bytes(), b"keep")

    def test_video_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = str(Path(tmp) / "frames.mkv")
            with av.open(clip, "w") as video:
                stream = video.add_stream("ffv1", rate=24)
                stream.width, stream.height, stream.pix_fmt = 64, 32, "bgr0"
                for color in ("red", "blue", "green"):
                    frame = av.VideoFrame.from_image(Image.new("RGB", (64, 32), color))
                    video.mux(stream.encode(frame))
                video.mux(stream.encode())
            self.assertEqual(cover.background(clip, 1).getpixel((0, 0)), (0, 0, 255))
            with self.assertRaises(ValueError):
                cover.background(clip, 3)

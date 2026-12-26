import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import av
from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "song2mv" / "scripts"))
import cover

FONT = next((p for p in map(Path, (
    "C:/Windows/Fonts/times.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
)) if p.is_file()), None)


class Cover(unittest.TestCase):
    @unittest.skipUnless(FONT, "No local test font")
    def test_embolden_keeps_size_and_center(self):
        with tempfile.TemporaryDirectory() as tmp:
            bg = Path(tmp) / "base.png"
            base = Image.new("RGB", (960, 720), "navy")
            base.save(bg)
            masks = []
            for i, extra in enumerate(([], ["--embolden", "0"], ["--embolden", ".024"])):
                out = Path(tmp) / f"{i}.png"
                subprocess.run([sys.executable, cover.__file__, bg, out, "--font", FONT,
                                "--title", "HHHH", "--color", "FFEFCA", "--width", ".55",
                                *extra], check=True)
                with Image.open(out) as im:
                    self.assertEqual(im.size, base.size)
                    mask = ImageChops.difference(base, im).getchannel("R")
                    l, t, r, b = mask.point(lambda a: 255 if a > 10 else 0).getbbox()
                    self.assertLessEqual(abs(l + r - base.width), 2)
                    self.assertLessEqual(abs(t + b - base.height), 2)
                    self.assertAlmostEqual(r - l, .55 * base.width, delta=2)
                    self.assertEqual(mask.crop((0, 0, base.width, 220)).getbbox(), None)
                    masks.append(mask)
            self.assertIsNone(ImageChops.difference(*masks[:2]).getbbox())
            self.assertGreater(sum(masks[2].tobytes()), sum(masks[0].tobytes()))

    def test_uneven_padding_and_existing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            bg, ink, out = (Path(tmp) / name for name in ("bg.png", "ink.png", "cover.png"))
            base = Image.new("RGB", (321, 120), "navy")
            base.save(bg)
            layer = Image.new("RGBA", (170, 100))
            layer.paste("white", (6, 3, 106, 23))
            layer.save(ink)
            cmd = [sys.executable, cover.__file__, bg, out, "--lettering", ink, "--color", "FFF2CF"]
            rejected = subprocess.run(cmd + ["--embolden", ".024"], capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertFalse(out.exists())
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

"""Opening card checks on blank RGB frames, without video or audio files."""
import sys
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "song2mv" / "scripts"))

from mv_opening import prepare_opening

FONT = next((p for p in map(Path, (
    "C:/Windows/Fonts/times.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
)) if p.is_file()), None)


class Opening(unittest.TestCase):
    def setUp(self):
        self.plan = dict(title="H", width=1920, height=800, fps=24, end=96,
                         black_tail=2, cues=[(17, 20, "A")], root=FONT.parent if FONT else None)

    def test_optional_and_timing(self):
        self.assertIsNone(prepare_opening(self.plan))
        for opt, problem in (
            ([], "包含 end"), ({}, "包含 end"),
            (dict(end="f18"), "首句歌词"),
            (dict(start="f17", end="f17"), "递增"),
            (dict(end="f4", fade_frames=2), "fade_frames"),
            (dict(end="f5", fade_frames=-1), "fade_frames"),
        ):
            with self.subTest(opt=opt), self.assertRaisesRegex(ValueError, problem):
                prepare_opening(dict(self.plan, opening=opt))
        with self.assertRaisesRegex(ValueError, "有效画面"):
            prepare_opening(dict(self.plan, cues=[], opening=dict(end="f95")))

    @unittest.skipUnless(FONT, "No local test font")
    def test_timed_title(self):
        opt = dict(start="00:00.500", end="f17", title_font=FONT.name)
        start, end, paint = prepare_opening(dict(self.plan, opening=opt))
        self.assertEqual((start, end), (12, 17))
        frames = [paint(Image.new("RGB", (1920, 800)), t) for t in range(11, 18)]
        self.assertEqual([im.getextrema()[0][1] for im in frames], [0, 0, 128, 255, 128, 0, 0])
        self.assertEqual(tuple(hi for _, hi in frames[3].getextrema()), (255, 248, 229))

    @unittest.skipUnless(FONT, "No local test font")
    def test_layout(self):
        opt = dict(end="f17", title_font=FONT.name, body_font=str(FONT),
                   intro="H", summary="HHH", fade_frames=0)
        _, _, paint = prepare_opening(dict(self.plan, opening=opt))
        im = paint(Image.new("RGB", (1920, 800)), 0)
        widths = []
        for lo, hi, center in ((0, 660, 607), (660, 713, 690), (713, 800, 736)):
            x, y, right, bottom = im.crop((0, lo, 1920, hi)).getbbox()
            self.assertEqual(x, 99)
            self.assertAlmostEqual(lo + (y + bottom) / 2, center, delta=1)
            widths.append(right - x)
        self.assertLess(widths[1], widths[2])
        del opt["intro"]
        _, _, paint = prepare_opening(dict(self.plan, opening=opt))
        im = paint(Image.new("RGB", (1920, 800)), 16)
        _, y, _, bottom = im.crop((0, 660, 1920, 800)).getbbox()
        self.assertAlmostEqual(660 + (y + bottom) / 2, 701, delta=1)
        self.assertEqual(tuple(hi for _, hi in im.getextrema()), (255, 253, 242))

    @unittest.skipUnless(FONT, "No local test font")
    def test_invalid_fonts_and_text(self):
        for options, problem in (
            (dict(title_font="absent.ttf"), "title_font"),
            (dict(title_font_index=-1), "title_font_index"),
            (dict(title_font_index=999), "title_font_index"),
            (dict(intro="A"), "body_font"),
            (dict(title="A\nB"), "单行"),
            (dict(summary=" ", body_font=FONT.name), "单行"),
            (dict(title="\uffff"), "缺字"),
            (dict(title="W" * 40), "精简"),
            (dict(intro="W" * 80, body_font=FONT.name), "精简"),
        ):
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, problem):
                opt = dict(end="f17", title_font=FONT.name)
                opt.update(options)
                prepare_opening(dict(self.plan, opening=opt))


if __name__ == "__main__":
    unittest.main()

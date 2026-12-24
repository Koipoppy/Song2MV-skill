import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "song2mv" / "scripts"))
from scan import summarize


def grays(*values):
    for value in values:
        yield np.full((160, 384, 3), value, dtype=np.uint8)


class Scan(unittest.TestCase):
    def test_source_index_and_signed_difference(self):
        result = summarize(grays(255, 250, 0, 255, 255), start=13)
        self.assertIn("5 帧  平均亮度 0.0~255.0", result)
        self.assertIn("中位数 127.50，最大 255.00（源帧 16）", result)
        self.assertIn("近静止 1/4 对", result)

    def test_uniform(self):
        result = summarize(grays(42, 42, 42), start=0)
        self.assertIn("中位数 0.00，最大 0.00（源帧 1）", result)
        self.assertIn("近静止 2/2 对", result)

    def test_single(self):
        self.assertEqual(summarize(grays(17), start=9), "1 帧  平均亮度 17.0~17.0  无相邻帧")

    def test_moving_edge_at_constant_brightness(self):
        a = np.zeros((384, 160, 3), dtype=np.uint8)
        a[:, :80] = 255
        result = summarize(iter([a, 255 - a]), start=0)
        self.assertIn("平均亮度 127.5~127.5", result)
        self.assertIn("最大 255.00（源帧 1）", result)

    def test_threshold_is_strict(self):
        # Each pixel changing by one luma level contributes 0.025 to the mean.
        a = np.zeros((4, 10, 3), dtype=np.uint8)
        b, c = a.copy(), a.copy()
        b[0, 0] = 1
        c[0, :3] = 1
        self.assertIn("近静止 1/2 对（<0.05）", summarize(iter([a, b, c]), 0))


if __name__ == "__main__":
    unittest.main()

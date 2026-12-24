"""Descriptive take statistics for visual review, with no pass/fail criteria."""

import numpy as np
from PIL import Image


# Mean absolute change per pixel in the 8-bit luma thumbnail, strictly below this value.
NEAR_STATIC = 0.05


def summarize(frames, start):
    """Scan consecutive RGB frames once. start is the first zero-based source index."""
    previous = None
    changes = []
    low, high = 255, 0
    for rgb in frames:
        thumb = Image.fromarray(rgb).convert("L")
        thumb.thumbnail((192, 192), Image.Resampling.BOX, reducing_gap=None)
        current = np.asarray(thumb, dtype=np.int16)
        mean = current.mean()
        low, high = min(low, mean), max(high, mean)
        if previous is not None:
            changes.append(np.abs(current - previous).mean())
        previous = current

    if previous is None:
        return "0 帧，无相邻帧"
    summary = f"{len(changes) + 1} 帧  平均亮度 {low:.1f}~{high:.1f}"
    if not changes:
        return summary + "  无相邻帧"
    diff = np.asarray(changes)
    peak = diff.argmax()
    return (f"{summary}  相邻帧差中位数 {np.median(diff):.2f}，"
            f"最大 {diff[peak]:.2f}（源帧 {start + peak + 1}）  "
            f"近静止 {np.count_nonzero(diff < NEAR_STATIC)}/{len(diff)} 对（<{NEAR_STATIC}）")

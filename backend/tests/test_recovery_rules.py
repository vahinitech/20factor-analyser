# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Printed rules on a photo that is not level are not missed writing
(vahini-web#488): their pieces used up the reads meant for missed lines."""

import os
import sys
import unittest

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from reading import line_recovery  # noqa: E402

WIDTH = 1200
STEP = 60


def notebook(degrees, written, dashed=False):
    """Twenty notebook rules turned by degrees, with a row of writing on
    each rule in written. Returns the page and a line for each row."""
    page = np.full((STEP * 22 + 80, WIDTH, 3), 236, np.uint8)
    slope = np.tan(np.radians(degrees))
    for i in range(20):
        for x in range(0, WIDTH, 30):
            end = x + (18 if dashed else 30)
            a, b = (
                (c, int(round(STEP * (i + 1) + slope * c))) for c in (x, end)
            )
            cv2.line(page, a, b, (150, 170, 205), 2)
    lines = []
    for i in written:
        tops = []
        for x in range(60, WIDTH - 60, 26):
            foot = int(round(STEP * (i + 1) + slope * x))
            cv2.circle(page, (x, foot - 10), 9, (40, 30, 90), 3)
            tops.append(foot - 22)
        top = min(tops)
        box = [45, top, WIDTH - 90, max(tops) + 26 - top]
        lines.append({"text": "ooooooo", "score": 0.9, "box": box})
    return page, lines


@unittest.skipIf(cv2 is None, "OpenCV unavailable")
class TestRulesAreNotMissedWriting(unittest.TestCase):
    def test_empty_rules_are_not_read(self):
        for degrees in (0.0, 1.0, -2.0):
            for dashed in (False, True):
                page, lines = notebook(degrees, [1, 3, 5], dashed)
                with self.subTest(degrees=degrees, dashed=dashed):
                    self.assertEqual(
                        line_recovery.missed_regions(page, lines), []
                    )

    def test_a_missed_line_below_the_rules_is_still_found(self):
        page, lines = notebook(1.0, [1, 3, 17])
        missed = lines.pop()["box"]
        found = line_recovery.missed_regions(page, lines)
        self.assertTrue(found)
        for region in found:
            x, y, w, h = region["box"]
            self.assertGreater(y + h / 2, missed[1])
            self.assertLess(y + h / 2, missed[1] + missed[3])
            self.assertGreater(w, 0)
        self.assertGreater(sum(r["box"][2] for r in found), 0.8 * missed[2])

    def test_a_short_flat_word_is_writing(self):
        page = np.full((300, WIDTH, 3), 236, np.uint8)
        line = {"text": "found", "score": 0.9, "box": [40, 40, 500, 50]}
        for x in range(60, 200, 16):
            cv2.circle(page, (x, 200), 6, (40, 30, 90), 2)
        found = line_recovery.missed_regions(page, [line])
        self.assertEqual(len(found), 1)


if __name__ == "__main__":
    unittest.main()

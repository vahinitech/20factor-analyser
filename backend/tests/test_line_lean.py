# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Vertical Alignment and Line Straightness measure what they are named
for (vahini-web#492): strokes that lean differently from line to line, and
lines that wave. Neither moves with a line's slope."""

import os
import sys
import unittest

import numpy as np

ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), os.pardir, os.pardir)
)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "backend"))

# pylint: disable=wrong-import-position,protected-access
import scoring  # noqa: E402
from scoring_parts import features  # noqa: E402
from vision import letter_geometry  # noqa: E402
from vision.computer_vision import _factor_region_map  # noqa: E402

try:
    import cv2
except ImportError:
    cv2 = None

WORDS = (60, 190, 320, 450)  # where each word starts


def page(leans, wavy=None, slope=0.0):
    """Lines of plain upright bars, five to a word, each line leaning by
    its own degrees; wavy: the line whose bars ride a wave."""
    arr = np.full((160 + 110 * len(leans), 640, 3), 255, np.uint8)
    lines = []
    for i, lean in enumerate(leans):
        foot = 120 + 110 * i
        run = np.tan(np.radians(lean)) * 26
        for start in WORDS:
            for k in range(5):
                x = start + 18 * k
                y = foot + slope * (x - WORDS[0])
                if i == wavy:
                    y += 9 * np.sin(x / 18.0)
                ends = (int(x), int(y)), (int(x + run), int(y - 26))
                cv2.line(arr, *ends, (30, 30, 30), 3)
        rise = slope * 500
        top, bottom = foot - 40, foot + 12
        lines.append(
            {
                "box": [40, int(top), 540, int(52 + rise)],
                "poly": [
                    [40, top],
                    [580, top + rise],
                    [580, bottom + rise],
                    [40, bottom],
                ],
                "text": "nnnnn nnnnn nnnnn nnnnn",
                "score": 0.95,
            }
        )
    return arr, lines


def scores(arr, lines):
    result = scoring.build_analysis(arr, lines, {}).to_dict()
    return {
        r["n"]: None if r["unmeasured"] else r["score"]
        for r in result["results"]
    }


@unittest.skipIf(cv2 is None, "cv2 not installed")
class TestLineLean(unittest.TestCase):
    def test_lines_leaning_alike_score_high_whichever_way_they_lean(self):
        for lean in (0, 15, -15):
            with self.subTest(lean=lean):
                self.assertGreater(scores(*page([lean] * 4))[12], 8.5)

    def test_one_line_leaning_another_way_is_noticed_and_shown(self):
        arr, lines = page([0, 0, 25, 0])
        even = scores(*page([0] * 4))
        self.assertLess(scores(arr, lines)[12], even[12] - 4.0)
        shown = _factor_region_map(arr, [], lines)
        for n in ("12", "17"):
            self.assertEqual(shown[n]["region_ids"], ["line_3"], n)

    def test_two_lines_are_too_few(self):
        self.assertIsNone(scores(*page([0, 25]))[12])

    def test_a_line_needs_two_words_for_its_lean(self):
        geo = [None, {"words": [{"slant": 4.0}]}]
        geo.append({"words": [{"slant": 4.0}, {"slant": 8.0}]})
        self.assertEqual(letter_geometry.line_leans(geo), [None, None, 6.0])
        self.assertGreaterEqual(features.MIN_LEANS, 3)


@unittest.skipIf(cv2 is None, "cv2 not installed")
class TestLineWave(unittest.TestCase):
    def test_a_wavy_line_is_noticed_and_shown(self):
        arr, lines = page([0] * 4, wavy=1)
        even = scores(*page([0] * 4))
        self.assertLess(scores(arr, lines)[11], even[11] - 3.0)
        shown = _factor_region_map(arr, [], lines)
        self.assertEqual(shown["11"]["region_ids"], ["line_2"])


if __name__ == "__main__":
    unittest.main()

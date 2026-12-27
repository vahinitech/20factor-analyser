# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""On a page with printed lines, the camera's tilt comes from those lines
and not from the writing (vahini-web#478): writing that all sinks is scored
as sinking, and a turned photo of level writing still is not."""

import math
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import scoring  # noqa: E402
from tests.test_camera_tilt import _lines  # noqa: E402
from vision import computer_vision, marked_places, page_rules  # noqa: E402

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None


def _paper(deg, rules=9):
    """A page of `rules` printed lines, turned by deg."""
    arr = np.full((700, 720, 3), 250, dtype=np.uint8)
    half = 360 * math.tan(math.radians(deg))
    for k in range(rules):
        y = 60 + 70 * k
        ends = (0, int(round(y - half))), (719, int(round(y + half)))
        cv2.line(arr, *ends, (175, 190, 215), 2, cv2.LINE_AA)
    return arr


def _analysis(paper, angles):
    result = scoring.build_analysis(paper, _lines(angles), {})
    return {r.n: r for r in result.results}, result.baseline_drift


@unittest.skipIf(cv2 is None, "cv2 not installed")
class SharedLineDrift(unittest.TestCase):
    def test_the_printed_lines_give_the_tilt(self):
        for deg in (0.0, 2.0, -3.0):
            with self.subTest(deg=deg):
                self.assertAlmostEqual(
                    page_rules.tilt(_paper(deg)), deg, delta=0.15
                )

    def test_too_few_printed_lines_give_none(self):
        self.assertIsNone(page_rules.tilt(_paper(2.0, rules=0)))
        self.assertIsNone(page_rules.tilt(_paper(2.0, rules=2)))

    def test_lines_that_all_sink_lose_score_and_the_note_agrees(self):
        level, level_note = _analysis(_paper(0), [0] * 5)
        sinking, note = _analysis(_paper(0), [4] * 5)
        self.assertEqual(level_note["direction"], "level")
        self.assertEqual(note["direction"], "sinking")
        self.assertAlmostEqual(note["degrees"], 4.0, delta=0.2)
        self.assertIn("printed lines", note["note"])
        self.assertLess(sinking[7].score, level[7].score - 2.0)

    def test_a_turned_photo_of_level_writing_loses_nothing(self):
        level, _ = _analysis(_paper(0), [0] * 5)
        turned, note = _analysis(_paper(3), [3] * 5)
        self.assertEqual(note["direction"], "level")
        self.assertAlmostEqual(turned[7].score, level[7].score, delta=0.3)

    def test_plain_paper_is_as_before(self):
        plain = np.full((700, 720, 3), 250, dtype=np.uint8)
        fx = scoring._extract_features(plain, _lines([4] * 5), {})
        self.assertAlmostEqual(fx["line_slope_abs"], 1.0, places=2)
        note = _analysis(plain, [4] * 5)[1]["note"]
        self.assertIn("tilted photo", note)

    def test_the_marks_agree_with_the_score(self):
        lines = _lines([4] * 5)
        out = computer_vision.vl_analyze(_paper(0), lines)
        self.assertAlmostEqual(
            out["measurements"]["slope"]["mean_deg"], 4.0, delta=0.2
        )
        self.assertAlmostEqual(
            marked_places.camera_deg(lines, 0.0), 0.0, places=3
        )


if __name__ == "__main__":
    unittest.main()

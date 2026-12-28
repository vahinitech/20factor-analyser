# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""On a page with printed lines, each line of writing is measured against the
printed lines beside it and not against the other writing (vahini-web#478):
writing that all sinks is scored as sinking, and a turned photo of level
writing, or a curved page, is not."""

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


def _fan_deg(y):
    """The angle of the fan page's rule at height y: 3 sinking at the top
    to 5 climbing at the foot, as on a real bowed notebook page."""
    return 3.0 - 8.0 * y / 700.0


def _fan():
    """A page whose printed lines change angle from top to foot."""
    arr = np.full((700, 720, 3), 250, dtype=np.uint8)
    for y in range(40, 680, 45):
        half = 360 * math.tan(math.radians(_fan_deg(y)))
        ends = (0, int(round(y - half))), (719, int(round(y + half)))
        cv2.line(arr, *ends, (175, 190, 215), 2, cv2.LINE_AA)
    return arr


def _on_fan(off=0.0):
    """Five lines of writing that run as the fan page's rules do beside
    them, or off degrees more."""
    middles = [100, 210, 320, 430, 540]
    out = []
    for y, line in zip(middles, _lines([_fan_deg(y) + off for y in middles])):
        down = y - (line["box"][1] + line["box"][3] / 2.0)
        x, top, wide, tall = line["box"]
        line["box"] = [x, top + down, wide, tall]
        line["poly"] = [[px, py + down] for px, py in line["poly"]]
        out.append(line)
    return out


def _analysis(paper, angles):
    result = scoring.build_analysis(paper, _lines(angles), {})
    return {r.n: r for r in result.results}, result.baseline_drift


@unittest.skipIf(cv2 is None, "cv2 not installed")
class SharedLineDrift(unittest.TestCase):
    def test_the_printed_lines_give_the_tilt(self):
        for deg in (0.0, 2.0, -3.0):
            with self.subTest(deg=deg):
                self.assertAlmostEqual(
                    page_rules.ruling(_paper(deg)).beside([60, 300, 600, 40]),
                    deg,
                    delta=0.15,
                )

    def test_too_few_printed_lines_give_none(self):
        self.assertIsNone(page_rules.ruling(_paper(2.0, rules=0)))
        self.assertIsNone(page_rules.ruling(_paper(2.0, rules=2)))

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
        fan = page_rules.ruling(_fan())
        for _line, angle in marked_places.angles_on_page(_on_fan(), fan):
            self.assertAlmostEqual(angle, 0.0, delta=0.3)

    def test_writing_that_follows_a_curved_page_loses_nothing(self):
        level, _ = _analysis(_paper(0), [0] * 5)
        result = scoring.build_analysis(_fan(), _on_fan(), {})
        curved = {r.n: r for r in result.results}
        self.assertEqual(result.baseline_drift["direction"], "level")
        self.assertAlmostEqual(curved[7].score, level[7].score, delta=0.3)

    def test_writing_that_leaves_a_curved_page_still_loses(self):
        level, _ = _analysis(_paper(0), [0] * 5)
        result = scoring.build_analysis(_fan(), _on_fan(4.0), {})
        off = {r.n: r for r in result.results}
        self.assertEqual(result.baseline_drift["direction"], "sinking")
        self.assertLess(off[7].score, level[7].score - 2.0)


if __name__ == "__main__":
    unittest.main()

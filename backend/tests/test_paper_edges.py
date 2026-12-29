# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""On plain paper the edges of the sheet, where the photo shows them, tell
writing that all sinks from a turned photo (vahini-web#478)."""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import scoring  # noqa: E402
from vision import computer_vision, page_rules, paper_edges  # noqa: E402
from tests.test_camera_tilt import _lines  # noqa: E402

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None


def _sheet(top, bottom=None, table=90):
    """A plain sheet on a darker table, its edges at these angles."""
    bottom = top if bottom is None else bottom
    arr = np.full((700, 720, 3), table, dtype=np.uint8)
    up = 340 * np.tan(np.radians(top))
    down = 340 * np.tan(np.radians(bottom))
    corners = [(20, 60 - up), (700, 60 + up), (700, 640 + down)]
    corners.append((20, 640 - down))
    cv2.fillPoly(arr, [np.array(corners, np.int32)], (245, 245, 240))
    return arr


def _analysis(paper, angles):
    result = scoring.build_analysis(paper, _lines(angles), {})
    return {r.n: r for r in result.results}, result.baseline_drift


@unittest.skipIf(cv2 is None, "cv2 not installed")
class PaperEdges(unittest.TestCase):
    def test_the_edges_give_the_tilt(self):
        for deg in (0.0, 3.0, -4.0):
            found = paper_edges.find(_sheet(deg))
            self.assertAlmostEqual(
                found.beside([60, 300, 600, 40]), deg, delta=0.3
            )
        leaning = paper_edges.find(_sheet(1.0, -1.0))
        self.assertGreater(leaning.beside([60, 80, 600, 20]), 0.6)
        self.assertLess(leaning.beside([60, 600, 600, 20]), -0.6)

    def test_no_edges_to_go_by(self):
        plain = np.full((700, 720, 3), 250, dtype=np.uint8)
        # Framed inside the sheet; a table as pale as the sheet; one edge
        # cut off; a curled sheet.
        cut = _sheet(0)[:600]
        for arr in (plain, _sheet(0, table=225), cut, _sheet(3, -3)):
            self.assertIsNone(paper_edges.find(arr))

    def test_lines_that_all_sink_lose_score_and_the_note_agrees(self):
        level, level_note = _analysis(_sheet(0), [0] * 5)
        sinking, note = _analysis(_sheet(0), [4] * 5)
        self.assertEqual(level_note["direction"], "level")
        self.assertEqual(note["direction"], "sinking")
        self.assertAlmostEqual(note["degrees"], 4.0, delta=0.3)
        self.assertIn("edges of the paper", note["note"])
        self.assertLess(sinking[7].score, level[7].score - 1.0)

    def test_a_turned_photo_of_level_writing_is_as_before(self):
        plain = np.full((700, 720, 3), 250, dtype=np.uint8)
        before, _ = _analysis(plain, [4] * 5)
        turned, note = _analysis(_sheet(4), [4] * 5)
        self.assertEqual(note["direction"], "level")
        self.assertAlmostEqual(turned[7].score, before[7].score, delta=0.1)

    def test_printed_lines_come_first(self):
        arr = _sheet(3)
        for y in range(120, 620, 60):
            cv2.line(arr, (40, y), (680, y), (175, 190, 215), 2)
        self.assertIsInstance(page_rules.page_run(arr), page_rules.Ruling)

    def test_the_marks_agree_with_the_score(self):
        out = computer_vision.vl_analyze(_sheet(0), _lines([4] * 5))
        self.assertAlmostEqual(
            out["measurements"]["slope"]["mean_deg"], 2.5, delta=0.3
        )


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Margin Discipline is measured on the writing, not on the photo, and
the drawn margin is the scored one (vahini-web#485)."""

import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from scoring_parts import margin  # noqa: E402
from vision import marked_places  # noqa: E402

STARTS = [100, 104, 100, 130, 98]
WIDE = 700


def page(starts, lean=0.0, climb=0.0, desk=0, right=None):
    """A blank photo and its lines: rows starting at starts, the whole
    page turned by lean degrees or only its lines climbing by climb, with
    desk pixels of table on either side."""
    shape = (700, 1000 + 2 * desk, 3)
    middle = np.array([shape[1] / 2.0, shape[0] / 2.0])
    a, up = np.radians(lean), np.tan(np.radians(climb))
    turn = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    lines = []
    for i, x in enumerate(starts):
        x0, y0 = x + desk, 100 + 90 * i
        end = (right or [WIDE + 100] * len(starts))[i] + desk
        rise = up * (end - x0)
        poly = np.array(
            [[x0, y0], [end, y0 - rise], [end, y0 + 40 - rise], [x0, y0 + 40]]
        )
        poly = (poly - middle) @ turn.T + middle
        low, high = poly.min(axis=0), poly.max(axis=0)
        lines.append(
            {
                "text": "the dog likes big hills",
                "score": 0.9,
                "evidence_id": f"line_{i + 1}",
                "poly": poly.tolist(),
                "box": [int(round(v)) for v in (*low, *(high - low))],
            }
        )
    return np.full(shape, 255, np.uint8), lines


def spread(*args, **kw):
    return margin.measure(*page(*args, **kw))["spread"]


class TestMeasuredOnTheWriting(unittest.TestCase):
    def test_the_desk_around_the_page_does_not_change_it(self):
        self.assertAlmostEqual(spread(STARTS), spread(STARTS, desk=150), 6)

    def test_a_turned_photo_keeps_a_straight_margin(self):
        for lean in (2.0, -4.0):
            self.assertLess(spread([100] * 5, lean=lean), 0.004, lean)

    def test_climbing_lines_do_not_lean_a_straight_margin(self):
        for climb in (3.0, 6.0):
            self.assertLess(spread([100] * 5, climb=climb), 0.004, climb)

    def test_a_wandering_margin_still_counts(self):
        even = spread([100] * 5)
        for lean in (0.0, 3.0):
            wander = spread([100, 150, 95, 160, 110], lean=lean)
            self.assertGreater(wander, even + 0.02)

    def test_rows_of_a_word_or_two_are_not_magnified(self):
        # The width is never taken under half the photo.
        arr, lines = page(STARTS, right=[200] * 5)
        self.assertEqual(margin.measure(arr, lines)["width"], 500.0)

    def test_a_page_without_lines(self):
        begins = margin.measure(*page([]))
        self.assertEqual((begins["starts"], begins["spread"]), ([], None))


class TestDrawnMargin(unittest.TestCase):
    def drawn(self, *args, **kw):
        return marked_places.page_measurements(*page(*args, **kw)).get(
            "margin"
        )

    def test_the_line_that_starts_further_in_is_marked(self):
        got = self.drawn([100, 100, 160, 100])
        self.assertEqual([o["region_id"] for o in got["off"]], ["line_3"])
        self.assertEqual(got["usual_x"], 100.0)

    def test_a_date_and_an_indent_are_not_marked(self):
        # Neither counts in the score, so neither is pointed at.
        got = self.drawn([600, 160, 100, 100, 100])
        self.assertEqual(got["off"], [])
        self.assertEqual(got["usual_x"], 100.0)

    def test_a_leaning_photo_marks_no_line_of_a_straight_margin(self):
        got = self.drawn([100] * 6, lean=-4.0)
        self.assertEqual(got["off"], [])

    def test_no_mark_without_a_score(self):
        self.assertIsNone(self.drawn([100, 100]))
        self.assertIsNone(self.drawn([100, 100, 600]))


if __name__ == "__main__":
    unittest.main()

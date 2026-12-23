# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""A date, a heading or a short last line has an outline that leans with
its letters, not with the line (vahini-web#479). Such an outline is left
out of the line-angle scores, the page's tilt and the marks drawn for
them; a page with nothing longer keeps every outline, as before."""

import math
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import scoring
from scoring_parts.page import _group_lines_by_rows, _page_tilt_degrees
from vision import computer_vision, geometry, marked_places


def _line(i, deg, length=600.0, thick=30.0, x0=40.0):
    """A reader line as a rotated rectangle `length` long and `thick`
    thick at `deg` degrees (positive sinking to the right), 90 px under
    the one before."""
    rad = math.radians(deg)
    y0 = 60.0 + 90 * i
    ux, uy = math.cos(rad), math.sin(rad)
    top = [[x0, y0], [x0 + length * ux, y0 + length * uy]]
    poly = top + [
        [top[1][0] - thick * uy, top[1][1] + thick * ux],
        [top[0][0] - thick * uy, top[0][1] + thick * ux],
    ]
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return {
        "text": "level writing here" if length > 200 else "day",
        "score": 0.9,
        "evidence_id": f"line_{i + 1}",
        "box": [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)],
        "poly": poly,
    }


def _page(specs):
    """One line per (degrees, length)."""
    return [_line(i, deg, length) for i, (deg, length) in enumerate(specs)]


# A heading of one word leaning 15 degrees, four level lines, and a last
# line of one word leaning the other way: the page UPV_W21 of the
# benchmark in small ("day" alone on its line, at 6.6 degrees).
HEADED = [(15, 70), (0, 600), (0, 600), (0, 600), (0, 600), (-12, 60)]
ARR = np.full((720, 720, 3), 255, dtype=np.uint8)


class LineShape(unittest.TestCase):
    def test_an_outline_is_line_shaped_from_three_times_its_thickness(self):
        self.assertTrue(geometry.line_shaped(_line(0, 0, 600)))
        self.assertTrue(geometry.line_shaped(_line(0, 4, 95)))
        self.assertFalse(geometry.line_shaped(_line(0, 0, 85)))
        self.assertFalse(geometry.line_shaped(_line(0, 15, 70)))

    def test_under_three_points_there_is_no_thickness_to_judge_by(self):
        self.assertFalse(geometry.line_shaped({"poly": [[0, 0], [600, 0]]}))
        self.assertFalse(geometry.line_shaped({"box": [0, 0, 600, 30]}))

    def test_short_outlines_are_left_out_of_the_angles(self):
        lines = _page(HEADED)
        angled = geometry.line_angles(lines)
        self.assertEqual(
            [l["evidence_id"] for l, _ in angled],
            ["line_2", "line_3", "line_4", "line_5"],
        )
        for _, angle in angled:
            self.assertAlmostEqual(angle, 0.0, places=6)

    def test_a_page_of_short_outlines_keeps_them_all(self):
        lines = _page([(6, 70), (-4, 60)])
        self.assertEqual(
            [round(a, 2) for _, a in geometry.line_angles(lines)],
            [6.0, -4.0],
        )
        # And so does one whose outlines have two points each.
        two = [{"poly": [[0, 0], [100, 5]]}, {"box": [0, 0, 9, 9]}]
        self.assertEqual(len(geometry.line_angles(two)), 1)

    def test_the_band_of_a_short_outline_is_still_its_box(self):
        short = _line(0, 15, 70)
        self.assertEqual(
            geometry.line_band(short, 60.0),
            (short["box"][1], short["box"][1] + short["box"][3]),
        )


class ShortLinesDoNotSlope(unittest.TestCase):
    def test_a_short_heading_and_last_line_cost_level_writing_nothing(self):
        fx = scoring._extract_features(ARR, _page(HEADED), {})
        self.assertAlmostEqual(fx["line_slope_abs"], 0.0, places=3)
        self.assertAlmostEqual(fx["line_slope_std"], 0.0, places=3)
        self.assertAlmostEqual(fx["line_slope_signed_med"], 0.0, places=3)

    def test_a_sinking_full_line_still_counts_beside_them(self):
        page = [(15, 70), (0, 600), (0, 600), (0, 600), (4, 600), (-12, 60)]
        fx = scoring._extract_features(ARR, _page(page), {})
        self.assertAlmostEqual(fx["line_slope_abs"], 1.0, places=2)

    def test_they_do_not_turn_the_page(self):
        # Two level lines and two short ones leaning the same way: the
        # median of all four was 6 degrees, taken off every line and
        # every line start as the camera's.
        lines = _page([(0, 600), (0, 600), (12, 70), (15, 60)])
        self.assertAlmostEqual(_page_tilt_degrees(lines), 0.0, places=6)

    def test_a_page_of_short_lines_is_measured_as_before(self):
        lines = _page([(6, 70), (-4, 60)])
        self.assertAlmostEqual(_page_tilt_degrees(lines), 1.0, places=2)
        fx = scoring._extract_features(ARR, lines, {})
        self.assertAlmostEqual(fx["line_slope_abs"], 5.0, places=2)


class NothingToMeasure(unittest.TestCase):
    def test_a_page_with_no_outline_has_no_tilt_and_no_rows(self):
        self.assertEqual(_page_tilt_degrees([]), 0.0)
        self.assertEqual(_page_tilt_degrees([{"box": [0, 0, 600, 30]}]), 0.0)
        self.assertEqual(geometry.line_angles([{"box": [0, 0, 9, 9]}]), [])
        self.assertEqual(_group_lines_by_rows([]), [])


class MarksLeaveThemOut(unittest.TestCase):
    """The report's slope row and line marks show the lines the score
    counted, never the short one it left out."""

    def test_the_steepest_line_drawn_is_a_full_line(self):
        page = [(15, 70), (0, 600), (0, 600), (0, 600), (4, 600), (-12, 60)]
        lines = _page(page)
        slope = marked_places.page_measurements(ARR, lines)["slope"]
        self.assertEqual(slope["line"]["region_id"], "line_5")
        self.assertAlmostEqual(slope["line"]["angle"], 4.0, places=1)
        self.assertAlmostEqual(slope["mean_deg"], 1.0, places=1)
        look = [
            p["region_id"]
            for p in marked_places._angle_places(lines)
            if p["role"] == "look"
        ]
        self.assertEqual(look, ["line_5"])

    def test_a_turned_photo_shows_the_line_that_stands_out(self):
        # Turned by 5 degrees, the level line is the one off the page's
        # slope; the steepest one is as straight as the rest (#492).
        lines = _page([(5, 600), (5, 600), (0, 600), (5.5, 600), (5, 600)])
        evidence = computer_vision._factor_region_map(ARR, [], lines)
        for n in ("7", "11"):
            self.assertEqual(evidence[n]["region_ids"], ["line_3"], n)

    def test_the_evidence_for_the_angle_factors_is_a_full_line(self):
        page = [(15, 70), (0, 600), (0, 600), (0, 600), (4, 600), (-12, 60)]
        lines = _page(page)
        evidence = computer_vision._factor_region_map(ARR, [], lines)
        for n in ("7", "11", "12"):
            self.assertEqual(evidence[n]["region_ids"], ["line_5"], n)


if __name__ == "__main__":
    unittest.main()

# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""A notebook's printed lines, solid or dashed, do not move the scores
(vahini-web#483).

Real benchmark pages, written on plain paper, are scored twice with the
same reading: as they are, and with one printed line drawn under each row.
Before the lines were taken out, the overall score fell by 12 on average
and by up to 30."""

import json
import os
import sys
import unittest
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
sys.path[:0] = [os.path.join(ROOT, "scripts"), os.path.join(ROOT, "backend")]

import benchmark  # noqa: E402
import scoring  # noqa: E402
from vision import computer_vision, page_rules, zone_analysis  # noqa: E402
from vision.geometry import line_band  # noqa: E402

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None

PAGES = ("UJI_W12", "UJI_W14", "UPV_W18")
SINK = 0.01  # how far the drawn lines drop, per column


DASHES = ((12, 6), (8, 6), (24, 10))  # dash and gap, pixels


def with_rules(arr, lines, sink=0.0, dash=None):
    """The page with a notebook's printed lines, evenly spaced and one
    under each row of writing, in a pale blue two pixels thick. dash: the
    length of a dash and of its gap, for dashed lines."""
    height, width = arr.shape[:2]
    mid = width / 2.0
    feet = sorted(
        top + 0.76 * (bottom - top)
        for top, bottom in (line_band(l, mid) for l in lines)
    )
    step = float(np.median(np.diff(feet)))
    mask = np.zeros((height, width), np.uint8)
    for k in range(-height // int(step), 2 * height // int(step)):
        y = feet[0] + k * step
        left = (0, int(round(y - sink * mid)))
        right = (width - 1, int(round(y + sink * mid)))
        cv2.line(mask, left, right, 255, 2, cv2.LINE_AA)
    if dash:
        mask[:, np.arange(width) % sum(dash) >= dash[0]] = 0
    share = (mask / 255.0)[..., None]
    printed = arr - share * np.array([70.0, 56.0, 31.0])
    return np.clip(printed, 0, 255).astype(np.uint8)


@unittest.skipIf(cv2 is None, "cv2 not installed")
class TestRuledNotebook(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder, settings = benchmark._load_set("uji-clean")
        benchmark._apply_settings(settings)
        cls.pages = {}
        for page in PAGES:
            raw, arr = benchmark._image(folder, page, settings)
            path = os.path.join(folder, "reader", f"{page}.json")
            with open(path, encoding="utf-8") as f:
                reader = json.load(f)
            hand = benchmark._analyse(arr, raw, reader, settings)[1]
            cls.pages[page] = (arr, hand)

    def scores(self, arr, lines):
        layout = computer_vision.vl_analyze(arr, lines, False)["layout"]
        result = scoring.build_analysis(arr, lines, layout).to_dict()
        by_factor = {
            r["n"]: None if r["unmeasured"] else r["score"]
            for r in result["results"]
        }
        return result["overall"], by_factor

    def test_the_scores_stay_with_the_writing(self):
        for page, (arr, lines) in self.pages.items():
            overall, plain = self.scores(arr, lines)
            for sink in (0.0, SINK):
                with self.subTest(page=page, sink=sink):
                    ruled = with_rules(arr, lines, sink)
                    now, scored = self.scores(ruled, lines)
                    self.assertLessEqual(abs(now - overall), 5)
                    for n in (3, 5, 6, 8):
                        self.assertLessEqual(abs(scored[n] - plain[n]), 1.5)

    def test_dashed_lines_do_not_move_them_either(self):
        for page, (arr, lines) in self.pages.items():
            overall, _plain = self.scores(arr, lines)
            for dash in DASHES:
                with self.subTest(page=page, dash=dash):
                    ruled = with_rules(arr, lines, SINK, dash)
                    now, _scored = self.scores(ruled, lines)
                    self.assertLessEqual(abs(now - overall), 5)

    def test_faint_lines_do_not_move_word_spacing(self):
        for page, (arr, lines) in self.pages.items():
            with self.subTest(page=page):
                _overall, plain = self.scores(arr, lines)
                ruled = with_rules(arr, lines, SINK).astype(float)
                faint = np.rint(arr + (ruled - arr) * 0.35).astype(np.uint8)
                _now, scored = self.scores(faint, lines)
                self.assertLessEqual(abs(scored[8] - plain[8]), 1.5)

    def test_dashes_are_found_on_a_photo_taken_at_an_angle(self):
        # The far side is smaller, so the dashes come closer together.
        for page, (arr, lines) in self.pages.items():
            with self.subTest(page=page):
                height, width = arr.shape[:2]
                y, x = np.mgrid[0:height, 0:width].astype(np.float32)
                x *= (1 + 0.18 * x / width) / 1.18
                plain, dashed = (
                    cv2.remap(p, x, y, cv2.INTER_LINEAR)
                    for p in (arr, with_rules(arr, lines, 0.0, (12, 6)))
                )
                gap = plain.astype(int) - dashed
                printed = gap.max(axis=2) > 30
                gray = cv2.cvtColor(dashed, cv2.COLOR_RGB2GRAY)
                mask = page_rules.find(gray)
                self.assertIsNotNone(mask)
                self.assertGreater((mask & printed).sum(), 0.8 * printed.sum())

    def test_a_page_asked_about_twice_is_searched_once(self):
        arr, lines = self.pages[PAGES[0]]
        ruled = with_rules(arr, lines)
        gray = cv2.cvtColor(ruled, cv2.COLOR_RGB2GRAY)
        page_rules._LAST.__dict__.clear()
        with mock.patch.object(
            page_rules, "_find", wraps=page_rules._find
        ) as search:
            first = page_rules.find(gray)
            self.assertTrue(
                np.array_equal(page_rules.find(gray.copy()), first)
            )
            self.assertEqual(search.call_count, 1)
            # One pixel's difference is another page.
            gray[0, 0] ^= 1
            page_rules.find(gray)
            self.assertEqual(search.call_count, 2)

    def test_neat_even_writing_is_not_a_dashed_line(self):
        folder, settings = benchmark._load_set("neat-penmanship")
        for page in benchmark._pages(folder):
            with self.subTest(page=page):
                arr = benchmark._image(folder, page, settings)[1]
                self.assertIs(page_rules.without(arr), arr)

    def test_without_the_removal_they_would_not(self):
        arr, lines = self.pages["UJI_W12"]
        overall, _plain = self.scores(arr, lines)
        ruled = with_rules(arr, lines)
        with mock.patch.object(page_rules, "without", lambda a: a):
            now, _scored = self.scores(ruled, lines)
        self.assertLess(now, overall - 5)

    def test_one_line_per_row_is_not_a_four_line_ruling(self):
        for page, (arr, lines) in self.pages.items():
            with self.subTest(page=page):
                gray = cv2.cvtColor(with_rules(arr, lines), cv2.COLOR_RGB2GRAY)
                self.assertIsNone(zone_analysis._ruled_lines(gray, lines))

    def test_a_plain_page_is_measured_as_it_is(self):
        for arr, _lines in self.pages.values():
            self.assertIs(page_rules.without(arr), arr)

    def test_the_report_marks_read_the_same_page(self):
        arr, lines = self.pages["UJI_W12"]
        plain = computer_vision.vl_analyze(arr, lines)
        ruled = computer_vision.vl_analyze(with_rules(arr, lines), lines)
        gaps = [
            [p["bbox"][0] for p in v["factor_regions"]["8"].get("places", [])]
            for v in (plain, ruled)
        ]
        self.assertTrue(gaps[0])
        self.assertEqual(len(gaps[0]), len(gaps[1]))
        for a, b in zip(*gaps):
            self.assertLessEqual(abs(a - b), 6)


if __name__ == "__main__":
    unittest.main()

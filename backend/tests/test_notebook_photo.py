# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""A phone photo of a single-ruled notebook: thick rules, darker than the
ballpoint, bowed towards the spine.

A teacher's pages lost factors and points on ruled paper after the thin
rules of test_ruled_notebook.py were handled: her notebook's rules are 4 to
9 pixels tall in the photo, and only 268 pixels of one page were taken
out. Her photos are not ours to publish, so the same kind of rules is drawn
here under real benchmark handwriting."""

import json
import os
import sys
import unittest

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
sys.path[:0] = [os.path.join(ROOT, "scripts"), os.path.join(ROOT, "backend")]

import benchmark  # noqa: E402
import scoring  # noqa: E402
from vision import (  # noqa: E402
    computer_vision,
    letter_geometry,
    page_rules,
)
from vision.geometry import line_band  # noqa: E402

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None

PAGES = ("UJI_W14", "UPV_W24", "UPV_W57")
THICK = 6  # pixels
BOW = 24  # pixels the rules rise and fall across the page


def ballpoint(arr):
    """The page written with a paler, blue pen."""
    ink = 1.0 - arr.astype(float) / 255.0
    return np.clip(
        255.0 - ink * np.array([165.0, 150.0, 85.0]), 0, 255
    ).astype(np.uint8)


def baselines(arr, lines):
    """Where each row of letters stands in the middle of the page."""
    mid = arr.shape[1] / 2.0
    rows = [g for g in letter_geometry.measure_page(arr, lines) if g]
    return sorted(
        float(np.interp(mid, *zip(*g["baseline"]))) + 3 for g in rows
    )


def notebook(arr, lines, feet=None, thick=THICK):
    """The page with dark, thick, bowed rules, one under each row and more
    above and below the writing. feet: the rules' rows, when not a little
    under the letters."""
    height, width = arr.shape[:2]
    mid = width / 2.0
    feet = feet or sorted(
        top + 0.76 * (bottom - top)
        for top, bottom in (line_band(l, mid) for l in lines)
    )
    step = float(np.median(np.diff(feet)))
    cols = np.arange(width)
    bow = BOW * ((cols - mid) / mid) ** 2
    mask = np.zeros((height, width), np.uint8)
    for k in range(-height // int(step), 2 * height // int(step)):
        rows = feet[0] + k * step + bow
        path = np.stack([cols, rows], axis=1).round().astype(np.int32)
        cv2.polylines(mask, [path], False, 255, thick, cv2.LINE_AA)
    share = (cv2.GaussianBlur(mask, (3, 3), 0) / 255.0)[..., None]
    dark = np.minimum(arr.astype(float), 70.0)
    return np.rint(arr * (1 - share) + dark * share).astype(np.uint8)


@unittest.skipIf(cv2 is None, "cv2 not installed")
class TestNotebookPhoto(unittest.TestCase):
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
            pen = ballpoint(arr)
            cls.pages[page] = (pen, notebook(pen, hand), hand)

    def result(self, arr, lines):
        layout = computer_vision.vl_analyze(arr, lines, False)["layout"]
        return scoring.build_analysis(arr, lines, layout).to_dict()

    def test_the_same_factors_are_measured_on_both_papers(self):
        for page, (plain, ruled, lines) in self.pages.items():
            with self.subTest(page=page):
                one, two = (self.result(a, lines) for a in (plain, ruled))
                left_out = [
                    {f["n"] for f in r["results"] if f["unmeasured"]}
                    for r in (one, two)
                ]
                self.assertEqual(left_out[0], left_out[1])
                self.assertLessEqual(abs(one["overall"] - two["overall"]), 10)

    def test_letters_standing_on_the_rule_keep_their_baseline(self):
        # Writers rest their letters on the rule (#418). A bar of it left
        # under some letters pulled the baseline down there: level writing
        # lost up to 5 points of Baseline Alignment.
        def level(result):
            return next(f for f in result["results"] if f["n"] == 7)["score"]

        for page, (plain, _ruled, lines) in self.pages.items():
            before = level(self.result(plain, lines))
            for thick in (6, 9):
                with self.subTest(page=page, thick=thick):
                    on = notebook(plain, lines, baselines(plain, lines), thick)
                    after = level(self.result(on, lines))
                    self.assertLessEqual(abs(before - after), 1.0)

    def test_the_rules_are_taken_out_and_the_pen_stays(self):
        for page, (plain, ruled, _lines) in self.pages.items():
            with self.subTest(page=page):
                grey = [
                    cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
                    for a in (plain, ruled, page_rules.without(ruled))
                ]
                pen = grey[0] < 160
                rule = (grey[1] < 110) & (grey[0] > 200)
                self.assertGreater(rule.sum(), 10000)
                left = (grey[2][rule] < 160).mean()
                self.assertLess(left, 0.12)
                kept = (grey[2][pen] < 200).mean()
                self.assertGreater(kept, 0.9)

    def test_plain_pages_and_the_same_photo_twice(self):
        for page, (plain, ruled, _lines) in self.pages.items():
            with self.subTest(page=page):
                self.assertIs(page_rules.without(plain), plain)
                first = page_rules.without(ruled)
                page_rules._LAST.__dict__.clear()
                self.assertTrue((page_rules.without(ruled) == first).all())


if __name__ == "__main__":
    unittest.main()

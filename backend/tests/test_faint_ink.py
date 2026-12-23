# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Pencil and faint pen are measured like ordinary writing, and an empty
page is not taken for writing (vahini-web#487).

A real benchmark page is made fainter by drawing its ink at a share of its
own darkness, with a little camera grain, and scored with the same reading.
At a tenth of the ink's darkness the overall score fell by 32 on average
before faint writing was deepened."""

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
from vision import computer_vision, faint_ink, page_turn  # noqa: E402

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None

PAGES = ("UJI_W12", "UJI_W16", "UPV_W39")


def grain(shape, spread=2.0):
    """The camera's grain: the same for every colour, repeatable."""
    noise = np.random.default_rng(0).normal(0, spread, shape[:2])
    return noise[..., None]


def fainter(arr, share):
    """The page with its ink at a share of its own darkness."""
    wide = cv2.dilate(arr, np.ones((9, 9), np.uint8))
    paper = cv2.medianBlur(wide, 75).astype(np.float32)
    ink = np.maximum(paper - arr, 0)
    page = paper - share * ink + grain(arr.shape)
    return np.clip(page, 0, 255).astype(np.uint8)


def empty(rule=0.0, spread=2.0):
    """A blank page, with printed lines this much darker than the paper."""
    page = np.full((900, 1400, 3), 215.0) + grain((900, 1400), spread)
    page[80::70] -= rule
    page[81::70] -= rule
    return np.clip(page, 0, 255).astype(np.uint8)


@unittest.skipIf(cv2 is None, "cv2 not installed")
class TestFaintWriting(unittest.TestCase):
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

    def overall(self, arr, lines):
        layout = computer_vision.vl_analyze(arr, lines, False)["layout"]
        return scoring.build_analysis(arr, lines, layout).to_dict()["overall"]

    def test_faint_writing_scores_like_the_same_writing_dark(self):
        for page, (arr, lines) in self.pages.items():
            wanted = self.overall(arr, lines)
            for share in (0.15, 0.1):
                with self.subTest(page=page, share=share):
                    pale = faint_ink.deepened(fainter(arr, share))
                    got = self.overall(pale, lines)
                    self.assertLessEqual(abs(got - wanted), 4)

    def test_without_the_step_it_would_not(self):
        arr, lines = self.pages["UJI_W12"]
        pale = self.overall(fainter(arr, 0.1), lines)
        self.assertLess(pale, self.overall(arr, lines) - 10)

    def test_a_faint_page_is_not_taken_for_a_turned_one(self):
        for page, (arr, _lines) in self.pages.items():
            with self.subTest(page=page):
                pale = faint_ink.deepened(fainter(arr, 0.15))
                verdict = page_turn.measure(pale, latin=False)
                self.assertFalse(verdict.unsure)
                self.assertEqual(verdict.turn, 0)

    def test_ordinary_and_lighter_writing_is_left_alone(self):
        for arr, _lines in self.pages.values():
            self.assertIs(faint_ink.deepened(arr), arr)
            lighter = fainter(arr, 0.4)
            self.assertIs(faint_ink.deepened(lighter), lighter)

    def test_every_decode_deepens_the_page(self):
        arr = fainter(self.pages["UJI_W12"][0], 0.1)
        ok, png = cv2.imencode(".png", cv2.cvtColor(arr, cv2.COLOR_RGB2BGR))
        self.assertTrue(ok)
        got = computer_vision.to_numpy(png.tobytes())
        np.testing.assert_array_equal(got, faint_ink.deepened(arr))
        self.assertFalse(np.array_equal(got, arr))


@unittest.skipIf(cv2 is None, "cv2 not installed")
class TestEmptyPages(unittest.TestCase):
    def test_a_blank_page_is_left_alone(self):
        for spread in (0.0, 2.0, 4.0, 8.0):
            with self.subTest(spread=spread):
                page = empty(spread=spread)
                self.assertIs(faint_ink.deepened(page), page)

    def test_faint_printed_lines_are_not_writing(self):
        for rule in (5, 8, 10, 12, 14, 18):
            with self.subTest(rule=rule):
                page = empty(rule)
                self.assertIs(faint_ink.deepened(page), page)

    def test_an_empty_ruled_page_has_no_lines_of_writing(self):
        # Its printed lines were scored as twelve lines of writing: 100.
        for rule in (12, 45, 70, 100):
            with self.subTest(rule=rule):
                found = computer_vision.fallback_line_regions(empty(rule))
                self.assertEqual(found, [])
        with mock.patch.object(
            computer_vision.page_rules, "without", lambda a: a
        ):
            found = computer_vision.fallback_line_regions(empty(70))
        self.assertEqual(len(found), 12)


if __name__ == "__main__":
    unittest.main()

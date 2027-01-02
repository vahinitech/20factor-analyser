# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""A photo taken a few degrees askew is turned level (#459)."""

import io
import os
import sys
import unittest

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from reading import classify  # noqa: E402
from vision import letter_geometry, page_level  # noqa: E402
from tests.test_page_turn import (  # noqa: E402
    MEASURE,
    SAMPLE,
    SENTENCES,
    _load_server,
    _raw,
)


def _page(tilt=0.0, h=1400, w=1000):
    """A page of rows of dark words, its lines sinking `tilt` degrees."""
    rng = np.random.default_rng(1)
    page = np.full((h, w, 3), 245, np.uint8)
    for y in range(160, h - 160, 60):
        x = 100
        while x < w - 180:
            wide = int(rng.integers(3, 8))
            for _ in range(wide):
                page[y : y + 16, x : x + 4] = 40
                page[y + 12 : y + 16, x : x + 9] = 40
                x += 13
            x += 22
    return page_level.levelled(page, tilt) if tilt else page


class TestAngle(unittest.TestCase):
    def test_the_tilt_is_found(self):
        for tilt in (-6, -3, -2.5, 2.5, 3, 6):
            angle, gain = page_level.measure(_page(tilt))
            self.assertAlmostEqual(angle, tilt, delta=0.2)
            self.assertGreater(gain, page_level.GAIN)

    def test_one_degree_is_left_for_the_writer(self):
        for tilt in (-5, -3, 3, 5):
            turn = page_level.correction(_page(tilt))
            self.assertAlmostEqual(
                turn, -np.sign(tilt) * (abs(tilt) - 1), delta=0.2
            )

    def test_a_level_page_is_left_alone(self):
        for tilt in (-1.2, -0.5, 0, 0.5, 1.2):
            self.assertEqual(page_level.correction(_page(tilt)), 0.0, tilt)

    def test_nothing_to_go_by_is_left_alone(self):
        blank = np.full((900, 700, 3), 245, np.uint8)
        self.assertEqual(page_level.correction(blank), 0.0)
        noise = np.random.default_rng(2).integers(
            0, 255, (900, 700, 3), dtype=np.uint8
        )
        self.assertEqual(page_level.correction(noise), 0.0)

    def test_the_whole_photo_is_kept(self):
        page = _page()
        out = page_level.levelled(page, 5)
        self.assertGreater(out.shape[0], page.shape[0])
        self.assertGreater(out.shape[1], page.shape[1])
        self.assertAlmostEqual(
            float((out < 128).sum()) / float((page < 128).sum()), 1, delta=0.05
        )


class TestReadingSlips(unittest.TestCase):
    def test_a_gap_over_missed_words_is_no_gap(self):
        self.assertEqual(letter_geometry.gap_limit([]), 0.0)
        gaps = [1.0, 1.1, 0.9, 3.0, 18.0]
        widest = letter_geometry.gap_limit(gaps)
        self.assertEqual([g for g in gaps if g <= widest], gaps[:4])

    def test_our_own_sheets_words_are_print(self):
        for text in (
            "Free to print for home and classroom use vahinitech.com",
            "Sigle-ruled, 8 mmA4 feint4 20 × 297 mmFree  print for home a",
            "Sleuled, 8 mm fei 0  mmFree  print o home and classrom",
        ):
            self.assertTrue(classify._own_sheet(text), text)
        for text in (
            "the quick brown fox jumps over the lazy dog",
            "we went home and the class was free",
            "vahini and bheema write letters every day",
        ):
            self.assertFalse(classify._own_sheet(text), text)


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient

        cls.mod = _load_server()
        cls.client = TestClient(cls.mod.app)
        real = cls.mod.recognizer.collect_lines
        cls.addClassCleanup(setattr, cls.mod.recognizer, "collect_lines", real)
        cls.mod.recognizer.collect_lines = lambda _arr, _lang: (
            [dict(l) for l in SENTENCES],
            "",
            "paddle",
            {},
        )
        cls.mod.page_turn.measure = MEASURE

    def _post(self, url, raw):
        return self.client.post(
            url,
            files={"image": ("page.png", raw, "image/png")},
            data={"lang": "auto"},
        ).json()

    def test_the_answer_says_how_far(self):
        with Image.open(io.BytesIO(_raw(SAMPLE))) as opened:
            full = np.array(opened.convert("RGB"))
        raw = page_level.level_photo(full, 5)
        j = self._post("/report-python", raw)
        self.assertTrue(j.get("ok"), j.get("error"))
        turn = j["levelled"]
        self.assertLess(abs(turn), page_level.LIMIT)
        self.assertLess(turn, 0)
        # The size is the levelled photo's, which the marks are on.
        with Image.open(io.BytesIO(raw)) as opened:
            want = page_level.levelled(np.array(opened), turn).shape
        self.assertEqual((j["photo_h"], j["photo_w"]), want[:2])
        for fmt in ("compact", "expanded"):
            got = self._post(
                f"/api/v2/reports?format={fmt}&include=evidence", raw
            )
            self.assertEqual(got.get("levelled"), turn, fmt)

    def test_a_straight_photo_carries_nothing(self):
        with Image.open(io.BytesIO(_raw(SAMPLE))) as opened:
            full = np.array(opened.convert("RGB"))
        j = self._post("/report-python", page_level.level_photo(full, 0.0))
        self.assertTrue(j.get("ok"), j.get("error"))
        self.assertNotIn("levelled", j)


if __name__ == "__main__":
    unittest.main()

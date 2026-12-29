# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Word gaps are counted in the line's small letters, not in its outline's
height (vahini-web#486): the same gap on a line with no tall letter or
tail must not look wider."""

import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import scoring  # noqa: E402
from vision import letter_geometry, marked_places  # noqa: E402

XH = 24
GAP = 36  # between words
LOW_LINE = "sun can see more an ox"  # small letters only
TALL_LINE = "the bell had held old hats"


def _page(texts, wide=None):
    """Each text as box letters XH tall (tall ones twice that), GAP
    between words; wide: (line, gap) drawn at three times GAP. The
    outline of a line is tight round its ink, as the reader's is."""
    img = np.full((60 + 110 * len(texts), 1100, 3), 245, np.uint8)
    lines = []
    for n, text in enumerate(texts):
        base, x = 80 + 110 * n, 40
        words = text.split()
        for w, word in enumerate(words):
            for ch in word:
                if ch in "bdhklt":
                    img[base - 2 * XH : base, x : x + 3] = 20
                img[base - XH : base, x : x + 14] = 20
                img[base - XH + 3 : base - 3, x + 3 : x + 11] = 245
                x += 20
            x += (3 * GAP if wide == (n, w) else GAP) - 6
        top = base - (2 * XH if set(text) & set("bdhklt") else XH) - 3
        lines.append(
            {
                "text": text,
                "score": 0.9,
                "evidence_id": f"line_{n + 1}",
                "box": [36, top, x - 40 - GAP + 14, base + 3 - top],
            }
        )
    return img, lines


def _spacing(img, lines):
    fx = scoring._extract_features(img, lines, {})  # pylint: disable=W0212
    geo = letter_geometry.measure_page(img, lines)
    marks = marked_places._gap_places(img, lines, geo)  # pylint: disable=W0212
    return fx, [m for m in marks if m["role"] == "look"]


class WordGapUnits(unittest.TestCase):
    def test_equal_gaps_are_even_whatever_letters_the_line_has(self):
        fx, look = _spacing(*_page([TALL_LINE, LOW_LINE, TALL_LINE]))
        self.assertGreaterEqual(fx["word_gap_count"], 15)
        self.assertLess(fx["word_gap_spread"], 0.05)
        self.assertEqual(fx["word_gaps_odd"], 0.0)
        self.assertEqual(look, [])

    def test_a_wide_gap_is_still_the_one_marked(self):
        fx, look = _spacing(
            *_page([TALL_LINE, LOW_LINE, TALL_LINE], wide=(0, 2))
        )
        self.assertGreater(fx["word_gaps_odd"], 0.0)
        self.assertEqual(len(look), 1)
        self.assertEqual(look[0]["region_id"], "line_1")
        self.assertEqual(look[0]["direction"], "wider")

    def test_a_joined_page_with_a_tail_on_every_line_is_measured(self):
        # Five joined lines; on each the first word's tail runs under the
        # second. Every line lost all its gaps, so Word Spacing was not
        # measured (#388).
        img, lines = _page([LOW_LINE] * 5)
        for n, line in enumerate(lines):
            base, x = 80 + 110 * n, 40
            for w, word in enumerate(line["text"].split()):
                end = x + 20 * len(word) - 6
                img[base - 3 : base, x:end] = 20
                if w == 0:
                    img[base : base + 9, end - 3 : end] = 20
                    img[base + 6 : base + 9, end - 3 : end + 60] = 20
                x += 20 * len(word) + GAP - 6
            line["box"][3] += 9
        fx, look = _spacing(img, lines)
        self.assertEqual(fx["word_gap_count"], 20)
        self.assertLess(fx["word_gap_spread"], 0.05)
        self.assertEqual(look, [])

    def test_a_line_that_did_not_measure_takes_the_pages_usual(self):
        box = {"box": [0, 0, 500, 50]}
        geo = [{"xheight": 20}, None, {"xheight": 24}, {"xheight": 49}]
        self.assertEqual(
            letter_geometry.gap_units([box] * 4, geo), [20, 22, 24, 22]
        )

    def test_a_page_that_did_not_measure_keeps_its_outlines(self):
        lines = [{"box": [0, 0, 500, 50]}, {"box": [0, 0, 500, 40]}]
        self.assertEqual(
            letter_geometry.gap_units(lines, [None, None]), [50, 40]
        )


if __name__ == "__main__":
    unittest.main()

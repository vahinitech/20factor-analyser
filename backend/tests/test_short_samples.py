# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""A page of one or two lines gets no overall score (vahini-web#480),
and a factor the page holds too little to measure is not measured
instead of scored from something else (vahini-web#484)."""

import json
import os
import sys
import unittest

HERE = os.path.dirname(__file__)
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import benchmark
import scoring
from report import compact_reports
from scoring_parts import availability
from scoring_parts.page import written_lines


def _boxes(*boxes):
    return [{"box": list(b)} for b in boxes]


class WrittenLines(unittest.TestCase):
    def test_a_line_read_in_pieces_counts_once(self):
        self.assertEqual(
            written_lines(_boxes((0, 0, 200, 40), (220, 6, 300, 38))), 1
        )

    def test_lines_written_close_together_count_each(self):
        # Boxes that overlap by a third of their height: one above the
        # other, so two lines.
        self.assertEqual(
            written_lines(
                _boxes((0, 0, 500, 60), (5, 38, 480, 60), (0, 76, 500, 60))
            ),
            3,
        )

    def test_no_lines(self):
        self.assertEqual(written_lines([]), 0)


class RealPage(unittest.TestCase):
    """A real four-line page of the benchmark whose lines are close."""

    @classmethod
    def setUpClass(cls):
        folder, meta = benchmark._load_set("uji-clean")
        raw, cls.arr = benchmark._image(folder, "UJI_W15", meta)
        with open(
            os.path.join(folder, "reader", "UJI_W15.json"), encoding="utf-8"
        ) as f:
            reader = json.load(f)
        _, hand, _ = benchmark._analyse(cls.arr, raw, reader, meta)
        cls.lines = sorted(hand, key=lambda l: l["box"][1])

    def _page(self, n):
        return scoring.build_analysis(self.arr, self.lines[:n], {}).to_dict()

    def test_three_lines_have_an_overall_and_two_have_none(self):
        self.assertIsNotNone(self._page(4)["overall"])
        self.assertIsNotNone(self._page(3)["overall"])
        for n in (1, 2):
            page = self._page(n)
            self.assertIsNone(page["overall"], n)
            self.assertIsNone(page["overallMeasured"], n)
            # The findings stay.
            self.assertGreater(page["measuredCount"], 8)

    def test_the_compact_report_carries_no_overall(self):
        report = compact_reports.build_compact(
            {"ok": True, "analysis": self._page(1), "full_text": "a page"},
            {"tier": "free", "plan_tier": "free"},
        )
        self.assertIsNone(report["summary"]["score"])
        self.assertTrue(any(f["s"] is not None for f in report["factors"]))

    def test_one_line_does_not_score_tall_letters_by_their_share(self):
        tall = self._page(1)["results"][5]
        self.assertEqual(tall["n"], 6)
        self.assertTrue(tall["unmeasured"])
        self.assertEqual(tall["unmeasuredKind"], "insufficient")
        self.assertFalse(self._page(4)["results"][5]["unmeasured"])


class NoStandIns(unittest.TestCase):
    ALL = frozenset(
        ("rows", "words", "graphemes", "confidence", "classes", "zones")
        + ("apart",)
    )
    FX = {"word_gap_count": 9, "bowl_share": 0.9, "left_spread": 0.01}

    def test_a_missing_measurement_is_not_measured(self):
        measured = dict(self.FX, letter_gap_spread=0.2, slant_std=4.0)
        for n, key in ((9, "letter_gap_spread"), (17, "slant_std")):
            self.assertIsNone(availability.missing_kind(n, measured, self.ALL))
            short = dict(measured, **{key: None})
            self.assertEqual(
                availability.missing_kind(n, short, self.ALL), "insufficient"
            )
            self.assertIn(
                "at least", availability.unmeasured_reason("insufficient", n)
            )

    def test_letters_with_no_classes_are_still_a_matter_of_script(self):
        self.assertEqual(
            availability.missing_kind(
                6, self.FX, self.ALL - {"zones", "classes"}
            ),
            "script",
        )


if __name__ == "__main__":
    unittest.main()

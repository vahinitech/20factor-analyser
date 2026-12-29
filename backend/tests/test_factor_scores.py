# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Each factor measured from the ink moves with what it is named for
(scoring._score_factor_map), and falls back to its older stand-in only
when the page is too small to measure. The planted-page check of the
same factors is scripts/factor_tests.py."""

import os
import sys
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import scoring  # noqa: E402
from scoring_parts.features import (  # noqa: E402
    _letter_spacing,
    _stroke_features,
    _word_spacing,
)
from scoring_parts.margin import (  # noqa: E402
    margin_rows,
    margin_spread,
)

BASE = {
    "avg_score": 0.9,
    "height_cv": 0.1,
    "char_w_cv": 0.2,
    "width_cv": 0.1,
    "size_cv": 0.1,
    "size_basis": "words",
    "words_off_size": 0.0,
    "tall_ratio": 0.34,
    "line_slope_abs": 0.5,
    "line_slope_std": 0.5,
    "word_gap_cv": 0.3,
    "word_gap_spread": 0.1,
    "word_gaps_odd": 0.0,
    "word_gap_count": 10,
    "left_cv": 0.02,
    "left_spread": 0.002,
    "ink_cv": 0.2,
    "n_chars": 100,
    "n_words": 20,
    "digits_ratio": 0.0,
    "bowl_share": 1.0,
    "letter_gap_cv": 0.5,
    "letter_gap_spread": 0.05,
    "letter_gaps_odd": 0.0,
    "words_spaced_off": 0.0,
    "line_wave": 0.01,
    "line_lean_std": 1.5,
    "slant_std": 6.0,
    "words_off_line": 0.0,
}


def score(n, **change):
    return scoring._score_factor_map(  # pylint: disable=protected-access
        {**BASE, **change}
    )[n]


class TestFactorScores(unittest.TestCase):
    def test_open_bowls_lower_loop_closure(self):
        self.assertEqual(score(3), 10.0)
        self.assertLess(score(3, bowl_share=0.6), 7.0)

    def test_a_sunken_word_lowers_baseline_alignment(self):
        self.assertLess(score(7, words_off_line=0.05), score(7) - 0.5)

    def test_one_word_off_size_lowers_size_consistency(self):
        self.assertLess(score(5, words_off_size=0.04), score(5) - 0.5)

    def test_uneven_letter_gaps_lower_letter_spacing(self):
        self.assertLess(score(9, letter_gap_spread=0.2), score(9) - 1.5)

    def test_odd_letter_gaps_and_spaced_words_lower_letter_spacing(self):
        self.assertLess(score(9, letter_gaps_odd=0.05), score(9) - 0.2)
        self.assertLess(score(9, words_spaced_off=0.04), score(9) - 1.0)

    def test_uneven_word_gaps_lower_word_spacing(self):
        self.assertLess(score(8, word_gap_spread=0.6), score(8) - 4.0)
        # One odd gap among twenty costs a point.
        self.assertAlmostEqual(score(8, word_gaps_odd=0.05), score(8) - 1.0)

    def test_a_wavy_line_lowers_line_straightness(self):
        self.assertLess(score(11, line_wave=0.2), score(11) - 3.0)

    def test_a_slope_counts_once_in_baseline_alignment(self):
        self.assertLess(score(7, line_slope_abs=4.0), score(7) - 4.0)
        self.assertEqual(score(11, line_slope_abs=4.0), score(11))
        self.assertEqual(score(12, line_slope_std=4.0), score(12))

    def test_a_line_leaning_another_way_lowers_vertical_alignment(self):
        # One line of four leaning 25 degrees: a spread of 12.5.
        self.assertLess(score(12, line_lean_std=12.5), score(12) - 5.0)

    def test_uneven_line_heights_leave_letter_formation_alone(self):
        self.assertEqual(score(1, height_cv=0.6), score(1))

    def test_neatness_leaves_out_a_wave_nobody_measured(self):
        self.assertGreaterEqual(score(20, line_wave=None), score(20) - 0.5)

    def test_uneven_lean_lowers_slant_consistency(self):
        self.assertLess(score(17, slant_std=15.0), score(17) - 2.0)

    def test_stand_ins_when_too_little_to_measure(self):
        for key, n in (
            ("letter_gap_spread", 9),
            ("slant_std", 17),
        ):
            self.assertEqual(
                score(n, **{key: None}),
                scoring._score_factor_map(  # pylint: disable=W0212
                    {**BASE, key: None}
                )[n],
            )

    def test_loop_closure_has_no_stand_in_from_the_spelling(self):
        # The page is reported not measured (availability.missing_kind);
        # the map never guesses from how many loop letters were read.
        self.assertEqual(score(3, bowl_share=None), 0.0)


def loop_closure(sentences):
    # pylint: disable=import-outside-toplevel
    from test_letter_geometry import joined_page

    arr, lines = joined_page(sentences)
    result = scoring.build_analysis(arr, lines, {})
    return next(r for r in result.results if r.n == 3)


class TestLoopClosurePage(unittest.TestCase):
    def test_closed_bowls_on_a_page_are_measured(self):
        f3 = loop_closure(
            [
                "seetha and rama practise slowly with care",
                "vahini and bheema write letters every day",
            ]
        )
        self.assertFalse(f3.unmeasured)
        self.assertEqual(f3.score, 10.0)
        self.assertIn("letters with a bowl", f3.evidence)

    def test_too_few_loop_letters_is_not_measured(self):
        f3 = loop_closure(["hilly hills; thin silk", "slim kitty, tiny mill"])
        self.assertTrue(f3.unmeasured)
        self.assertEqual(f3.unmeasured_kind, "insufficient")
        self.assertIn("bowl", f3.unmeasured_reason)
        self.assertEqual(f3.value, "Not measured")


class TestNoNumberIsNoScore(unittest.TestCase):
    def test_a_measure_that_is_no_number_never_scores_full_marks(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            self.assertEqual(scoring._clamp10(bad), 0.0)
        self.assertEqual(score(12, line_lean_std=float("nan")), 0.0)


class TestMarginSpread(unittest.TestCase):
    """Margin Discipline (factor 10) from the rows' starts (#201)."""

    def test_an_even_margin_scores_full_marks(self):
        self.assertEqual(margin_spread([0.1, 0.1, 0.1, 0.1]), 0.0)
        self.assertEqual(score(10, left_spread=0.0), 10.0)

    def test_one_indented_line_among_four_is_counted(self):
        spread = margin_spread([0.1, 0.1, 0.1, 0.143])
        self.assertAlmostEqual(spread, 0.043 / 4)
        self.assertLess(score(10, left_spread=spread), 9.0)

    def test_a_date_or_title_far_right_is_left_out(self):
        self.assertEqual(margin_spread([0.1, 0.1, 0.1, 0.7]), 0.0)

    def test_a_line_starting_left_of_the_margin_is_counted(self):
        self.assertAlmostEqual(margin_spread([0.1, 0.1, 0.1, 0.0]), 0.025)

    def test_the_margin_position_does_not_change_the_spread(self):
        near = margin_spread([0.02, 0.03, 0.02, 0.04])
        far = margin_spread([0.32, 0.33, 0.32, 0.34])
        self.assertAlmostEqual(near, far)

    def test_under_three_rows_is_not_measured(self):
        self.assertIsNone(margin_spread([]))
        self.assertIsNone(margin_spread([0.3]))
        self.assertIsNone(margin_spread([0.1, 0.1]))
        # A date far right does not make the third row.
        self.assertIsNone(margin_spread([0.1, 0.1, 0.7]))
        self.assertEqual(score(10, left_spread=None), 0.0)

    def test_neatness_leaves_an_unmeasured_margin_out(self):
        with_margin = score(20, left_spread=0.0)
        without = score(20, left_spread=None)
        # Not counted as 0: the other four parts carry the blend.
        self.assertGreater(without, 8.0)
        self.assertLess(abs(with_margin - without), 1.0)

    def test_indented_paragraph_starts_are_not_marked_down(self):
        # Two paragraphs, each first line set in; the row before the
        # second ends well short of the others.
        lefts = [0.13, 0.1, 0.1, 0.13, 0.1, 0.1]
        rights = [0.9, 0.9, 0.5, 0.9, 0.9, 0.9]
        self.assertEqual(margin_rows(lefts, rights), [0.1] * 4)
        self.assertEqual(margin_spread(lefts, rights), 0.0)

    def test_a_line_set_in_mid_paragraph_is_counted(self):
        lefts = [0.1, 0.1, 0.14, 0.1, 0.1]
        rights = [0.9] * 5
        self.assertEqual(len(margin_rows(lefts, rights)), 5)
        self.assertLess(
            score(10, left_spread=margin_spread(lefts, rights)), 9.0
        )

    def test_a_small_wobble_after_a_short_row_is_counted(self):
        # Under PARA_INDENT in, it is a margin to keep, not an indent.
        lefts = [0.1, 0.1, 0.11, 0.1]
        rights = [0.9, 0.5, 0.9, 0.9]
        self.assertEqual(len(margin_rows(lefts, rights)), 4)

    def test_a_two_line_page_reports_margin_as_not_measured(self):
        arr = np.full((400, 1000, 3), 255, np.uint8)
        lines = [
            {"box": [100, y, 700, 50], "text": "word", "score": 0.9}
            for y in (100, 180)
        ]
        result = scoring.build_analysis(arr, lines, {}).to_dict()
        f10 = next(r for r in result["results"] if r["n"] == 10)
        self.assertTrue(f10["unmeasured"])
        self.assertEqual(f10["unmeasuredKind"], "insufficient")
        self.assertIn("margin", f10["unmeasuredReason"])
        self.assertEqual(f10["scoringInputs"]["features"], {"margin_rows": 2})

    def test_the_score_falls_with_the_spread(self):
        self.assertEqual(score(10, left_spread=0.03), 5.0)
        self.assertEqual(score(10, left_spread=0.2), 0.0)


if __name__ == "__main__":
    unittest.main()


class TestSpacing(unittest.TestCase):
    """Word and Letter Spacing (factors 8 and 9) from the gaps (#197)."""

    def test_even_word_gaps_have_no_spread(self):
        self.assertEqual(_word_spacing([0.2, 0.2, 0.2, 0.2]), (0.0, 0.0))

    def test_word_spread_is_the_mean_distance_from_the_median(self):
        spread, odd = _word_spacing([0.16, 0.2, 0.24, 0.2])
        self.assertAlmostEqual(spread, 0.1)
        self.assertEqual(odd, 0.0)

    def test_a_narrow_or_wide_word_gap_stands_out(self):
        even = [0.2] * 9
        self.assertAlmostEqual(_word_spacing(even + [0.05])[1], 0.1)
        self.assertAlmostEqual(_word_spacing(even + [0.6])[1], 0.1)
        # A gap a little narrower is not odd.
        self.assertEqual(_word_spacing(even + [0.12])[1], 0.0)

    def test_too_few_word_gaps_measure_nothing(self):
        self.assertEqual(_word_spacing([0.2, 0.9]), (0.0, 0.0))
        self.assertEqual(_word_spacing([0.0, 0.0, 0.0]), (0.0, 0.0))

    def test_even_letter_gaps_score_full_marks(self):
        spread, odd, off = _letter_spacing([[0.2, 0.2, 0.2]] * 3)
        self.assertEqual((spread, odd, off), (0.0, 0.0, 0.0))

    def test_a_word_compared_with_itself(self):
        # Each word even, one spaced a little wider than the other: no
        # spread, nothing odd, no word off.
        spread, odd, off = _letter_spacing([[0.2, 0.2, 0.2], [0.3, 0.3]])
        self.assertEqual((spread, odd, off), (0.0, 0.0, 0.0))

    def test_one_wide_gap_inside_a_word_is_odd(self):
        spread, odd, _off = _letter_spacing([[0.2, 0.2, 0.2, 0.6], [0.2] * 4])
        self.assertAlmostEqual(odd, 1 / 8)
        # One gap cannot set the spread; it is counted as odd instead.
        self.assertEqual(spread, 0.0)

    def test_a_word_written_with_its_letters_apart(self):
        words = [[0.2, 0.2, 0.2]] * 4 + [[0.6, 0.6, 0.6]]
        self.assertAlmostEqual(_letter_spacing(words)[2], 0.2)

    def test_tiny_gaps_are_compared_with_the_floor(self):
        # Touching letters (gaps 0 and 0.02) are not a doubling.
        spread, odd, _off = _letter_spacing([[0.0, 0.02, 0.01]] * 2)
        self.assertLess(spread, 0.2)
        self.assertEqual(odd, 0.0)

    def test_a_line_number_is_not_letters(self):
        # "1. I" read as the word "1.I": the space after the dot is no
        # gap between letters (#418).
        def word(gaps, digits):
            return {"letter_gaps": gaps, "digits": digits, "off": 0.0}

        geo = [
            {
                "words": [word([0.9, 0.1, 0.7], True)]
                + [word([0.1, 0.1, 0.1], False) for _ in range(3)],
                "wave": None,
            }
            for _ in range(5)
        ]
        with mock.patch(
            "vision.letter_geometry.count_loops", return_value=(0, 0)
        ):
            fx = _stroke_features(geo, ["1.I go to school"] * 5)
        self.assertEqual(fx["letter_gap_spread"], 0.0)
        self.assertEqual(fx["letter_gaps_odd"], 0.0)
        self.assertEqual(fx["words_spaced_off"], 0.0)

    def test_too_few_letter_gaps_measure_nothing(self):
        self.assertEqual(_letter_spacing([[0.2], [0.2, 0.2]]), (None,) * 3)
        # Five gaps, but no word with two: nothing to compare inside.
        self.assertEqual(_letter_spacing([[0.2]] * 5), (None,) * 3)

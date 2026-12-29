# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Where a line's words break (computer_vision.line_word_breaks, #142).

When every letter stands apart, the text says where each word ends, so a
word gap narrower than the gaps between its letters is still found;
otherwise the widest gaps are the word breaks, as before."""

import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from vision import computer_vision  # noqa: E402


def letters(*xs, w=10):
    """One ink blob per letter, starting at each x."""
    return [(x, 0, w, 20) for x in xs]


def breaks(text, comps):
    line = {"text": text, "box": [0, 0, 200, 20]}
    return computer_vision.line_word_breaks(None, line, comps=comps)


class TestWordBreaks(unittest.TestCase):
    def test_a_narrow_word_gap_is_found_from_the_text(self):
        # a b | c d: letters 4 apart, the words only 3.
        comps = letters(0, 14, 27, 41)
        self.assertEqual(breaks("ab cd", comps), [(3, 24, 27)])

    def test_every_word_end_is_placed(self):
        comps = letters(0, 14, 30, 44, 58, 75)
        self.assertEqual(breaks("ab cde f", comps), [(7, 68, 75), (6, 24, 30)])

    def test_without_a_letter_per_blob_the_widest_gaps_are_taken(self):
        # Five letters read, four blobs: joined writing.
        comps = letters(0, 14, 27, 41)
        self.assertEqual(breaks("ab cde", comps), [(4, 10, 14)])

    def test_a_word_without_letters_falls_back_to_the_widest_gaps(self):
        comps = letters(0, 14, 27, 41)
        self.assertEqual(breaks("ab - cd", comps), [(4, 10, 14), (4, 37, 41)])

    def test_one_word_has_no_break(self):
        self.assertIsNone(breaks("abcd", letters(0, 14, 27, 41)))

    def test_word_gaps_follow_the_same_breaks(self):
        line = {"text": "ab cd", "box": [0, 0, 200, 20]}
        comps = letters(0, 14, 27, 41)
        got = computer_vision.line_word_breaks(None, line, 2, comps)
        self.assertEqual([g for g, _l, _r in got], [3])

    # "one two three four", each word joined, "one" reaching under "two":
    # three word breaks, two gaps left.
    TAIL = [(0, 0, 70, 20), (50, 0, 30, 20), (90, 0, 40, 20), (142, 0, 40, 20)]

    def test_a_tail_under_the_next_word_loses_only_its_own_gap(self):
        line = {"text": "one two three four", "box": [0, 0, 200, 20]}
        got = computer_vision.line_word_breaks(
            None, line, comps=self.TAIL, unit=10
        )
        self.assertEqual(got, [(12, 130, 142), (10, 80, 90)])
        self.assertIsNone(breaks(line["text"], self.TAIL))

    def test_pen_lifts_and_lost_words_are_not_kept_as_word_gaps(self):
        # Gaps of 0.2, 4 and 1 small letters; five word breaks.
        comps = [(0, 0, 40, 20), (42, 0, 40, 20), (122, 0, 40, 20)]
        comps.append((172, 0, 20, 20))
        line = {"text": "a b c d e f", "box": [0, 0, 200, 20]}
        got = computer_vision.line_word_breaks(
            None, line, comps=comps, unit=10
        )
        self.assertEqual(got, [(10, 162, 172)])
        lifts = computer_vision.line_word_breaks(
            None, line, comps=comps[:2], unit=10
        )
        self.assertIsNone(lifts)


class TestOwnInk(unittest.TestCase):
    """The ink a line counts follows the line's slope (vahini-web#486)."""

    # Four words on a line climbing 40 px over 400, 30 px tall.
    LINE = {
        "text": "one two three four",
        "box": [0, 0, 400, 70],
        "poly": [[0, 40], [400, 0], [400, 30], [0, 70]],
    }

    def own(self, line, *blobs):
        with mock.patch.object(
            computer_vision, "_line_ink_components", return_value=list(blobs)
        ):
            return computer_vision._own_ink_components(None, line)

    def test_a_climbing_line_keeps_the_words_at_its_ends(self):
        words = [
            (10, 45, 60, 18),
            (110, 35, 60, 18),
            (220, 24, 60, 18),
            (330, 13, 60, 18),
        ]
        self.assertEqual(self.own(self.LINE, *words), words)
        box = {"text": self.LINE["text"], "box": self.LINE["box"]}
        self.assertNotIn(words[3], self.own(dict(box), (330, 0, 60, 18)))

    def test_ink_of_the_next_line_is_left_out(self):
        # Under the high end: inside the box, below the line's outline.
        self.assertEqual(self.own(self.LINE, (330, 34, 60, 18)), [])

    def test_a_hanging_letter_is_the_lines_own(self):
        # A j whose middle sits at 0.90 of the outline.
        j = (200, 37, 10, 20)
        self.assertEqual(self.own(self.LINE, j), [j])

    def test_a_speck_as_low_is_the_next_lines(self):
        # The top of a tall letter below, in a gap between two words.
        speck = (200, 43, 5, 8)
        self.assertEqual(self.own(self.LINE, speck), [])

    def test_a_line_without_an_outline_uses_its_box(self):
        line = {"text": "a b", "box": [0, 0, 400, 100]}
        inside, tail = (0, 40, 10, 20), (50, 86, 10, 14)
        self.assertEqual(self.own(line, inside, tail), [inside])


if __name__ == "__main__":
    unittest.main()

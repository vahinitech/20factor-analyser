# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
#
# Tests for tbar_analysis.py: the coach's cross-bar rule. Words are drawn
# letter by letter with known stems and bars: one bar across a double t is
# the craft, two bars are extra lifts, a bar reaching the letter beside
# its t is an overshoot, and only the pair the text names is judged
# (vahini-web#491).

import os
import sys

import numpy as np

from backend.tests import function_tests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from vision.tbar_analysis import (  # noqa: E402
    _bar_runs,
    _pairs,
    _stems,
    analyze_tbars,
    line_tbar_events,
)

XH = 24  # small-letter height in px
STEP = 30  # from one letter to the next
GAP = 40  # between words
BASE = 90
TALL = "bdfhkltT"


def _page(text, bars=(), loops=False):
    """The text drawn as a page and its reader line, with the x of each
    letter's stem. A small letter is a box one x-height tall, a tall one
    a stem two x-heights tall (loops: two sides joined at the top). bars:
    (letter index, px past its stem to the left, to the right), letters
    counted without the spaces."""
    page = np.full((140, 60 + STEP * len(text) + GAP * 6, 3), 245, np.uint8)
    x, at = 30, []
    for word in text.split():
        for ch in word:
            if ch in TALL:
                page[BASE - 2 * XH : BASE, x : x + 3] = 20
                if loops and ch not in "tT":
                    page[BASE - 2 * XH : BASE, x + 8 : x + 11] = 20
                    page[BASE - 2 * XH : BASE - 2 * XH + 3, x : x + 11] = 20
            else:
                page[BASE - XH : BASE, x : x + 14] = 20
                page[BASE - XH + 3 : BASE - 3, x + 3 : x + 11] = 245
            at.append(x)
            x += STEP
        x += GAP - STEP // 2
    row = BASE - int(1.5 * XH)
    for n, left, right in bars:
        page[row : row + 3, at[n] - left : at[n] + 3 + right] = 20
    box = [26, BASE - 2 * XH - 3, x - 30, 2 * XH + 6]
    return page[:, :, 0], {"text": text, "score": 0.9, "box": box}


def _events(text, bars=(), **kw):
    page, line = _page(text, bars, **kw)
    return line_tbar_events(page, line)


# --- the pair the text names ------------------------------------------------


def test_one_bar_across_a_double_t_is_shared():
    assert _events("a butter bun", [(3, 8, STEP + 8)]) == ["shared"]


def test_two_bars_on_a_double_t_are_separate():
    assert _events("a butter bun", [(3, 8, 8), (4, 8, 8)]) == ["separate"]


def test_a_bar_reaching_the_next_letter_is_an_overshoot():
    assert _events("on the sea", [(2, 8, STEP + 6)]) == ["overshoot"]


def test_a_long_bar_that_stops_short_stays_on_its_t():
    # 80% of the way to the h: long, and not over it.
    assert _events("on the sea", [(2, 8, 22)]) == ["contained"]


def test_a_bar_running_back_over_the_letter_before_is_an_overshoot():
    # The l and t of "salt".
    assert _events("no salt on", [(5, STEP + 4, 8)]) == ["overshoot"]
    assert _events("no salt on", [(5, 8, 8)]) == ["contained"]


def test_other_tall_letters_on_the_line_are_not_judged():
    # Every line has a "the" or a "with": the l's of "hello" carry a bar
    # here and the th has none, so there is nothing to say.
    assert _events("the hello sun", [(5, 8, STEP + 8)]) == []


def test_loop_tops_are_not_bars():
    assert _events("she will bake", loops=True) == []
    assert _events("the bell sun", loops=True) == []


def test_a_capital_t_is_not_judged():
    # The top of a T is meant to be long.
    assert _events("The sun can", [(0, 8, STEP + 6)]) == []


def test_pairs_come_from_the_text():
    assert _pairs(["butter"]) == [("double", (0, 1), (0, 2))]
    assert _pairs(["the"]) == [("first", (0, 0), (0, 1))]
    assert _pairs(["at", "least"]) == [("first", (0, 0), (1, 0))]
    assert _pairs(["The", "sun"]) == []
    assert _pairs(["hello", "will"]) == []


# --- geometry that cannot be measured ---------------------------------------


def test_a_word_whose_stems_do_not_match_its_letters_is_left_out():
    page, line = _page("a butter bun", [(3, 8, STEP + 8)])
    line["text"] = "a buttle bun"  # one more tall letter than the ink has
    assert line_tbar_events(page, line) == []


def test_nothing_to_measure():
    page, line = _page("a butter bun")
    assert line_tbar_events(page, line) == []  # no bars
    assert line_tbar_events(page, {"text": "butter"}) == []  # no box
    blank = np.full_like(page, 245)
    assert line_tbar_events(blank, line) == []


def test_helpers_return_nothing_for_an_empty_band():
    ink = np.zeros((40, 20), dtype=bool)
    assert _stems(ink, 0, 16) == []
    assert _stems(ink, 20, 16) == []
    assert _bar_runs(ink, 20, 16) == []


def test_a_wide_blob_is_not_a_stem():
    ink = np.zeros((40, 40), dtype=bool)
    ink[:, 5:30] = True
    assert _stems(ink, 20, 16) == []


# --- page-level aggregation and honesty -------------------------------------


def _profile(text, bars=()):
    page, line = _page(text, bars)
    return analyze_tbars(page, [{"text": "a butter", "score": 0.9}, line])


def test_a_page_without_the_pairs_is_unavailable():
    page, line = _page("sunny morning")
    out = analyze_tbars(page, [line])
    assert out["available"] is False
    assert "no double-t" in out["reason"]


def test_a_pair_with_no_bars_is_unavailable():
    out = _profile("a butter bun")
    assert out["available"] is False
    assert "not measurable" in out["reason"]


def test_each_event_raises_its_own_flag():
    shared = _profile("a butter bun", [(3, 8, STEP + 8)])
    assert (shared["available"], shared["sharedBars"]) == (True, 1)
    assert shared["flags"] == ["double-t-single-bar"]
    separate = _profile("a butter bun", [(3, 8, 8), (4, 8, 8)])
    assert separate["separateBars"] == 1
    assert separate["flags"] == ["double-t-extra-lifts"]
    over = _profile("on the sea", [(2, 8, STEP + 6)])
    assert over["overshoots"] == 1
    assert over["flags"] == ["t-bar-overshoot"]
    kept = _profile("on the sea", [(2, 8, 8)])
    assert (kept["containedBars"], kept["flags"]) == (1, [])


# --- full-pipeline integration ----------------------------------------------


def _report(text, bars):
    from scoring import build_analysis

    page, line = _page(text, bars)
    rgb = np.stack([page] * 3, axis=-1)
    d = build_analysis(rgb, [line], layout={}).to_dict()
    return d["tbarProfile"], {r["n"]: r["evidence"] for r in d["results"]}


def test_the_report_names_a_shared_bar_under_pen_lifts():
    profile, evidence = _report("a butter bun", [(3, 8, STEP + 8)])
    assert (profile["available"], profile["sharedBars"]) == (True, 1)
    assert "1 shared double-t bar(s)" in evidence[16]
    assert "Cross-bar check" not in evidence[1]


def test_the_report_names_an_overshoot_under_letter_formation():
    profile, evidence = _report("on the sea", [(2, 8, STEP + 6)])
    assert profile["overshoots"] == 1
    assert "1 t-bar(s) ride over the neighbouring tall letter" in evidence[1]
    assert "Cross-bar check" not in evidence[16]


# unittest discovery collects TestCase classes only (#228).
FunctionTests = function_tests(globals())

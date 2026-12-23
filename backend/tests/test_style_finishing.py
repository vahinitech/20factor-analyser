# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
#
# Tests for style_analysis.py (cursive / print / mixed classification
# by connected components per word) and finishing_letters.py (the ten
# finishing letters tip). Synthetic words are drawn with known
# connectivity: a cursive word is one joined stroke, a print word is
# one stroke per letter, so the classification is checked against
# ground truth by construction.

import os
import sys

import numpy as np

from backend.tests import function_tests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from vision.finishing_letters import analyze_finishing_letters  # noqa: E402
from vision.style_analysis import analyze_style  # noqa: E402

H_M = 16


def _blank_page(width=520):
    return np.full((120, width), 245, dtype=np.uint8)


def _draw_word(page, y_mid, x, letters, joined):
    """One synthetic word: `letters` wide strokes of x-height H_M, 6 px
    apart. joined=True links them with a thin baseline stroke (cursive:
    one component); joined=False leaves them separate (print: one
    component per letter). Letter strokes are wide and the connector
    thin so the dense-band finder still sees the full x-height as the
    middle zone. Returns the width used."""
    lw, gap = 8, 6
    for i in range(letters):
        lx = x + i * (lw + gap)
        page[y_mid : y_mid + H_M, lx : lx + lw] = 20
    if joined:
        page[
            y_mid + H_M - 1 : y_mid + H_M,
            x : x + letters * (lw + gap) - gap,
        ] = 20
    return letters * (lw + gap) - gap


def _make_page(word_specs, text):
    """word_specs: list of (letters, joined). Words separated by 2
    x-heights so the cluster splitter sees them as words."""
    page = _blank_page()
    x = 30
    for letters, joined in word_specs:
        used = _draw_word(page, 40, x, letters, joined)
        x += used + 2 * H_M
    lines = [
        {
            "text": text,
            "score": 0.9,
            "box": [30, 40, x - 30, H_M],
        }
    ]
    return page, lines


# --- style classification against constructed connectivity ------------------


def test_cursive_page_is_classified_cursive_and_good():
    page, lines = _make_page(
        [(5, True), (4, True), (5, True), (6, True)],
        "these words flow joined",
    )
    out = analyze_style(page, lines)
    assert out["available"] is True
    assert out["verdict"] == "cursive"
    assert out["quality"] == "good"


def test_print_page_is_classified_print_and_good():
    page, lines = _make_page(
        [(5, False), (4, False), (5, False), (6, False)],
        "these words stay apart",
    )
    out = analyze_style(page, lines)
    assert out["available"] is True
    assert out["verdict"] == "print"
    assert out["quality"] == "good"


def test_mixed_page_needs_change_with_advice():
    page, lines = _make_page(
        [(5, True), (4, False), (5, True), (6, False)],
        "these words keep switching",
    )
    out = analyze_style(page, lines)
    assert out["available"] is True
    assert out["verdict"] == "mixed"
    assert out["quality"] == "needs-change"
    assert "sign if i cant" in out["advice"]


def test_sparse_page_is_unavailable():
    page = _blank_page()
    lines = [{"text": "hi", "score": 0.9, "box": [30, 40, 40, H_M]}]
    out = analyze_style(page, lines)
    assert out["available"] is False


# --- what used to turn joined writing into print (vahini-web#481) ------------


def _joined_page():
    return _make_page(
        [(5, True), (4, True), (5, True), (6, True)],
        "these words flow joined",
    )


def test_tails_of_the_line_above_do_not_join_the_words_up():
    # Thin tails from another line hang into the gaps between the words:
    # the padded crop then has no empty column, and the whole line was
    # one "word" in many pieces.
    page, lines = _joined_page()
    for x in range(30, 440, 9):
        page[22:36, x : x + 2] = 20
    lines.append({"text": "", "score": 0.9, "box": [30, 6, 410, 30]})
    out = analyze_style(page, lines)
    assert out["verdict"] == "cursive"
    assert out["wordsUsed"] == 4


def test_the_dot_of_an_i_is_not_a_pen_lift():
    page, lines = _joined_page()
    lines[0]["text"] = "thiis inks slide inside"
    x = 30
    for letters in (5, 4, 5, 6):
        page[34:37, x + 15 : x + 18] = 20
        x += letters * 14 - 6 + 2 * H_M
    lines[0]["box"] = [30, 33, x - 30, H_M + 7]
    assert analyze_style(page, lines)["verdict"] == "cursive"


def test_two_letter_words_do_not_decide_the_style():
    # "to", "of" and "is" lifted once each, the longer words joined.
    page, lines = _make_page(
        [(2, False), (5, True), (2, False), (5, True), (4, True), (5, True)],
        "to these of words flow along",
    )
    out = analyze_style(page, lines)
    assert out["verdict"] == "cursive"
    assert out["wordsUsed"] == 4


def test_text_that_does_not_fit_the_ink_gives_no_verdict():
    # Six pieces where the reader read a three-letter word: it read
    # something else, so the ink says nothing about joins.
    page, lines = _make_page([(6, False)] * 4, "the cat sat too")
    out = analyze_style(page, lines)
    assert out["available"] is False


def test_joined_ink_is_seen_when_the_reader_missed_words():
    # Four joined words, one of them read: the text would call the row
    # one word lifted three times (a page read in pieces, #277).
    page, lines = _joined_page()
    lines[0]["text"] = "words"
    out = analyze_style(page, lines)
    assert out["verdict"] == "cursive"
    assert out["wordsUsed"] == 1


def test_narrow_pieces_without_text_are_not_called_print():
    # Separate letters, or a joined word whose hairlines did not show:
    # the ink alone cannot tell, so there is no verdict.
    page, lines = _make_page([(5, False)] * 4, "words")
    assert analyze_style(page, lines)["available"] is False


def test_shares_add_up_and_are_never_negative():
    page, lines = _joined_page()
    shares = analyze_style(page, lines)["shares"]
    assert min(shares.values()) >= 0.0
    assert abs(sum(shares.values()) - 1.0) < 0.02


# --- the ten finishing letters ----------------------------------------------


def test_finishing_letters_tip_with_examples():
    lines = [
        {"text": "my hand can hold it"},
        {"text": "the sun is warm"},
    ]
    out = analyze_finishing_letters(lines)
    assert out["available"] is True
    # hand(d), can(n), hold(d), it(t), sun(n), warm(m) all qualify
    assert out["wordCount"] == 6
    assert "hand" in [e.lower() for e in out["examples"]]
    tip = out["tip"]
    assert tip["title"] == "The 10 letters that improve your handwriting"
    assert "small upward stroke" in tip["text"]
    assert "'hand'" in tip["text"].lower()


def test_no_qualifying_words_is_unavailable():
    lines = [{"text": "go see ozzy"}]  # o/e/y are not finishing letters
    out = analyze_finishing_letters(lines)
    assert out["available"] is False


def test_single_letter_words_a_and_i_qualify():
    # "a" and "I" are common one-letter words ending in finishing
    # letters; the tokenizer must not drop them just for being short.
    lines = [{"text": "I saw a dog run by"}]
    out = analyze_finishing_letters(lines)
    assert out["available"] is True
    examples_lower = [e.lower() for e in out["examples"]]
    assert "a" in examples_lower
    assert "i" in examples_lower


# --- integration ------------------------------------------------------------


def test_build_analysis_reports_style_and_tips():
    from scoring import build_analysis

    page, lines = _make_page(
        [(5, True), (4, False), (5, True), (6, False)],
        "my hand kept switching styles",
    )
    rgb = np.stack([page] * 3, axis=-1)
    d = build_analysis(rgb, lines, layout={}).to_dict()
    assert "styleProfile" in d
    assert "coachTips" in d
    tips = d["coachTips"]
    assert isinstance(tips, list)
    ids = [tp["id"] for tp in tips]
    # 'hand' gates the finishing-letters tip on this page
    assert "finishing-letters" in ids
    if d["styleProfile"].get("verdict") == "mixed":
        assert "one-style-only" in ids
        f15 = [r for r in d["results"] if r["n"] == 15][0]
        assert "Style check" in f15["evidence"]


# unittest discovery collects TestCase classes only (#228).
FunctionTests = function_tests(globals())

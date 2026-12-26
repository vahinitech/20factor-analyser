# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
#
# spatial.py - the Spatial section's formulas, factors 7 to 12:
# spacing, baseline and layout.

from scoring_parts.stats import _clamp10

# Word Spacing loses all marks when the word gaps stray from their
# median, on average, by as much as the median; Letter Spacing when a
# typical letter gap sits half its word's median gap away
# (features._word_spacing, _letter_spacing, #197). How high neat
# writing scores is set later from neat pages (scripts/calibrate.py).
WORD_GAP_SCALE = 1.0
LETTER_GAP_SCALE = 0.5
# Line Straightness: the most wandering line's drift off its baseline,
# in small letters, that loses every mark. A quarter of a small letter
# costs 5 points, as it did beside the slope (vahini-web#492). Half that
# scale gave neat joined writing 0 to 2: its line has a few whole-word
# shapes to follow, not letters, and those measure up to 0.3.
WAVE_SCALE = 0.5
# Margin Discipline: how far, as a share of the writing's width, the
# rows' starts stray from the margin on average before every mark is lost.
MARGIN_SCALE = 0.06
# Vertical Alignment: the spread of the lines' lean, in degrees, that
# loses every mark. On the real benchmark pages it is 0 to 6 degrees; one
# line of four leaning 25 degrees gives 12.
LINE_LEAN_SCALE = 20.0


def add_scores(fx, s):
    """Adds factors 7 to 12 to s, the page's scores by factor number."""
    # Less up to 5 points as the share of words sitting off their line
    # reaches 25%: one sunken word does not turn a line.
    s[7] = _clamp10(
        (1.0 - min(1.0, fx["line_slope_abs"] / 8.0)) * 10.0
        - 5.0 * min(1.0, (fx.get("words_off_line") or 0.0) / 0.25)
    )
    # Less up to 2 points as the share of word gaps that stand out (under
    # half or over twice the median) reaches 10%: one odd gap among
    # twenty costs a point, as one word off size does for Size.
    s[8] = _clamp10(
        (1.0 - min(1.0, fx["word_gap_spread"] / WORD_GAP_SCALE)) * 10.0
        - 2.0 * min(1.0, (fx.get("word_gaps_odd") or 0.0) / 0.10)
    )
    if fx.get("letter_gap_spread") is not None:
        # Less up to 1 point as the share of letter gaps over twice their
        # word's reaches 20%, and up to 3 as the share of words written
        # with their letters apart reaches 10%.
        spread = fx["letter_gap_spread"] / LETTER_GAP_SCALE
        s[9] = _clamp10(
            (1.0 - min(1.0, spread)) * 10.0
            - 1.0 * min(1.0, (fx.get("letter_gaps_odd") or 0.0) / 0.20)
            - 3.0 * min(1.0, (fx.get("words_spaced_off") or 0.0) / 0.10)
        )
    else:
        s[9] = _clamp10((1.0 - min(1.0, fx["char_w_cv"] / 1.2)) * 10.0)
    # 0.0 stands in when too few rows start at the margin; the factor is
    # then not measured (availability.py) and the blends leave it out.
    s[10] = (
        _clamp10((1.0 - min(1.0, fx["left_spread"] / MARGIN_SCALE)) * 10.0)
        if fx.get("left_spread") is not None
        else 0.0
    )
    # A straight line does not wave, whichever way it slopes: the slope is
    # Baseline Alignment's (7), and counting it here too took marks off a
    # sloping page twice (vahini-web#492). 0.0 stands in where nothing
    # was measured; the factor is then not measured (availability.py).
    wave = fx.get("line_wave")
    s[11] = (
        _clamp10((1.0 - wave / WAVE_SCALE) * 10.0) if wave is not None else 0.0
    )
    # Whether the upright strokes lean the same way from one line to the
    # next. It was the spread of the lines' slopes, so its advice about
    # upright strokes had nothing behind it (vahini-web#492). Slant
    # Consistency (17) compares single words.
    lean = fx.get("line_lean_std")
    s[12] = (
        _clamp10((1.0 - lean / LINE_LEAN_SCALE) * 10.0)
        if lean is not None
        else 0.0
    )

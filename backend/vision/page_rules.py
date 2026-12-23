# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Printed notebook rules, found and painted out before a page's ink is
measured (vahini-web#483).

A rule under the writing joins every letter that stands on it into one
blob as wide as the page. ink_geometry.py drops such a blob as a border,
and the letters with it.

zone_analysis.find_ruling reads a level ruling off whole pixel rows. A
photo is seldom level, so here each rule is followed across the page:

1. A pixel may be a rule's when it is dark and the paper shows RULE_THICK
   rows above and below it. Where a letter stands on the rule or crosses
   it, the paper does not show and the column says nothing either way.
2. The straight line that most of those pixels share is taken, then the
   next, and so on (_lines). Letters break a rule into pieces, so it is
   looked for across the whole page and not piece by piece. A smooth curve
   goes through each one (_curve), as a page is seldom flat either.
3. It is a rule when its pixels lie on that curve in RULE_COVER of the
   columns that could show it. The feet of a row of letters line up too,
   but they wander by a few pixels, and there is paper between words.
4. The rule's band is painted with the paper's colour, except on pixels
   darker than the rule (the pen's) and where a stroke as pale as the rule
   comes into it (pencil): a letter keeps its ink.
"""

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None

RULE_THICK = 4  # pixels
RULE_DARK = 25  # grey levels darker than the paper
RULE_SPAN = 0.25  # of the page width
# Of the columns that could show it. On the unruled benchmark pages the feet
# of a row of letters reach 0.65 at most (neat joined writing); clear rules on
# the ruled ones start at 0.77. A rule missed leaves the page as it was.
RULE_COVER = 0.75
RUN = 9  # pixels of rule in a row, at least: shorter bits are letters'
MAX_ANGLE = 6.0  # degrees either way
ANGLE_STEP = 0.25
SAME_PAPER = 1.5  # degrees: a page's rules run nearly the same way
MAX_LINES = 80
PEN_DARKER = 0.25  # than the rule, as a share of the rule's own contrast
ON_CURVE = 2.5  # pixels from the curve, still the rule
NEAR = 6.0  # pixels from the straight line: the rule's curve and width


def _shifted(gray, rows):
    """The page moved down by rows (up when negative), paper let in."""
    out = np.full_like(gray, 255)
    if rows > 0:
        out[rows:] = gray[:-rows]
    else:
        out[:rows] = gray[-rows:]
    return out


def _curve(xs, ys):
    """The smooth curve through a rule's pixels (a parabola), fitted
    again without the pixels far from it: letters' strokes in the same
    piece must not bend it."""
    keep = np.ones(xs.size, bool)
    fit = np.polyfit(xs, ys, 1)
    for reach, degree in ((6.0, 1), (4.0, 2), (2.0, 2), (1.5, 2)):
        near = np.abs(ys - np.polyval(fit, xs)) <= reach
        if near.sum() < 20:
            break
        keep = near
        fit = np.polyfit(xs[keep], ys[keep], degree)
    return fit


def _lines(thin, most=MAX_LINES):
    """(curve, xs) for each straight line that holds enough rule-like
    pixels to be a rule, the fullest first: the curve through them and
    the columns of the pixels on it. The curve is fitted near the line,
    then again along itself, as a bowed rule leaves the line at the
    page's edges."""
    h, w = thin.shape
    runs = cv2.dilate(thin, np.ones((3, 1), np.uint8))
    runs = cv2.morphologyEx(runs, cv2.MORPH_OPEN, np.ones((1, RUN), np.uint8))
    ys, xs = np.nonzero((runs > 0) & (thin > 0))
    slopes = np.tan(
        np.radians(np.arange(-MAX_ANGLE, MAX_ANGLE + 0.01, ANGLE_STEP))
    )
    reach = int(np.ceil(np.abs(slopes).max() * w)) + 2
    out = []
    while len(out) < most:
        best = (0, 0.0, 0)
        for slope in slopes:
            at = np.rint(ys - slope * xs).astype(int) + reach
            votes = np.bincount(at, minlength=h + 2 * reach)
            votes = np.convolve(votes, np.ones(3), mode="same")
            top = int(np.argmax(votes))
            if votes[top] > best[0]:
                best = (votes[top], slope, top - reach)
        if best[0] < RULE_SPAN * RULE_COVER * w:
            break
        _count, slope, start = best
        off = np.abs(ys - slope * xs - start)
        used = off <= NEAR
        fit = _curve(xs[used], ys[used])
        for _ in range(2):
            on = np.abs(ys - np.polyval(fit, xs)) <= ON_CURVE
            if on.sum() < 20:
                break
            fit = _curve(xs[on], ys[on])
        on = np.abs(ys - np.polyval(fit, xs)) <= ON_CURVE
        out.append((fit, xs[on]))
        xs, ys = xs[~(on | used)], ys[~(on | used)]
        if len(out) == 1:
            turn = np.degrees(np.arctan(slopes) - np.arctan(slope))
            slopes = slopes[np.abs(turn) <= SAME_PAPER]
    return out


def _paper(gray):
    """(paper, clear, dark): the paper's level around each pixel, where
    the paper shows above and below it, and where it is darker."""
    k = RULE_THICK
    paper = cv2.dilate(gray, np.ones((2 * k + 1, 15), np.uint8))
    paper = paper.astype(np.int16)
    light = paper - RULE_DARK // 2
    clear = (_shifted(gray, k) >= light) & (_shifted(gray, -k) >= light)
    return paper, clear, gray < paper - RULE_DARK


def drift(gray):
    """How far the page's clearest printed line drops below its own left
    end at each column, in whole pixels, or None without one. A page
    turned or bowed in the photo is levelled by moving each column up by
    it. A row of letters' feet can answer for the rule on a page that has
    none: whoever levels the page looks for its rules again."""
    if cv2 is None or min(gray.shape[:2]) < 40:
        return None
    _level, clear, dark = _paper(gray)
    lines = _lines((dark & clear).astype(np.uint8), 1)
    if not lines or lines[0][1].size == 0:
        return None
    cols = np.arange(gray.shape[1])
    drop = np.polyval(lines[0][0], cols)
    return np.rint(drop - drop[0]).astype(int)


def find(gray):
    """The page's printed rules as a mask of the pixels to paint, or
    None."""
    if cv2 is None or min(gray.shape[:2]) < 40:
        return None
    k = RULE_THICK
    h = gray.shape[0]
    paper, clear, dark = _paper(gray)
    thin = dark & clear
    mask = np.zeros(gray.shape[:2], bool)
    for fit, on in _lines(thin.astype(np.uint8)):
        if on.size == 0:
            continue
        cols = np.arange(on.min(), on.max() + 1)
        width = cols.size
        if width < RULE_SPAN * gray.shape[1]:
            continue
        curve = np.polyval(fit, cols)

        def at(offset, curve=curve):
            return np.clip(np.rint(curve + offset), 0, h - 1).astype(int)

        shown = clear[at(0), cols]
        there = shown & np.any([thin[at(d), cols] for d in (-1, 0, 1)], axis=0)
        if shown.sum() < RULE_SPAN * width or (
            there.sum() < RULE_COVER * shown.sum()
        ):
            continue
        deep = np.sum([thin[at(d), cols] for d in range(-k, k + 1)], axis=0)
        half = float(np.median(deep[there])) / 2.0
        # The pen is darker than the print, so its ink is kept by colour,
        # along a letter's foot too. Pencil can be as pale as the rule:
        # where such a stroke comes in, the whole column is kept.
        level = float(np.median(gray[at(0), cols][there]))
        around = float(np.median(paper[at(0), cols][there]))
        pen = level - PEN_DARKER * (around - level)
        pencil = np.zeros(width, bool)
        for d in (half + 2.0, half + 3.0):
            for rows in (at(-d), at(d)):
                pencil |= dark[rows, cols] & (gray[rows, cols] >= pen)
        for d in np.arange(-half - 1.0, half + 1.5, 0.5):
            paint = ~pencil & (gray[at(d), cols] >= pen)
            mask[at(d)[paint], cols[paint]] = True
    return mask if mask.any() else None


def without(arr):
    """The page with its printed rules painted over in the colour of the
    paper around them; the same array when it has none."""
    if cv2 is None:
        return arr
    mask = find(cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY))
    if mask is None:
        return arr
    k = RULE_THICK
    paper = cv2.dilate(arr, np.ones((2 * k + 1, 15), np.uint8))
    out = arr.copy()
    out[mask] = paper[mask]
    return out

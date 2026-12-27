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
4. A dashed rule covers less, but its dashes come at one even step. The
   page is searched again for lines whose pixels repeat that way (_dashed).
   Writing does not: neat joined letters come nearest.
5. The rule's band is painted with the paper's colour, except on pixels
   darker than the rule (the pen's) and where a stroke as pale as the rule
   comes into it (pencil): a letter keeps its ink.
"""

import hashlib
import threading

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None

RULE_THICK = 4  # pixels
# Grey levels darker than the paper: usual rules, then faint ones.
RULE_DARK = (25, 16)
PAPER_NEAR = 12  # grey levels: this close to the paper's is still paper
RULE_SPAN = 0.25  # of the page width
# Of the columns that could show it. On the unruled benchmark pages the feet
# of a row of letters reach 0.65 at most (neat joined writing); clear rules on
# the ruled ones start at 0.77. A rule missed leaves the page as it was.
RULE_COVER = 0.75
RUN = 9  # pixels of rule in a row, at least: shorter bits are letters'
# A dashed rule: how much of it is dash, at least, and how well it matches
# itself one step along (1 is a perfect repeat).
DASH_COVER = 0.4
DASH_RUN = 5  # pixels
DASH_MATCH = 0.75
DASH_STEP = 80  # pixels from one dash to the next, at most
DASH_STRETCH = 240  # pixels
DASH_SHARE = 0.6  # of the stretches
DASH_WEAK = 0.4  # match, and share, on a page known to be dashed
DASH_SOME = 0.3
MAX_ANGLE = 6.0  # degrees either way
ANGLE_STEP = 0.25
SAME_PAPER = 1.5  # degrees: a page's rules run nearly the same way
MAX_LINES = 80
REMEMBERED = 4  # pictures and levels, a thread
PEN_DARKER = 0.25  # than the rule, as a share of the rule's own contrast
ON_CURVE = 2.5  # pixels from the curve, still the rule
NEAR = 6.0  # pixels from the straight line: the rule's curve and width

_LAST = threading.local()


def _shifted(gray, rows):
    """The page moved down by rows (up when negative), paper let in."""
    out = np.full_like(gray, 255)
    if rows > 0:
        out[rows:] = gray[:-rows]
    else:
        out[:rows] = gray[-rows:]
    return out


def _fit(xs, ys, degree):
    """np.polyfit for a line or a parabola, by the normal equations. It is
    run thousands of times a page, and is several times faster."""
    middle = xs.mean()
    half = max(1.0, float(np.ptp(xs)) / 2.0)
    u = (xs - middle) / half
    powers = [np.ones_like(u), u, u * u, u * u * u, u * u * u * u]
    sums = [float(p.sum()) for p in powers[: 2 * degree + 1]]
    size = degree + 1
    left = [[sums[r + c] for c in range(size)] for r in range(size)]
    right = [float(np.dot(powers[r], ys)) for r in range(size)]
    try:
        part = np.linalg.solve(left, right)
    except np.linalg.LinAlgError:  # every pixel in one or two columns
        return np.polyfit(xs, ys, degree)
    if degree == 1:
        c, b = part
        return np.array([b / half, c - b * middle / half])
    c, b, a = part
    a, b = a / half**2, b / half
    return np.array(
        [a, b - 2 * a * middle, c - b * middle + a * middle * middle]
    )


def _curve(xs, ys):
    """The smooth curve through a rule's pixels (a parabola), fitted
    again without the pixels far from it: letters' strokes in the same
    piece must not bend it."""
    keep = np.ones(xs.size, bool)
    fit = _fit(xs, ys, 1)
    for reach, degree in ((6.0, 1), (4.0, 2), (2.0, 2), (1.5, 2)):
        near = np.abs(ys - np.polyval(fit, xs)) <= reach
        if near.sum() < 20:
            break
        keep = near
        fit = _fit(xs[keep], ys[keep], degree)
    return fit


def _repeat(there, shown):
    """(match, step): how well a stretch of a rule matches itself one step
    along, 1 for even dashes and 0 without a step, and that step."""
    size = there.size
    seen = shown.astype(np.float64)
    wave = (there - there[shown].mean()) * seen

    def overlap(values):
        spread = np.fft.rfft(values, 2 * size)
        both = np.fft.irfft(spread * np.conj(spread))
        return both[: min(DASH_STEP, size // 3)]

    match = overlap(wave) / np.maximum(overlap(seen), 1.0)
    if match[0] <= 1e-6:
        return 0.0, 0
    match = match / match[0]
    gaps = np.nonzero(match < 0.0)[0]
    # Past the first dash, where the line no longer matches itself.
    later = match[gaps[0] :] if gaps.size else match[:0]
    if later.size == 0 or later.max() <= 0.0:
        return 0.0, 0
    # Two and three steps along match as well: the first good one counts.
    first = int(np.argmax(later >= 0.9 * later.max()))
    step = first + int(np.argmax(later[first : first + 4]))
    return float(later[step]), int(gaps[0]) + step


def _stretches(there, shown):
    """_repeat for each short stretch along a rule: there marks its pixels,
    shown the columns that could show them. Short, as the step narrows
    across a photo taken at an angle."""
    found = []
    for start in range(0, there.size - DASH_STRETCH + 1, DASH_STRETCH // 2):
        part = slice(start, start + DASH_STRETCH)
        if shown[part].sum() >= 0.4 * DASH_STRETCH:
            found.append(_repeat(there[part], shown[part]))
    return found


def _step(found):
    """The step of a rule that is plainly dashed, or 0: most stretches
    repeat, each at much the same step as the one before."""
    if len(found) < 3:
        return 0
    even = [match >= DASH_MATCH for match, _step in found]
    steady = [
        abs(b - a) <= max(1.0, 0.1 * a)
        for (_m, a), (_n, b) in zip(found, found[1:])
    ]
    if min(np.mean(even), np.mean(steady)) < DASH_SHARE:
        return 0
    return float(np.median([step for _match, step in found]))


def _dashed(rules):
    """Those of the lines (_seen) that are dashed rules. On a page with a
    plainly dashed one, a line whose dashes are partly under writing counts
    on less: some stretches at the same step."""
    found = [_stretches(there, shown) for _c, _f, shown, there in rules]
    steps = [_step(f) for f in found]
    if not any(steps):
        return []
    usual = float(np.median([s for s in steps if s]))
    out = []
    for rule, own, stretches in zip(rules, steps, found):
        near = [
            match >= DASH_WEAK and abs(step - usual) <= 0.2 * usual
            for match, step in stretches
        ]
        if own or (near and np.mean(near) >= DASH_SOME):
            out.append(rule)
    return out


def _lines(thin, most=MAX_LINES, run=RUN, cover=RULE_COVER):
    """(curve, xs) for each straight line that holds enough rule-like
    pixels to be a rule, the fullest first: the curve through them and
    the columns of the pixels on it. The curve is fitted near the line,
    then again along itself, as a bowed rule leaves the line at the
    page's edges."""
    h, w = thin.shape
    runs = cv2.dilate(thin, np.ones((3, 1), np.uint8))
    runs = cv2.morphologyEx(runs, cv2.MORPH_OPEN, np.ones((1, run), np.uint8))
    ys, xs = np.nonzero((runs > 0) & (thin > 0))
    slopes = np.tan(
        np.radians(np.arange(-MAX_ANGLE, MAX_ANGLE + 0.01, ANGLE_STEP))
    )
    reach = int(np.ceil(np.abs(slopes).max() * w)) + 2
    # Each slope's rise at each column, whole pixels, kept above zero.
    shifts = np.rint(-slopes[:, None] * np.arange(w)).astype(int) + reach
    out = []
    while len(out) < most:
        best = (0, 0.0, 0)
        for slope, shift in zip(slopes, shifts):
            votes = np.bincount(ys + shift[xs], minlength=h + 2 * reach)
            votes = np.convolve(votes, np.ones(3), mode="same")
            top = int(np.argmax(votes))
            if votes[top] > best[0]:
                best = (votes[top], slope, top - reach)
        if best[0] < RULE_SPAN * cover * w:
            break
        _count, slope, start = best
        off = np.abs(ys - slope * xs - start)
        used = off <= NEAR
        fit = _curve(xs[used], ys[used])
        last = None
        for _ in range(2):
            on = np.abs(ys - np.polyval(fit, xs)) <= ON_CURVE
            if on.sum() < 20 or (last is not None and (on == last).all()):
                break
            fit = _curve(xs[on], ys[on])
            last = on
        on = np.abs(ys - np.polyval(fit, xs)) <= ON_CURVE
        out.append((fit, xs[on]))
        xs, ys = xs[~(on | used)], ys[~(on | used)]
        if len(out) == 1:
            turn = np.degrees(np.arctan(slopes) - np.arctan(slope))
            alike = np.abs(turn) <= SAME_PAPER
            slopes, shifts = slopes[alike], shifts[alike]
    return out


def _paper(gray, least):
    """(paper, clear, dark): the paper's level around each pixel, where
    the paper shows above and below it, and where it is
    at least so many levels darker."""
    k = RULE_THICK
    paper = cv2.dilate(gray, np.ones((2 * k + 1, 15), np.uint8))
    paper = paper.astype(np.int16)
    light = paper - PAPER_NEAR
    clear = (_shifted(gray, k) >= light) & (_shifted(gray, -k) >= light)
    return paper, clear, gray < paper - least


def drift(gray):
    """How far the page's clearest printed line drops below its own left
    end at each column, in whole pixels, or None without one. A page
    turned or bowed in the photo is levelled by moving each column up by
    it. A row of letters' feet can answer for the rule on a page that has
    none: whoever levels the page looks for its rules again."""
    if cv2 is None or min(gray.shape[:2]) < 40:
        return None
    _level, clear, dark = _paper(gray, RULE_DARK[0])
    lines = _lines((dark & clear).astype(np.uint8), 1)
    if not lines or lines[0][1].size == 0:
        return None
    cols = np.arange(gray.shape[1])
    drop = np.polyval(lines[0][0], cols)
    return np.rint(drop - drop[0]).astype(int)


def _seen(line, thin, clear, least):
    """(cols, curve, shown, there) for a line (_lines) that spans enough of
    the page and shows on `least` of the columns that could show it, or
    None: its columns and rows, which columns could show it, which do."""
    fit, on = line
    h, w = thin.shape
    if on.size == 0:
        return None
    cols = np.arange(on.min(), on.max() + 1)
    if cols.size < RULE_SPAN * w:
        return None
    curve = np.polyval(fit, cols)
    rows = [
        np.clip(np.rint(curve + d), 0, h - 1).astype(int) for d in (0, -1, 1)
    ]
    shown = clear[rows[0], cols]
    there = shown & np.any([thin[r, cols] for r in rows], axis=0)
    if shown.sum() < RULE_SPAN * cols.size or (
        there.sum() < least * shown.sum()
    ):
        return None
    return cols, curve, shown, there


def find(gray, levels=RULE_DARK):
    """The page's printed rules as a mask of the pixels to paint, or
    None. Faint rules are looked for only when no darker one is found:
    at that depth the paper's own grain breaks rules up."""
    if cv2 is None or min(gray.shape[:2]) < 40:
        return None
    for least in levels:
        mask = _once(gray, least)
        if mask is not None:
            return mask
    return None


def _once(gray, least):
    """_find, remembered for the last few pictures: the steps of a scan
    each ask about the same page. Kept by the picture's own bytes, so the
    answer is the one a new search gives. Only the mask is kept, in this
    thread's memory."""
    dots = np.ascontiguousarray(gray)
    key = (hashlib.sha256(dots).digest(), gray.shape, least)
    known = _LAST.__dict__.setdefault("masks", {})
    if key not in known:
        mask = _find(gray, least)
        if mask is not None:
            mask.setflags(write=False)
        while len(known) >= REMEMBERED:
            del known[next(iter(known))]
        known[key] = mask
    return known[key]


def _find(gray, least):
    """find, for rules at least so many grey levels darker than the
    paper."""
    k = RULE_THICK
    h = gray.shape[0]
    paper, clear, dark = _paper(gray, least)
    thin = dark & clear
    dots = thin.astype(np.uint8)
    solid = [_seen(l, thin, clear, RULE_COVER) for l in _lines(dots)]
    broken = [
        _seen(l, thin, clear, DASH_COVER)
        for l in _lines(dots, run=DASH_RUN, cover=DASH_COVER)
    ]
    rules = [r for r in solid if r] + _dashed([r for r in broken if r])
    mask = np.zeros(gray.shape[:2], bool)
    for cols, curve, _shown, there in rules:

        def at(offset, curve=curve):
            return np.clip(np.rint(curve + offset), 0, h - 1).astype(int)

        deep = np.sum([thin[at(d), cols] for d in range(-k, k + 1)], axis=0)
        half = float(np.median(deep[there])) / 2.0
        # The pen is darker than the print, so its ink is kept by colour,
        # along a letter's foot too. Pencil can be as pale as the rule:
        # where such a stroke comes in, the whole column is kept.
        level = float(np.median(gray[at(0), cols][there]))
        around = float(np.median(paper[at(0), cols][there]))
        pen = level - PEN_DARKER * (around - level)
        pencil = np.zeros(cols.size, bool)
        for d in (half + 2.0, half + 3.0):
            for rows in (at(-d), at(d)):
                pencil |= dark[rows, cols] & (gray[rows, cols] >= pen)
        for d in np.arange(-half - 1.0, half + 1.5, 0.5):
            paint = ~pencil & (gray[at(d), cols] >= pen)
            mask[at(d)[paint], cols[paint]] = True
    return mask if mask.any() else None


def without(arr, levels=RULE_DARK):
    """The page with its printed rules painted over in the colour of the
    paper around them; the same array when it has none."""
    if cv2 is None:
        return arr
    mask = find(cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY), levels)
    if mask is None:
        return arr
    k = RULE_THICK
    paper = cv2.dilate(arr, np.ones((2 * k + 1, 15), np.uint8))
    out = arr.copy()
    out[mask] = paper[mask]
    return out

# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Word and letter geometry inside one handwriting line, from the ink.

The scorer measures size and baseline from whole line boxes, which cannot
see one oversized letter or one word that drops below the line, and which
count a sloping line as a taller one (docs/02-how-a-scan-works.md, sections 4
and 8). This measures inside the line instead:

1. Binarise the line (zone_analysis.binarise) and take its ink blobs,
   keeping those whose middle lies inside the line's box.
2. Merge blobs that overlap left to right (a dotted i, a crossed t) into
   spans: one per letter in print, one per word in joined writing.
3. Split the spans into words at the widest gaps, as many as the text
   has word breaks (the same rule as computer_vision.line_word_gaps).
4. The line's densest band of rows is its small-letter zone
   (zone_analysis.dense_band): its height is the line's x-height. Each
   word's x-height is the median height of its columns' ink above the
   baseline (see COL_LOW), which loops and stems cannot stretch.
5. A straight baseline through the words' baselines (Theil-Sen: the
   median of the slopes between every pair, so one sunken word cannot
   tilt it) gives the line's slope, and each word's distance from it.
6. When every letter of a word stands apart and the text is known, each
   small letter (a, c, e, m, n, o, r, s, u, v, w, x, z) is compared with
   the word's x-height: the one letter-level size measurement.

Everything is in processed-image pixels and deterministic.
"""

import math
import re

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None

import languages
from vision.geometry import clamp_box, line_band
from vision.zone_analysis import binarise, dense_band

# Letters that stay within the small-letter band (the language pack).
SMALL_LETTERS = languages.language().letter_set("body_only")
MIN_XHEIGHT_PX = 4


def _spans(comps):
    """Letters (in print) or words (joined writing) from ink blobs
    (x, y, w, h). Each blob is its own span, even when it leans over its
    neighbour; small pieces (the dot of an i, a stray mark) join the
    nearest span. Each span is [x0, y0, x1, y1, blobs], left to right."""
    if not comps:
        return []
    areas = [c[2] * c[3] for c in comps]
    small = 0.15 * float(np.median(areas))
    big = [c for c, a in zip(comps, areas) if a >= small] or list(comps)
    spans = [
        [c[0], c[1], c[0] + c[2], c[1] + c[3], [c]]
        for c in sorted(big, key=lambda c: (c[0], c[1]))
    ]
    for c in comps:
        if any(c is b for b in big):
            continue
        s = min(spans, key=lambda s, c=c: (_distance(s, c), s[0]))
        s[0] = min(s[0], c[0])
        s[1] = min(s[1], c[1])
        s[2] = max(s[2], c[0] + c[2])
        s[3] = max(s[3], c[1] + c[3])
        s[4].append(c)
    return spans


def _distance(span, comp):
    return abs((span[0] + span[2]) / 2.0 - (comp[0] + comp[2] / 2.0))


def _theil_sen(xs, ys):
    """Median pairwise slope and the matching intercept."""
    slopes = [
        (ys[j] - ys[i]) / (xs[j] - xs[i])
        for i in range(len(xs))
        for j in range(i + 1, len(xs))
        if xs[j] != xs[i]
    ]
    if not slopes:
        return 0.0, float(np.median(ys))
    slope = float(np.median(slopes))
    return slope, float(np.median([y - slope * x for x, y in zip(xs, ys)]))


def _baseline(spans):
    """(slope, intercept) of the straight line through the bottoms of
    every span."""
    # Most letters stand on it; tails (g, p, y) are a minority the median
    # pairwise slope ignores.
    xs = [(sp[0] + sp[2]) / 2.0 for sp in spans]
    return _theil_sen(xs, [float(sp[3]) for sp in spans])


def _xheight(mask, mx0, y0, slope, icpt):
    """Height of the small-letter zone of a mask (columns starting at page
    x mx0, rows at page y y0), after shifting each column so the fitted
    baseline is level. The row profile is smoothed over a few rows, as
    thin strokes make single rows spiky."""
    h, w = mask.shape
    if w == 0:
        return None
    level = _level(mask, mx0, y0, slope, icpt)
    profile = level.sum(axis=1).astype(np.float64)
    if profile.max() <= 0:
        return None
    k = max(3, int(round(h * 0.06)) | 1)
    profile = np.convolve(profile, np.ones(k) / k, mode="same")
    band = dense_band(profile)
    if band is None:
        return None
    xh = float(band[1] - band[0] + 1)
    return xh if xh >= MIN_XHEIGHT_PX else None


# A word's small-letter height is read column by column: the top of the
# ink in each column, measured up from the line's baseline. Columns
# through a loop or stem (b, d, h, k, l, t, the i dot) reach higher and
# tails (g, j, p, q, y) hang below, but in almost every word most columns
# hold a small letter's body or a join, so the median column is the
# body's height. The densest band of rows, which the line's x-height
# still uses, ran up into the loops on short words written with tall
# letters ("the", "dog" and "day" were marked as size changes on joined
# writing). Only columns whose top lies between COL_LOW and COL_HIGH line
# x-heights above the baseline count (higher is the line above), and a
# word needs MIN_COLUMNS of them.
COL_LOW = 0.5
COL_HIGH = 2.0
MIN_COLUMNS = 5
REST_REACH = 0.8
# A word resting this far off the line's fitted baseline has its height
# measured from where it rests.
SIZE_DROP = 0.35


def _level(mask, mx0, y0, slope, icpt):
    """The mask with each column shifted so the fitted baseline is row h
    (the mask's own height) of a 2h-row array. A column the shift moves
    wholly outside the array stays empty (#199: a steep fit across a wide
    word gave an empty or negative range and the two slices differed)."""
    h, w = mask.shape
    level = np.zeros((h * 2, w), bool)
    base = slope * (mx0 + np.arange(w)) + icpt - y0
    shift = np.round(h - base).astype(np.int64)
    ys, xs = np.nonzero(mask)
    rows = ys + shift[xs]
    inside = (rows >= 0) & (rows < 2 * h)
    level[rows[inside], xs[inside]] = True
    return level


def _column_rest(mask, mx0, y0, slope, icpt, line_xh):
    """How far below the line's baseline a word's columns rest, in
    pixels: the median, over its columns, of the lowest ink within
    REST_REACH small letters of the baseline (tails reach further)."""
    h, w = mask.shape
    if w == 0:
        return 0.0
    level = _level(mask, mx0, y0, slope, icpt)
    reach = REST_REACH * line_xh
    lows = []
    for c in range(w):
        rows = np.nonzero(level[:, c])[0]
        near = rows[np.abs(rows - h) <= reach]
        if near.size:
            lows.append(int(near[-1]) - h)
    return float(np.median(lows)) if lows else 0.0


def _column_xheight(mask, mx0, y0, slope, icpt, line_xh):
    """Median height of the ink's top above the line's baseline, over the
    columns of a word (see COL_LOW), or None."""
    h, w = mask.shape
    if w == 0:
        return None
    level = _level(mask, mx0, y0, slope, icpt)
    heights = []
    for c in range(w):
        rows = np.nonzero(level[:, c])[0]
        if rows.size == 0:
            continue
        height = h - int(rows[0])
        if COL_LOW * line_xh <= height <= COL_HIGH * line_xh:
            heights.append(height)
    if len(heights) < MIN_COLUMNS:
        return None
    xh = float(np.median(heights))
    return xh if xh >= MIN_XHEIGHT_PX else None


# Ink belongs to another line when it lies in that line's band and its
# distance to that band's middle is under NEARER times its distance to
# its own line's. A word sunk below its line (a planted mistake) can lie
# nearly as close to the line below and stays; the rows above and below
# a sloping line on the sample page lie at under a fifth of the distance.
NEARER = 0.5


def _elsewhere(line, others, x, y):
    """Whether ink at (x, y) is another line's (NEARER;
    geometry.line_band)."""
    top, bottom = line_band(line, x)
    own = abs(y - (top + bottom) / 2.0)
    for other in others:
        top, bottom = line_band(other, x)
        if top <= y <= bottom and abs(y - (top + bottom) / 2.0) < NEARER * own:
            return True
    return False


def _nearby(others, top, bottom):
    """The other lines whose box or outline comes between page rows top
    and bottom. Only these can own ink there, and asking every line on
    the page about every blob made a page's time grow with the square of
    its lines."""
    near = []
    for other in others:
        y, h = float(other["box"][1]), float(other["box"][3])
        rows = [y, y + h] + [float(p[1]) for p in other.get("poly") or []]
        if min(rows) <= bottom and max(rows) >= top:
            near.append(other)
    return near


def _line_ink(gray, line, others=()):
    """The line's ink: (x0, y0, mask, blobs) for the padded line box, with
    only the blobs whose middle lies inside the line's own box, or None.
    gray: full-page uint8 grayscale.

    others: the page's other lines; a blob that is plainly another
    line's ink (_elsewhere) is left out. The box of a line sloping by a
    few degrees takes in the rows above and below it: on the analyser's
    sample page those rows' letters were measured as words three small
    letters tall and words off the line, and Size Consistency scored 0.
    A blob in no other line's band, such as a long tail below the last
    line, stays with the box it is in."""
    x, y, w, h = [int(round(float(v))) for v in (line.get("box") or [])[:4]]
    if w < 6 or h < 12:
        return None
    pad = max(4, h // 2)
    bounds = clamp_box(
        x, y - pad, w, h + 2 * pad, gray.shape[1], gray.shape[0]
    )
    if bounds is None:
        return None
    x0, y0, x1, y1 = bounds
    others = _nearby(others, y0, y1)
    ink = binarise(gray[y0:y1, x0:x1]).astype(np.uint8)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    min_area = max(4.0, (0.06 * h) ** 2)
    comps, keep = [], []
    for i in range(1, n):
        cx, cy, cw, ch, area = (int(v) for v in stats[i])
        middle = y0 + cy + ch / 2.0
        if area < min_area or not y <= middle <= y + h:
            continue
        if _elsewhere(line, others, x0 + cx + cw / 2.0, middle):
            continue
        comps.append((x0 + cx, y0 + cy, cw, ch))
        keep.append(i)
    if not comps:
        return None
    return x0, y0, np.isin(labels, keep), comps


# A line's tilt for levelled_ink: searched to TILT_MAX degrees either way,
# in whole degrees first, then in TILT_FINE steps around the best.
TILT_MAX = 8
TILT_FINE = 0.25


def _line_tilt(mask):
    """The slope (rows per column) that makes the line's rows sharpest:
    with its columns shifted level, the ink piles into the fewest rows
    (the sum of squared row counts is largest). Unlike a fit through the
    letters' bottoms (_theil_sen), a tail cannot pull it, which matters
    in joined writing where a line is only a few pieces."""
    ys, xs = np.nonzero(mask)
    if xs.size == 0:
        return 0.0
    xs = xs - mask.shape[1] / 2.0

    def sharpness(deg):
        rows = np.round(ys - xs * math.tan(math.radians(deg))).astype(int)
        counts = np.bincount(rows - rows.min()).astype(np.float64)
        return float((counts**2).sum())

    # Ties go to the flatter angle.
    def best(degs):
        return max(degs, key=lambda d: (sharpness(d), -abs(d)))

    coarse = best(range(-TILT_MAX, TILT_MAX + 1))
    steps = int(round(1 / TILT_FINE))
    fine = best([coarse + k * TILT_FINE for k in range(-steps, steps + 1)])
    return math.tan(math.radians(fine))


# Blobs joined to another line are left out only while at least this share
# of the line's ink stays: in joined writing a blob is a whole word, and
# a line missing half its words no longer shows the writer's letters.
ALONE_MIN = 0.75


def _touches(line, others, x, top, bottom):
    """Whether ink from top to bottom at x runs through the middle of
    another row: a tail joined to a letter of the line below (or a stem
    to a tail from the line above) is one blob as tall as both. A row
    the reader returned twice, or in two pieces, is not another row."""
    own_top, own_bottom = line_band(line, x)
    for other in others:
        ox, _oy, ow, _oh = (float(v) for v in other["box"][:4])
        if not ox <= x <= ox + ow:
            continue
        middle = sum(line_band(other, x)) / 2.0
        if own_top <= middle <= own_bottom:
            continue
        if top <= middle <= bottom:
            return True
    return False


def levelled_ink(gray, line, others=()):
    """The line's own ink (_line_ink) turned level by its tilt
    (_line_tilt), for measures taken along rows, or None. Blobs joined
    to another line's writing (_touches) are left out, as their height
    is not this line's, while most of the ink stays (ALONE_MIN)."""
    ink = _line_ink(gray, line, others) if cv2 is not None else None
    if ink is None:
        return None
    x0, y0, mask, _comps = ink
    h, w = mask.shape
    others = _nearby(others, y0, y0 + h)
    slope = _line_tilt(mask)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(
        mask.astype(np.uint8), connectivity=8
    )
    alone = []
    for i in range(1, n):
        bx, by, bw, bh = (int(v) for v in stats[i][:4])
        middle = x0 + bx + bw / 2.0
        # Cut off by the crop: it runs on into another line.
        cut = by == 0 or by + bh == h
        if not cut and not _touches(
            line, others, middle, y0 + by, y0 + by + bh
        ):
            alone.append(i)
    kept = np.isin(labels, alone)
    if kept.sum() >= ALONE_MIN * mask.sum():
        mask = kept
    return _level(mask, 0, 0, slope, h / 2.0 - slope * w / 2.0)


# Slant: the shear, in SLANT_STEP steps up to SLANT_MAX degrees either
# way, that makes a word's strokes most upright (its ink then piles into
# the fewest columns: the sum of squared column counts is largest).
SLANT_MAX = 45
SLANT_STEP = 3
# A closed bowl (a, b, d, e, g, o, p, q) is a hole in the ink at least
# BOWL_MIN and at most BOWL_MAX small-letter heights across, reaching no
# lower than BOWL_LOW below the baseline and either no higher than
# BOWL_HIGH small letters above it, or, for a bowl written tall, starting
# within BOWL_SEAT of the baseline. The loops of tails (g, j, y) hang
# below the baseline, and the loops of tall letters (l, h, k, the top of
# a joined b or d) rise above BOWL_HIGH from half a small letter or more
# up their stem, so neither can count for a bowl that was left open.
BOWL_MIN = 0.15
BOWL_MAX = 1.6
BOWL_LOW = 0.3
BOWL_HIGH = 1.3
BOWL_SEAT = 0.3
WAVE_MIN = 6


def _slant(mask):
    """A word's lean in degrees (positive leans right), or None."""
    h, w = mask.shape
    ys, xs = np.nonzero(mask)
    if xs.size < 20 or w < 3:
        return None
    best_peak, best_deg = -1.0, 0
    for deg in range(-SLANT_MAX, SLANT_MAX + 1, SLANT_STEP):
        t = math.tan(math.radians(deg))
        # Straighten a lean of deg degrees: move each point left by its
        # height above the bottom times tan(deg).
        cols = np.round(xs - (h - ys) * t).astype(int)
        counts = np.bincount(cols - cols.min())
        peak = float((counts.astype(np.float64) ** 2).sum())
        if peak > best_peak:
            best_peak, best_deg = peak, deg
    return float(best_deg)


def _wave(spans, slope, icpt, xh):
    """How far the letters' bottoms wander from the line's fitted
    baseline, in small-letter heights: the median distance, leaving out
    the bottoms more than half a small letter below it (tails of g, j,
    p, q, y). None with fewer than WAVE_MIN letters."""
    return wander(
        [(sp[3] - (slope * (sp[0] + sp[2]) / 2.0 + icpt)) / xh for sp in spans]
    )


def wander(offs):
    """_wave from the bottoms' distances below the fitted baseline, in
    letter heights; ink rows (ink_geometry.py) measure theirs the same
    way."""
    offs = [o for o in offs if o < 0.5]
    if len(offs) < WAVE_MIN:
        return None
    return float(np.median(np.abs(offs)))


# The band a word's crossings are counted in: from a little above its
# small letters' tops to a little below its baseline, in small-letter
# heights. Tails and stems, and the tails of the lines above and below
# that reach into the word (the f of a "fox" under an "each"), stay out;
# on the real benchmark pages they made the most "tangled" words. The
# outline's turning is followed over the whole word: cutting the ink at
# the band's edges would add corners no pen made.
BAND_UP = 1.2
BAND_DOWN = 0.2


def _small_band(word_mask, wd, y0, slope, icpt, xh):
    """The rows of a word's ink inside its small-letter band."""
    cx = wd["bbox"][0] + wd["bbox"][2] / 2.0
    base = slope * cx + icpt + wd["drop"] - y0
    top = max(0, int(round(base - BAND_UP * xh)))
    bottom = max(top, int(round(base + BAND_DOWN * xh)))
    return word_mask[top:bottom]


def _crossings(mask):
    """How many strokes a word's ink columns cross, on average: the
    number of separate runs of ink down each column that has any. An l
    is one, an e three; a scribbled word, its strokes looping over each
    other, more than the writer's other words. None for a blank word."""
    m = mask.astype(np.int8)
    starts = (np.diff(np.pad(m, ((1, 0), (0, 0))), axis=0) == 1).sum(0)
    inked = starts[starts > 0]
    return float(inked.mean()) if inked.size else None


# The outline is followed in steps of this share of the small-letter
# height, so the pixel stairs of the outline do not count as turns.
TURN_STEP = 1.0 / 8
TURN_MIN_POINTS = 12


def _turning(mask, xh):
    """How much a word's outline turns, in radians per small-letter height
    of outline: smooth letters turn at their curves, a scribble's outline
    turns all the time. None for a word too small to follow."""
    if cv2 is None:
        return None
    contours, _ = cv2.findContours(
        mask.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE
    )
    step = max(2, int(round(xh * TURN_STEP)))
    total, length = 0.0, 0.0
    for c in contours:
        if len(c) < TURN_MIN_POINTS:
            continue
        pts = c[::step, 0, :].astype(np.float64)
        d = np.diff(np.vstack([pts, pts[:1]]), axis=0)
        ang = np.arctan2(d[:, 1], d[:, 0])
        turn = np.diff(np.concatenate([ang, ang[:1]]))
        turn = (turn + np.pi) % (2 * np.pi) - np.pi
        total += float(np.abs(turn).sum())
        length += float(np.hypot(d[:, 0], d[:, 1]).sum())
    if length <= 0:
        return None
    return total / length * xh


def _bowl_holes(mask, x0, y0, slope, icpt, xh):
    """The middles (x, page pixels) of the closed bowls in a line's ink:
    holes of letter-bowl size in the small-letter band."""
    contours, hierarchy = cv2.findContours(
        mask.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    if hierarchy is None:
        return []
    out = []
    for c, hrow in zip(contours, hierarchy[0]):
        if hrow[3] < 0:  # an outer edge, not a hole
            continue
        x, y, w, h = cv2.boundingRect(c)
        if not BOWL_MIN * xh <= max(w, h) <= BOWL_MAX * xh:
            continue
        cx = x0 + x + w / 2.0
        base = slope * cx + icpt
        top, bottom = (base - y0 - y) / xh, (base - y0 - y - h) / xh
        if bottom >= -BOWL_LOW and (top <= BOWL_HIGH or bottom <= BOWL_SEAT):
            out.append(cx)
    return out


def count_loops(line_geo, text, letters):
    """Letters with a bowl in the line's text (letters: the set of them),
    and how many of them have a closed bowl in the ink (measure_line's
    bowl_holes). When the words found in the ink match the words read,
    each word is counted on its own, so a word with more holes than
    bowl letters (a joined r, a loop where two letters touch) cannot
    make up for an open bowl in another word; otherwise the line is one
    word. A word's closed bowls are its holes, at most its bowl
    letters. Letters are matched as written: a capital A, D, O, P or Q
    is not a small letter's bowl (its hole is outside BOWL_MIN to
    BOWL_MAX and the height limits), and E and G have no hole, so a
    capital is never expected to close."""
    words = line_geo["words"]
    text_words = [t for t in re.split(r"\s+", str(text).strip()) if t]
    if words and len(text_words) == len(words):
        units = [
            (
                wd["bbox"][0],
                wd["bbox"][0] + wd["bbox"][2],
                sum(1 for ch in word if ch in letters),
            )
            for wd, word in zip(words, text_words)
        ]
    else:
        units = [
            (
                float("-inf"),
                float("inf"),
                sum(1 for ch in str(text) if ch in letters),
            )
        ]
    expected = closed = 0
    for left, right, n in units:
        expected += n
        closed += min(
            n, sum(1 for cx in line_geo["bowl_holes"] if left <= cx <= right)
        )
    return expected, closed


def _drop_from_the_line(words):
    """Each word's "drop" measured from where its line's words usually
    rest. The columns under an arch rest high in every word, and one
    long tail can tilt the fitted baseline; both move all of a line's
    words alike, so neither says a word is off its line."""
    usual = float(np.median([wd["drop"] for wd in words])) if words else 0.0
    for wd in words:
        wd["drop"] -= usual


def split_words(text):
    """The words of a line's text, as the reader spaced them."""
    return [t for t in re.split(r"\s+", str(text or "").strip()) if t]


def word_groups(spans, text_words):
    """The line's spans (_spans) split into words: (groups, counted).

    The widest gaps are the word gaps, as many as the text has breaks.
    When every letter stands apart (one span per letter), the text says
    exactly where each word ends, so a word gap narrower than the gaps
    between letters is still found; counted says that happened. Text
    with more words than the ink has pieces splits nothing."""
    gaps = sorted(
        range(len(spans) - 1),
        key=lambda i: (-(spans[i + 1][0] - spans[i][2]), i),
    )
    n_breaks = max(0, len(text_words) - 1) if text_words else 0
    if n_breaks > len(gaps):
        n_breaks = 0
    breaks = sorted(gaps[:n_breaks])
    counts = [len([c for c in t if c.isalnum()]) for t in text_words]
    counted = len(text_words) >= 2 and sum(counts) == len(spans)
    if counted:
        breaks = list(np.cumsum(counts)[:-1] - 1)
    groups, start = [], 0
    for b in breaks + [len(spans) - 1]:
        groups.append(spans[start : b + 1])
        start = b + 1
    return groups, counted


def line_pieces(gray, line, others=()):
    """How a line's own ink (_line_ink) comes in pieces, for the style
    check. "words": a (word, pieces) pair for each word of the text, or
    [] when the ink cannot be split into them. "widths": each piece's
    width in x-heights, or [] when the x-height cannot be measured. Dots
    and crossed bars belong to the piece they sit over (_spans)."""
    out = {"words": [], "widths": []}
    ink = _line_ink(gray, line, others) if cv2 is not None else None
    if ink is None:
        return out
    x0, y0, mask, comps = ink
    spans = _spans(comps)
    words = split_words(line.get("text"))
    groups, _counted = word_groups(spans, words)
    if words and len(groups) == len(words):
        out["words"] = [(w, len(g)) for w, g in zip(words, groups)]
    slope, icpt = _baseline(spans)
    xh = _xheight(mask, x0, y0, slope, icpt)
    if xh is not None:
        out["widths"] = [(sp[2] - sp[0]) / xh for sp in spans]
    return out


def measure_line(gray, line, others=()):  # pylint: disable=too-many-locals
    """Word and letter geometry for one line, or None when the line is too
    small or has no usable ink. gray: full-page uint8 grayscale; others:
    the page's other lines, whose ink is left out (_line_ink)."""
    if cv2 is None:
        return None
    ink = _line_ink(gray, line, others)
    if ink is None:
        return None
    x0, y0, mask, comps = ink
    spans = _spans(comps)

    text_words = split_words(line.get("text"))
    groups, counted = word_groups(spans, text_words)

    slope, icpt = _baseline(spans)
    line_xh = _xheight(mask, x0, y0, slope, icpt)
    if line_xh is None:
        return None

    words = []
    for group in groups:
        if not group:
            continue
        wx0 = min(sp[0] for sp in group)
        wx1 = max(sp[2] for sp in group)
        top = min(sp[1] for sp in group)
        bottom = max(sp[3] for sp in group)
        # A word sitting off the line (SIZE_DROP) is measured from
        # where it sits: from the line's baseline a sunken word looked
        # small, and Size marked what Baseline Alignment is about. Where
        # it sits is where most of its columns rest, not its lowest ink
        # (one joined word's lowest ink is its tails).
        rest = _column_rest(
            mask[:, wx0 - x0 : wx1 - x0], wx0, y0, slope, icpt, line_xh
        )
        own = rest if abs(rest) >= SIZE_DROP * line_xh else 0.0
        words.append(
            {
                "bbox": [wx0, top, wx1 - wx0, bottom - top],
                "drop": rest,
                "xheight": _column_xheight(
                    mask[:, wx0 - x0 : wx1 - x0],
                    wx0,
                    y0,
                    slope,
                    icpt + own,
                    line_xh,
                ),
                "spans": group,
            }
        )

    _drop_from_the_line(words)

    letters = []
    if len(text_words) == len(words):
        for wd, word in zip(words, text_words):
            chars = [c for c in word if c.isalnum()]
            if len(chars) != len(wd["spans"]):
                continue
            for c, s in zip(chars, wd["spans"]):
                if c not in SMALL_LETTERS:
                    continue
                letters.append(
                    {
                        "bbox": [s[0], s[1], s[2] - s[0], s[3] - s[1]],
                        "char": c,
                        "ratio": (s[3] - s[1]) / line_xh,
                    }
                )
    letter_gaps = []
    for wd in words:
        # Gaps between the letters (or joined pieces) inside the word,
        # kept per word too: Letter Spacing compares each gap with its
        # own word's.
        wd["letter_gaps"] = [
            max(0.0, float(b[0] - a[2])) / line_xh
            for a, b in zip(wd["spans"], wd["spans"][1:])
        ]
        letter_gaps.extend(wd["letter_gaps"])
        word_mask = mask[
            :, wd["bbox"][0] - x0 : wd["bbox"][0] + wd["bbox"][2] - x0
        ]
        wd["slant"] = _slant(word_mask)
        band = _small_band(word_mask, wd, y0, slope, icpt, line_xh)
        wd["crossings"] = _crossings(band)
        wd["turning"] = _turning(word_mask, line_xh)
        wd["off"] = wd["drop"] / line_xh
        del wd["spans"]
    # Every character of a number is full height, so a word with a digit
    # is not a small-letter size (size_words).
    aligned = len(text_words) == len(words)
    for i, wd in enumerate(words):
        wd["digits"] = aligned and any(ch.isdigit() for ch in text_words[i])
    gaps_out = []
    if counted:
        for left, right in zip(words, words[1:]):
            x_l = left["bbox"][0] + left["bbox"][2]
            x_r = right["bbox"][0]
            top = min(left["bbox"][1], right["bbox"][1])
            bot = max(
                left["bbox"][1] + left["bbox"][3],
                right["bbox"][1] + right["bbox"][3],
            )
            gaps_out.append(
                {
                    "bbox": [x_l, top, max(1, x_r - x_l), bot - top],
                    "gap": max(0.0, float(x_r - x_l)) / line_xh,
                }
            )
    left = float(min(sp[0] for sp in spans))
    right = float(max(sp[2] for sp in spans))
    base_l, base_r = slope * left + icpt, slope * right + icpt
    return {
        # The line's own ink (_line_ink), for a check that reads it again.
        "ink": ink,
        "gaps": gaps_out,
        # The fitted baseline and the small-letter line above it, as two
        # points each, for drawing the measurement on the page.
        "baseline": [[left, base_l], [right, base_r]],
        "midline": [[left, base_l - line_xh], [right, base_r - line_xh]],
        "angle": (
            abs(math.degrees(math.atan(slope))) if len(spans) >= 3 else None
        ),
        "xheight": line_xh,
        "words": words,
        "letters": letters,
        "letter_gaps": letter_gaps,
        "wave": _wave(spans, slope, icpt, line_xh),
        "bowl_holes": _bowl_holes(mask, x0, y0, slope, icpt, line_xh),
    }


# The middle of a placed letter's slot: its edges are half-way points
# to the neighbours, so their outer fifths can hold a neighbour's stroke.
SLOT_CORE = 0.6
# Inside the slot, ink pieces narrower than this share of it are a
# neighbour's stroke leaning in (the stem of an l or a t), not the letter.
SLOT_PIECE = 0.4
# A line needs this many measured small letters for a typical height.
MIN_PEERS = 4
# A letter is compared with its own kind when the page has this many of
# it: writers make some letters bigger by habit (an a half as tall again
# as their n), and that is their style, not a size change.
MIN_SAME = 3


def _slot_height(mask, c0, c1):
    """Top and bottom row of the letter's ink between columns c0 and c1:
    the pieces of ink that reach across most of the slot."""
    sub = mask[:, c0:c1].astype(np.uint8)
    n, _labels, stats, _ = cv2.connectedComponentsWithStats(sub, 8)
    if n <= 1:
        return None
    width = c1 - c0
    pieces = [stats[i] for i in range(1, n)]
    keep = [st for st in pieces if st[2] >= SLOT_PIECE * width]
    if not keep:
        keep = [max(pieces, key=lambda st: st[4])]
    top = min(int(st[1]) for st in keep)
    bottom = max(int(st[1] + st[3]) for st in keep)
    return top, bottom


def placed_letter_heights(gray, line, placed):
    """Small letters the reader placed on one line (letter_boxes.py),
    each with the height of its ink and that height over the line's
    typical small letter (the median of the line's measured small
    letters). Joined writing included: the slot comes from the reader,
    not from gaps in the ink. Empty when the line has fewer than
    MIN_PEERS measured small letters."""
    if cv2 is None or not placed:
        return []
    ink = _line_ink(gray, line)
    if ink is None:
        return []
    x0, y0, mask, _comps = ink
    found = []
    for p in placed:
        if p["char"] not in SMALL_LETTERS:
            continue
        bx, _by, bw, _bh = p["bbox"]
        trim = bw * (1.0 - SLOT_CORE) / 2.0
        c0 = max(0, int(round(bx + trim)) - x0)
        c1 = min(mask.shape[1], int(round(bx + bw - trim)) - x0)
        if c1 - c0 < 2:
            continue
        rows = _slot_height(mask, c0, c1)
        if rows is None:
            continue
        top, bottom = y0 + rows[0], y0 + rows[1]
        found.append((p["char"], [bx, top, bw, bottom - top]))
    if len(found) < MIN_PEERS:
        return []
    typical = float(np.median([b[3] for _c, b in found]))
    return [
        {
            "char": c,
            "bbox": b,
            "height": b[3],
            "typical": typical,
            "ratio": b[3] / typical,
        }
        for c, b in found
    ]


def same_letter_ratios(letters):
    """Re-measure each letter of a page (placed_letter_heights, all
    lines) against the other copies of the same letter, in place, when
    the page has MIN_SAME of it; otherwise it keeps its line's ratio.
    Sets "reference" to "same letter" or "line"."""
    heights = {}
    for let in letters:
        heights.setdefault(let["char"], []).append(let["height"])
    for let in letters:
        same = heights[let["char"]]
        if len(same) >= MIN_SAME:
            rest = list(same)
            rest.remove(let["height"])
            let["ratio"] = let["height"] / float(np.median(rest))
            let["reference"] = "same letter"
        else:
            let["reference"] = "line"
    return letters


def measure_page(arr, lines):
    """measure_line for every line, in the order given (None kept)."""
    if cv2 is None:
        return [None] * len(lines)
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    return [
        measure_line(gray, l, [o for o in lines if o is not l]) for l in lines
    ]


# A line's lean is the middle one of its words'; from one word it is that
# word's own shape.
LEAN_WORDS = 2


def line_leans(geo):
    """How far each line's upright strokes lean, in degrees: the median of
    its words' (_slant). None for a line not measured or with fewer than
    LEAN_WORDS words to go by. geo: measure_page's."""
    out = []
    for g in geo:
        leans = [
            wd["slant"]
            for wd in (g or {}).get("words", ())
            if wd.get("slant") is not None
        ]
        out.append(
            float(np.median(leans)) if len(leans) >= LEAN_WORDS else None
        )
    return out


# Size Consistency (factor 5) and its marks compare each word's small
# letters with the size expected where the word sits (#304), from the
# words of lines that measured sensibly:
# - a line under SIZE_LINE_MIN of the page's usual line height is a
#   scrap the reader found (a mark, a stray letter), not a line;
# - a line whose small-letter band is outside SIZE_BAND as a share of its
#   own box measured something else: real writing gave 0.19 to 0.63 on
#   the benchmark pages, and a band taller than its box was the ink of
#   the lines around it;
# - a word with a digit is left out, as every character of a number is
#   full height;
# - the expected size follows the page from top to bottom (Theil-Sen of
#   the words' heights against where their line sits): a phone held at
#   an angle to the page makes far lines smaller in pixels than near
#   ones. One word, or one line, written larger still stands out from
#   it. The trend is fitted only from SIZE_TREND_LINES lines or more,
#   and from each line's place, not each word's: words on one line sit
#   a few pixels apart, so their pairs gave any slope at all and the
#   fit followed the words' own sizes (one line of uneven words read
#   even), and on two lines the trend was the gap between them (a
#   second line written half as large again read even).
SIZE_LINE_MIN = 0.5
SIZE_BAND = (0.15, 0.8)
SIZE_MIN_WORDS = 3
SIZE_TREND_LINES = 4
# A "word" this many times the page's median size, or as many times
# smaller, was not measured right: two rows read as one, a printed heading,
# a page edge. Real writing does not reach it (a planted oversized letter
# is 1.7 times as tall). One such word of 224 pixels among 21-pixel words
# took Letter Size from 6.7 to 0 on a photo tilted 3 degrees (#459).
SIZE_WILD = 3.0
# The same for a gap between two words: this many times the page's median
# gap means the reader missed the words in between, so it says nothing
# about spacing. A planted wide gap is 3 times as wide.
GAP_WILD = 6.0


def gap_units(lines, geo):
    """The height each line's word gaps are counted in, one per line: its
    small letters' height. The outline's height is not a ruler for gaps:
    a line with no tall letter or tail has a short outline, so the same
    gap looked up to twice as wide there, and a sloping line has a tall
    one (vahini-web#486). A line whose small letters did not measure
    sensibly (SIZE_BAND) takes the page's median; a page with none keeps
    its outlines' heights."""
    found = []
    for line, g in zip(lines, geo):
        box_h = max(1.0, float((line.get("box") or [0, 0, 0, 1])[3]))
        share = g["xheight"] / box_h if g else 0.0
        sensible = SIZE_BAND[0] <= share <= SIZE_BAND[1]
        found.append((g["xheight"] if sensible else None, box_h))
    known = [xh for xh, _ in found if xh]
    if not known:
        return [box_h for _, box_h in found]
    usual = float(np.median(known))
    return [
        float(
            xh
            if xh and usual / SIZE_WILD <= xh <= usual * SIZE_WILD
            else usual
        )
        for xh, _ in found
    ]


def gap_limit(gaps):
    """The widest word gap that can be one: GAP_WILD times the median."""
    return GAP_WILD * float(np.median(gaps)) if gaps else 0.0


def size_words(lines, geo, page_h):
    """(line, word, expected small-letter height) for every word Size
    measures, in line order; [] when fewer than SIZE_MIN_WORDS."""
    heights = [float((l.get("box") or [0, 0, 0, 0])[3]) for l in lines]
    usual = float(np.median(heights)) if heights else 0.0
    words, ys = [], []
    for line, g, box_h in zip(lines, geo, heights):
        if not g or box_h < SIZE_LINE_MIN * usual or box_h <= 0:
            continue
        if not SIZE_BAND[0] <= g["xheight"] / box_h <= SIZE_BAND[1]:
            continue
        box = line.get("box") or [0, 0, 0, 0]
        y = (float(box[1]) + box_h / 2.0) / max(1.0, float(page_h))
        for wd in g["words"]:
            if wd["xheight"] and not wd.get("digits"):
                words.append((line, wd))
                ys.append(y)
    if len(words) < SIZE_MIN_WORDS:
        return []
    median = float(np.median([wd["xheight"] for _, wd in words]))
    kept = [
        i
        for i, (_, wd) in enumerate(words)
        if median / SIZE_WILD <= wd["xheight"] <= median * SIZE_WILD
    ]
    if len(kept) < SIZE_MIN_WORDS:
        return []
    words, ys = [words[i] for i in kept], [ys[i] for i in kept]
    sizes = [wd["xheight"] for _, wd in words]
    median = float(np.median(sizes))
    if len({id(line) for line, _ in words}) >= SIZE_TREND_LINES:
        slope, icpt = _theil_sen(ys, sizes)
    else:
        slope, icpt = 0.0, median
    out = []
    for (line, wd), y in zip(words, ys):
        expected = slope * y + icpt
        # A fit pulled below a sensible size by a few words is not used.
        if expected < 0.5 * median:
            expected = median
        out.append((line, wd, expected))
    return out


# Marks. A small letter this far from the line's x-height, a word whose
# baseline sits this far off the line (both in x-heights), a line this
# steep. Set on planted pages with seed 1; reported on seed 0.
LETTER_LOOK = 0.55
# On the planted pages (seeds 0 and 1) a word sunk 0.6 of a small letter
# measures 0.30 to 0.53 off its line (_drop_from_the_line) for 19 of the
# 20 writers, and every other word at most 0.17. The twentieth writer's
# (UPV_W27) is not found.
WORD_DROP_LOOK = 0.28
ANGLE_LOOK_DEG = 2.0
ANGLE_FULL_SCALE_DEG = 8.0
MAX_LOOK = 3


def _mark(item, bbox, kind, measure, value, reference, deviation, direction):
    return {
        "bbox": [int(round(v)) for v in bbox],
        "kind": kind,
        "role": "look",
        "region_id": item.get("evidence_id", ""),
        "measure": measure,
        "value": round(float(value), 3),
        "reference": round(float(reference), 3),
        "deviation": round(float(deviation), 3),
        "direction": direction,
        "line_confidence": round(float(item.get("score", 0) or 0), 3),
    }


def _ranked(marks):
    return sorted(
        marks, key=lambda m: (-m["deviation"], m["bbox"][1], m["bbox"][0])
    )[:MAX_LOOK]


def size_marks(lines, geo):
    """Small letters whose height is far from their line's x-height."""
    out = []
    for item, g in zip(lines, geo):
        for let in (g or {}).get("letters", []):
            dev = abs(let["ratio"] - 1.0)
            if dev >= LETTER_LOOK:
                out.append(
                    _mark(
                        item,
                        let["bbox"],
                        "letter",
                        "letter_height",
                        let["ratio"],
                        1.0,
                        dev,
                        "taller" if let["ratio"] > 1 else "shorter",
                    )
                )
    return _ranked(out)


def baseline_marks(lines, geo):
    """Words off their line's baseline, and lines whose baseline slopes."""
    out = []
    for item, g in zip(lines, geo):
        if not g:
            continue
        if g["angle"] is not None and g["angle"] >= ANGLE_LOOK_DEG:
            out.append(
                _mark(
                    item,
                    item["box"],
                    "line",
                    "baseline_angle",
                    g["angle"],
                    0.0,
                    g["angle"] / ANGLE_FULL_SCALE_DEG,
                    "tilted",
                )
            )
        for wd in g["words"]:
            off = wd["drop"] / g["xheight"]
            if abs(off) >= WORD_DROP_LOOK:
                out.append(
                    _mark(
                        item,
                        wd["bbox"],
                        "word",
                        "word_baseline",
                        off,
                        0.0,
                        abs(off),
                        "below" if off > 0 else "above",
                    )
                )
    return _ranked(out)


GAP_LOOK = 0.50


def spacing_marks(lines, geo):
    """Word gaps, where the text placed them, far from the page's median
    gap (as a share of it)."""
    gaps = [(item, gp) for item, g in zip(lines, geo) if g for gp in g["gaps"]]
    if len(gaps) < 3:
        return []
    median = float(np.median([gp["gap"] for _, gp in gaps]))
    if median <= 0:
        return []
    out = []
    for item, gp in gaps:
        dev = abs(gp["gap"] - median) / median
        if dev >= GAP_LOOK:
            out.append(
                _mark(
                    item,
                    gp["bbox"],
                    "gap",
                    "word_gap",
                    gp["gap"],
                    median,
                    dev,
                    "wider" if gp["gap"] > median else "narrower",
                )
            )
    return _ranked(out)


def page_features(geo):
    """Candidate inputs for Size Consistency and Baseline Alignment."""
    words = [wd for g in geo if g for wd in g["words"]]
    xh = [wd["xheight"] for wd in words if wd["xheight"]]
    letters = [let["ratio"] for g in geo if g for let in g["letters"]]
    angles = [g["angle"] for g in geo if g and g["angle"] is not None]
    offs = [
        abs(wd["drop"]) / g["xheight"] for g in geo if g for wd in g["words"]
    ]

    def cv(v):
        return float(np.std(v, ddof=1) / np.mean(v)) if len(v) >= 2 else None

    xh_cv = cv(xh)
    angle = float(np.mean(angles)) if angles else None
    off_share = sum(1 for o in offs if o >= WORD_DROP_LOOK) / max(1, len(offs))
    return {
        # Candidate scores, shown beside today's; not used by the report.
        # Size: today's formula on word x-heights instead of line boxes,
        # with a 0.40 full scale (word x-heights vary less than lines).
        "size_score": (
            None
            if xh_cv is None
            else round(max(0.0, (1 - min(1.0, xh_cv / 0.40)) * 10), 1)
        ),
        # Baseline: today's formula on the fitted baseline's angle, less up
        # to 5 points as the share of words off the line reaches 25%.
        "baseline_score": (
            None
            if angle is None
            else round(
                max(
                    0.0,
                    (1 - min(1.0, angle / 8.0)) * 10
                    - 5 * min(1.0, off_share / 0.25),
                ),
                1,
            )
        ),
        "word_xheight_cv": xh_cv,
        "letter_height_cv": cv(letters) if len(letters) >= 8 else None,
        "baseline_angle": angle,
        "words_off_line": sum(1 for o in offs if o >= WORD_DROP_LOOK),
        "words": len(offs),
    }

# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Cross-bar (t-bar) craft check, from a handwriting coach's lesson.

The rule being measured (coach transcript, Jul 2026), for the two
patterns this module actually gates on and classifies - a side-by-side
pair of tall stems close enough (within PAIR_GAP_XH) to plausibly
share a bar:

* Two t's side by side (bottle, little, butter): ONE extended cross
  bar across both stems is the craft - two separate bars means an
  unnecessary extra pen lift.
* A t beside another tall letter (at least -> "tl", or "th"/"tk"/"tb"
  and their mirror): the bar must stay on the t stem and not ride over
  the neighbouring ascender.

This does not attempt to verify t's that sit apart in a word (with no
adjacent tall-stem pair to examine, e.g. two t's separated by short
letters) - those are simply out of scope, not asserted as "crossed on
its own".

Each pair in the text is looked up in the ink: a word's stems, left to
right, are its tall letters, left to right, and only the two stems of
the pair are judged. A word whose stems and tall letters differ in
number is left out, and a capital is never one of a pair: the top of a T
is meant to be long. Until vahini-web#491 the text only chose the lines,
and every two neighbouring stems on them were judged: "the" and "with"
are on nearly every line, so an l beside an l was reported as a t.

Same conventions as zone_analysis.py: honest availability
reporting, and advisory flags - the observations feed factor evidence
(pen lifts, letter formation) rather than silently changing scores.
"""

import math

import numpy as np

import languages
from vision import letter_geometry

# Letter pairs where the rule applies (the language pack): a double t,
# or a t beside a tall stem. The letter of the double pair is the one
# that carries the bar.
_PACK = languages.language()
_DOUBLE = frozenset(_PACK.get("tbar_pairs.double"))
_BESIDE = frozenset(_PACK.get("tbar_pairs.beside_stem"))
_BARRED = frozenset(pair[0] for pair in _DOUBLE)
# Letters written with one tall stem.
_TALL = _PACK.letter_set("ascender")

# Stems and bars are looked for on the line's own ink, levelled and with
# the words' median slant taken out (_upright), in rows counted in
# x-heights above the midline. A stem fills STEM_FILL of the rows from
# the midline up to STEM_RISE: a t is the shortest tall letter, and a
# taller band would miss it beside an l.
STEM_RISE = 0.35
STEM_FILL = 0.7
# Maximum stem thickness relative to x-height (thicker = a blob).
STEM_MAX_W_FRAC = 0.6
# The two sides of a loop (l, h, b) are this close together, in x-heights:
# one stem. The t's of a double t stand about one x-height apart.
LOOP_GAP_XH = 0.45
# A t's bar crosses its stem from this far above the midline down to
# this far below it: many writers cross a t level with the small letters.
BAR_RISE = 0.9
BAR_DROP = 0.35
# Two tall stems this close (centre distance in x-heights) are treated
# as a side-by-side pair (tt, tl); farther apart is separate letters.
PAIR_GAP_XH = 3.0
# A bar run must be at least this fraction of the x-height wide.
BAR_MIN_W_FRAC = 0.5
# A cross-bar sticks out past its stem on both sides by at least this
# share of the x-height; the top of a loop (l, h, k, b) leaves one side.
BAR_PAST_FRAC = 0.12


def _runs(on):
    """(first, last) of every run of True."""
    out, start = [], None
    for c, v in enumerate(np.append(on, False)):
        if v and start is None:
            start = c
        elif not v and start is not None:
            out.append((start, c - 1))
            start = None
    return out


def _upright(ink, measured):
    """The line's ink with its baseline level and its slant taken out:
    (mask, x of its first column, baseline row). ink: _line_ink's result;
    measured: measure_line's. A point on the baseline keeps its x."""
    x0, y0, mask, _comps = ink
    (ax, ay), (bx, by) = measured["baseline"]
    slope = (by - ay) / max(1.0, bx - ax)
    slants = [w["slant"] for w in measured["words"] if w["slant"] is not None]
    lean = math.tan(math.radians(float(np.median(slants)))) if slants else 0.0
    ys, xs = np.nonzero(mask)
    up = ay + slope * (xs + x0 - ax) - (ys + y0)  # rows above the baseline
    cols = np.round(xs - up * lean).astype(int)
    rows = np.round(up.max() - up).astype(int)
    out = np.zeros((int(rows.max()) + 1, int(np.ptp(cols)) + 1), dtype=bool)
    out[rows, cols - cols.min()] = True
    return out, x0 + int(cols.min()), int(round(float(up.max())))


def _stems(mask, midline, xh):
    """Tall strokes just above the midline: (centre, left, right) for
    each run of columns filled by STEM_FILL of the band's rows."""
    band = mask[max(0, int(round(midline - STEM_RISE * xh))) : midline]
    if band.shape[0] < 2:
        return []
    stems = []
    for a, b in _runs(band.sum(axis=0) >= STEM_FILL * band.shape[0]):
        if b - a + 1 > max(2, STEM_MAX_W_FRAC * xh):
            continue
        if stems and a - stems[-1][1] <= LOOP_GAP_XH * xh:
            stems[-1][1] = b
        else:
            stems.append([a, b])
    return [((a + b) / 2.0, a, b) for a, b in stems]


def _bar_runs(mask, midline, xh):
    """Runs of ink along single rows, at least BAR_MIN_W_FRAC x-heights
    wide, in the rows a t is crossed in: (left, right) spans. Row by row,
    so two loops leaning over each other are not one bar."""
    runs = set()
    top = max(0, int(round(midline - BAR_RISE * xh)))
    for y in range(top, int(round(midline + BAR_DROP * xh))):
        for a, b in _runs(mask[y]):
            if b - a + 1 >= max(3, BAR_MIN_W_FRAC * xh):
                runs.add((a, b))
    return sorted(runs, key=lambda r: (r[0] - r[1], r[0]))


def _crosses(run, stem, past):
    """Whether a bar run crosses the stem: it reaches past both sides."""
    return run[0] <= stem[1] - past and run[1] >= stem[2] + past


def _is_tall(ch):
    """Whether a letter is written with a stem above the small letters."""
    return ch in _TALL or ch.isupper()


def _pairs(words):
    """The letter pairs to judge: (kind, first, second), each letter as
    (word index, which of the word's tall letters it is). A pair can sit
    across two words ("at least"). words: one line's, as read, capitals
    kept: they have a stem but are in no pair."""
    letters = []
    for w, word in enumerate(words):
        nth = 0
        for ch in word:
            if _is_tall(ch):
                letters.append((ch, (w, nth)))
                nth += 1
            else:
                letters.append((ch, None))
    out = []
    for (a, at_a), (b, at_b) in zip(letters, letters[1:]):
        if at_a is None or at_b is None:
            continue
        if a + b in _DOUBLE:
            out.append(("double", at_a, at_b))
        elif a + b in _BESIDE:
            kind = "first" if a in _BARRED else "second"
            out.append((kind, at_a, at_b))
    return out


def _judge(kind, s_a, s_b, bars, xh):
    """The event for one pair of stems, or None when no bar says
    anything. kind: "double" (two t's), or which stem is the t's."""
    past = BAR_PAST_FRAC * xh
    gap = s_b[0] - s_a[0]
    if gap > PAIR_GAP_XH * xh:
        return None
    on_a = [r for r in bars if _crosses(r, s_a, past)]
    on_b = [r for r in bars if _crosses(r, s_b, past)]
    if kind == "double":
        # One bar over both stems reaches past the outer side of each.
        if any(r[0] <= s_a[1] - past and r[1] >= s_b[2] + past for r in bars):
            return "shared"
        return "separate" if on_a and on_b else None
    run = (on_a if kind == "first" else on_b)[:1]
    if not run:
        return None
    # Riding over the letter beside it means reaching that letter's stem;
    # a long bar that stops short of it stays on its own.
    if kind == "first":
        over = run[0][1] >= s_b[1]
    else:
        over = run[0][0] <= s_a[2]
    return "overshoot" if over else "contained"


def line_tbar_events(gray, line, others=(), measured=None):
    """Cross-bar events for one detected line.

    gray: full-page uint8 grayscale. line: its dict, with "box" and
    "text"; others: the page's other lines; measured: measure_line's for
    this line when it is already known. Returns a list of event
    strings: "shared" (one bar across a double t), "separate" (its two
    t's crossed by two bars), "overshoot" (a t's bar riding over the tall
    letter beside it) and "contained" (a bar staying on its own stem
    there). Empty when no pair of the text can be found in the ink."""
    words = str(line.get("text") or "").split()
    pairs = _pairs(words)
    box = line.get("box")
    if not pairs or not box:
        return []
    if measured is None:
        measured = letter_geometry.measure_line(gray, line, others)
    if not measured or len(measured["words"]) != len(words):
        return []
    xh = measured["xheight"]
    mask, first_x, base = _upright(measured["ink"], measured)
    midline = int(round(base - xh))
    stems = _stems(mask, midline, xh)
    bars = _bar_runs(mask, midline, xh)
    if len(stems) < 2 or not bars:
        return []
    placed = []
    for word, wd in zip(words, measured["words"]):
        left = wd["bbox"][0] - first_x
        inside = [s for s in stems if left <= s[0] <= left + wd["bbox"][2]]
        tall = sum(1 for ch in word if _is_tall(ch))
        placed.append(inside if len(inside) == tall else None)
    events = []
    for kind, (w_a, n_a), (w_b, n_b) in pairs:
        if placed[w_a] is None or placed[w_b] is None:
            continue
        event = _judge(kind, placed[w_a][n_a], placed[w_b][n_b], bars, xh)
        if event:
            events.append(event)
    return events


def analyze_tbars(gray, lines, line_geo=None):
    """Aggregate the cross-bar craft rule over a page.

    gray: uint8 grayscale page. lines: OCR line dicts with 'box' and
    'text'. line_geo: letter_geometry.measure_page's for the same lines,
    so they are not measured twice. Returns availability honestly."""
    with_pairs = [
        (l, g)
        for l, g in zip(lines, line_geo or [None] * len(lines))
        if _pairs(str(l.get("text") or "").split())
    ]
    if not with_pairs:
        return {
            "available": False,
            "reason": "no double-t or t-beside-tall-letter words on page",
        }

    counts = {"shared": 0, "separate": 0, "overshoot": 0, "contained": 0}
    lines_used = 0
    for l, g in with_pairs:
        events = line_tbar_events(
            gray, l, [o for o in lines if o is not l and o.get("box")], g
        )
        lines_used += bool(events)
        for e in events:
            counts[e] += 1

    if sum(counts.values()) == 0:
        return {
            "available": False,
            "reason": "cross-bar geometry not measurable on this page",
        }

    flags = []
    if counts["shared"]:
        flags.append("double-t-single-bar")  # the craft, present
    if counts["separate"]:
        flags.append("double-t-extra-lifts")  # coach's efficiency tip
    if counts["overshoot"]:
        flags.append("t-bar-overshoot")  # bar riding over the next letter

    return {
        "available": True,
        "linesUsed": lines_used,
        "sharedBars": counts["shared"],
        "separateBars": counts["separate"],
        "overshoots": counts["overshoot"],
        "containedBars": counts["contained"],
        "flags": flags,
    }

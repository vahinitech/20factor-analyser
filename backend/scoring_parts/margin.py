# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
#
# margin.py - where the rows of a page begin, for Margin Discipline
# (factor 10) and for the marks the report draws beside it.

import bisect

import numpy as np

from reading import detector
from scoring_parts.page import _detilted_left_x, _page_tilt_degrees
from scoring_parts.stats import mean
from vision import computer_vision

# Distances here are shares of the writing's width: from the rows' median
# start to the right end of the longest row. Shares of the photo's width
# scored the same page 8 or 9 by how much desk the photo took in
# (vahini-web#485). Rows of a word or two say little about how wide the
# page is, so the width is taken as LEAST_WIDTH of the photo at least.
LEAST_WIDTH = 0.5
# A row that starts more than this right of the other rows' median start
# is a centred title, a date or a signature, not a line that missed the
# margin (#201).
MARGIN_OUTLIER = 0.18
# A paragraph's first line set in at least PARA_INDENT (and no further
# than MARGIN_OUTLIER) is an indent, not a missed margin: the first row,
# or a row after one that ends PARA_SHORT short of the longest row.
PARA_INDENT = 0.024
PARA_SHORT = 0.25
# Fewer counted rows than this and the margin is not measured: two
# starts always sit the same distance from their median.
MIN_MARGIN_ROWS = 3


def _counted(lefts, rights=None):
    """For each row's start, top to bottom, whether Margin Discipline
    counts it: not one far right of the median start (MARGIN_OUTLIER),
    and, when the rows' right ends are given, not a paragraph's indented
    first line (PARA_INDENT, PARA_SHORT)."""
    if not lefts:
        return []
    mid = float(np.median(lefts))
    near = [x - mid <= MARGIN_OUTLIER for x in lefts]
    if rights is None:
        return near
    end = max(r for r, n in zip(rights, near) if n)
    short = end - PARA_SHORT * max(1e-6, end - mid)
    out, before = [], None
    for x, right, counts in zip(lefts, rights, near):
        if counts:
            opens = before is None or before < short
            before = right
            counts = not (opens and x - mid >= PARA_INDENT)
        out.append(counts)
    return out


def margin_rows(lefts, rights=None):
    """The rows' starts Margin Discipline counts (_counted)."""
    return [x for x, c in zip(lefts, _counted(lefts, rights)) if c]


def margin_spread(lefts, rights=None):
    """How far the rows' starts stray from the margin: the mean distance
    from the median start over the rows margin_rows counts. None below
    MIN_MARGIN_ROWS counted rows.

    The coefficient of variation it replaces divides by the mean start,
    so the same spread scored worse the nearer the writing sat to the
    page's edge, and one date at the right took a page to 0 (#201). The
    median of the distances would ignore one indented line among four,
    so their mean is taken around the median instead."""
    kept = margin_rows(lefts, rights)
    if len(kept) < MIN_MARGIN_ROWS:
        return None
    mid = float(np.median(kept))
    return mean([abs(x - mid) for x in kept])


def _row_rights(starts, lines, tilt_deg, w, h):
    """The detilted right end of each start's row, in pixels. Only lines
    whose tops lie within a line's height of the start's can share its
    row (detector.on_same_row needs them to overlap), so each start looks
    at those alone."""
    ordered = sorted(lines, key=lambda l: float(l["box"][1]))
    tops = [float(l["box"][1]) for l in ordered]
    tallest = max((float(l["box"][3]) for l in lines), default=0.0)
    out = []
    for s in starts:
        y, bh = float(s["box"][1]), float(s["box"][3])
        near = ordered[
            bisect.bisect_left(tops, y - tallest) : bisect.bisect_right(
                tops, y + bh
            )
        ]
        right = max(
            float(l["box"][0]) + float(l["box"][2])
            for l in near + [s]
            if l is s or detector.on_same_row(s, l)
        )
        out.append(_detilted_left_x([right, y, 0, bh], tilt_deg, w, h))
    return out


def _read(starts, lines, tilt_deg, w, h):
    lefts = [_detilted_left_x(l["box"], tilt_deg, w, h) for l in starts]
    rights = _row_rights(starts, lines, tilt_deg, w, h)
    width = LEAST_WIDTH * w
    if lefts:
        width = max(width, max(rights) - float(np.median(lefts)))
    width = max(1.0, width)
    lefts = [x / width for x in lefts]
    rights = [x / width for x in rights]
    return {
        "starts": starts,
        "lefts": lefts,
        "counted": _counted(lefts, rights),
        "spread": margin_spread(lefts, rights),
        "width": width,
    }


def measure(arr, lines):
    """Where the page's rows begin: "starts", the lines that start a row,
    top to bottom; "lefts", their left ends as shares of the writing's
    width; "counted", whether Margin Discipline counts each;
    "spread" (margin_spread); and "width", that width in pixels.

    A turned photo leans the margin and the lines alike, so the starts
    are turned back by the lines' own angle. Lines that all climb on a
    level photo look the same from their angle alone, and turning those
    back leaned a straight margin over. Of the two, the reading that
    leaves the starts closer to one edge is kept."""
    h, w = arr.shape[:2]
    lines = [l for l in lines if l.get("box")]
    starts = sorted(
        computer_vision.line_starts(arr, lines),
        key=lambda l: float(l["box"][1]) + float(l["box"][3]) * 0.5,
    )
    turned = _read(starts, lines, _page_tilt_degrees(lines), w, h)
    level = _read(starts, lines, 0.0, w, h)
    if turned["spread"] is None or level["spread"] is None:
        return turned
    return level if level["spread"] < turned["spread"] else turned

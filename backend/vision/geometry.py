# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Tiny geometry helpers shared across the recognition server modules.

Extracted because the same float-box -> clamped-integer-bounds arithmetic
was duplicated verbatim in classify.py, ocr_backends.py and
server/app.py; keeping one copy means the three crop paths can't drift
out of sync.
"""

import math


def clamp_box(x, y, w, h, max_w, max_h):
    """Clamp a float (x, y, w, h) box to integer pixel bounds within an
    image of size max_w x max_h.

    Returns (x0, y0, x1, y1) or None if the box has zero-or-negative area
    after clamping (fully outside the image, or degenerate).
    """
    x0 = max(0, int(round(x)))
    y0 = max(0, int(round(y)))
    x1 = min(max_w, int(round(x + w)))
    y1 = min(max_h, int(round(y + h)))
    if x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1, y1


def resize(image, size, resample):
    """Resize a PIL image in two passes, the width first and then the
    height, whatever its shape.

    Pillow 13 (python-pillow/Pillow#9549) runs the vertical pass first
    when the height shrinks more than twice as much as the width. That
    rounds the pixels of a tall photo (a screenshot, a strip of writing)
    differently, and on the repository's pages made tall it moved
    scores by up to 5 points and an overall by 30. Two explicit passes
    give every Pillow version the pixels Pillow 12 gave (Pillow 12 went
    height-first only past 100 times taller than wide, no page of
    writing): same photo, same score.
    """
    width, height = size
    if image.width != width:
        image = image.resize((width, image.height), resample)
    if image.height != height:
        image = image.resize((width, height), resample)
    return image


# A reader line's outline gives its band only when it is shaped like a
# line: at least this many times as long as it is thick. The rotated
# rectangle around a short word or two letters ("ps") can lean by twenty
# degrees with the letters' shapes, which says nothing about the line.
LINE_SHAPE = 3.0


def _band_at(pts, x):
    xs = [p[0] for p in pts]
    x = min(max(float(x), min(xs)), max(xs))
    ys = []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        if min(x0, x1) <= x <= max(x0, x1):
            if x1 == x0:
                ys.extend((y0, y1))
            else:
                ys.append(y0 + (y1 - y0) * (x - x0) / (x1 - x0))
    return min(ys), max(ys)


def line_band(line, x):
    """(top, bottom) of a reader line at page column x: where the edges of
    its outline ("poly") cross that column, so the band follows a sloping
    line. A column past either end of the outline takes that end's band.
    A line whose outline is not line-shaped (LINE_SHAPE), or has under
    three points, is its box.

    The box of a line sloping by a few degrees is much taller than the
    line: on the analyser's own sample page a line at 4.5 degrees has a
    box 126 px tall around a line 75 px tall, with parts of the rows
    above and below it inside.
    """
    _bx, by, _bw, bh = [float(v) for v in line["box"][:4]]
    if not line_shaped(line):
        return by, by + bh
    pts = [(float(p[0]), float(p[1])) for p in line["poly"]]
    return _band_at(pts, x)


def line_shaped(line):
    """True when a reader line's outline is shaped like a line
    (LINE_SHAPE), so its edges say where the line runs. An outline of
    under three points has no thickness to judge by and is not."""
    pts = [(float(p[0]), float(p[1])) for p in line.get("poly") or []]
    if len(pts) < 3:
        return False
    xs = [p[0] for p in pts]
    top, bottom = _band_at(pts, (min(xs) + max(xs)) / 2.0)
    return max(xs) - min(xs) >= LINE_SHAPE * (bottom - top)


def _top_edge_angle(line):
    """The angle of an outline's top edge (its first two points) in
    degrees, positive sinking to the right; None with under two points."""
    poly = line.get("poly") or []
    if len(poly) < 2:
        return None
    dx = max(1e-6, float(poly[1][0]) - float(poly[0][0]))
    angle = math.degrees(math.atan2(float(poly[1][1]) - float(poly[0][1]), dx))
    return angle if math.isfinite(angle) else None


def line_angles(lines):
    """(line, signed angle in degrees) for each reader line whose outline
    says how the line runs. The line-angle scores, the page's tilt and
    the marks drawn for them all read this one list.

    A date, a heading or a short last line is left out: the outline of
    one or two words leans with its letters (the d of "day" at the top
    left, the tail of its y at the bottom right), not with the line. On
    the benchmark pages such outlines sat a median 2.2 degrees off their
    page's full lines and up to 38, against 0.25 for the full lines, and
    each was scored as a line sloping that much (vahini-web#479).

    A page with no line-shaped outline keeps every outline, as before:
    they are all the reader gave.
    """
    angled = [(l, a) for l in lines if (a := _top_edge_angle(l)) is not None]
    return [(l, a) for l, a in angled if line_shaped(l)] or angled

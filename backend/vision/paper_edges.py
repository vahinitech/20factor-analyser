# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
#
# paper_edges.py - how the sheet itself lies in the photo, from its top and
# bottom edges. Plain paper has no printed lines to measure writing against
# (page_rules.ruling), so lines that all sink look like a turned photo
# (web#478). Where the photo shows the sheet against a darker table, its
# edges tell the two apart.
#
# Checked on the GNHK phone photos (CC BY 4.0) against the printed lines of
# the ruled ones: on the seven that show both edges and pass these checks
# the edges are within 1.2 degrees of the lines. Most photos are framed
# inside the sheet and show no edge: there nothing changes.

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None

SIDE = 800  # pixels: the longer side of the picture the edges are read in
CLOSE = 15  # pixels: writing thinner than this is closed over
CONTRAST = 35  # grey levels between the sheet and what is around it
SHEET_SHARE = 0.25  # of the photo, that the sheet fills at least
AWAY = 3  # pixels from the photo's border: nearer is a sheet cut off
EDGE_SPAN = 0.5  # of the width, that an edge is seen along
EDGE_COLUMNS = 0.7  # of the sheet's columns, that show the edge
ON_EDGE = 2.0  # pixels from the straight line, still the edge
STRAIGHT = 0.75  # of the edge, on that line: a curled or torn one is not
SAME_SHEET = 3.0  # degrees between the two edges: more is a curled page
# How far the edges may be from the truth. Writing within this of the sheet
# is taken to lie as the sheet does.
FREE = 1.5


class PaperEdges:
    """The angle of a sheet between its top and bottom edges."""

    def __init__(self, top, bottom):
        self._top, self._bottom = top, bottom

    def beside(self, box):
        """The sheet's angle at a line's box (x, y, width, height), in
        degrees, positive sinking to the right."""
        (low, first), (high, last) = self._top, self._bottom
        middle = float(box[1]) + float(box[3]) / 2.0
        return float(np.interp(middle, [low, high], [first, last]))


def _sheet(gray):
    """The sheet as a mask, or None: the largest bright piece of the photo,
    clearly brighter than what is around it."""
    closed = cv2.morphologyEx(
        gray, cv2.MORPH_CLOSE, np.ones((CLOSE, CLOSE), np.uint8)
    )
    closed = cv2.GaussianBlur(closed, (5, 5), 0)
    _level, bright = cv2.threshold(
        closed, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
    )
    inside = bright > 0
    if inside.all() or not inside.any():
        return None
    if closed[inside].mean() - closed[~inside].mean() < CONTRAST:
        return None
    _n, labels, stats, _c = cv2.connectedComponentsWithStats(bright)
    sheet = labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    return sheet if sheet.mean() >= SHEET_SHARE else None


def _edge(sheet):
    """(height, angle) of the sheet's upper edge, or None when the photo
    cuts it off or it is not straight."""
    cols = np.flatnonzero(sheet.any(axis=0))
    rows = sheet.argmax(axis=0)[cols].astype(float)
    seen = rows > AWAY
    if seen.sum() < EDGE_SPAN * sheet.shape[1] or seen.mean() < EDGE_COLUMNS:
        return None
    cols, rows = cols[seen].astype(float), rows[seen]
    # The middle slope between far apart points: a finger or a pen lying
    # over a part of the edge does not turn it.
    part = np.linspace(0, cols.size - 1, 60).astype(int)
    x, y = cols[part], rows[part]
    one, two = np.triu_indices(part.size, 20)
    slope = float(np.median((y[two] - y[one]) / (x[two] - x[one])))
    start = float(np.median(rows - slope * cols))
    on = np.abs(rows - slope * cols - start) <= ON_EDGE
    if on.mean() < STRAIGHT:
        return None
    slope, _start = np.polyfit(cols[on], rows[on], 1)
    return float(np.mean(rows[on])), float(np.degrees(np.arctan(slope)))


def find(arr):
    """The sheet's edges as PaperEdges, or None when the photo does not
    show both its top and its bottom one."""
    if cv2 is None or min(arr.shape[:2]) < 40:
        return None
    scale = min(1.0, SIDE / max(arr.shape[:2]))
    size = [max(1, int(round(v * scale))) for v in arr.shape[1::-1]]
    small = cv2.resize(arr, size, interpolation=cv2.INTER_AREA)
    sheet = _sheet(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY))
    if sheet is None:
        return None
    top, bottom = _edge(sheet), _edge(sheet[::-1])
    if top is None or bottom is None:
        return None
    # The bottom edge was read upside down.
    low, high = top[0] / scale, (sheet.shape[0] - 1 - bottom[0]) / scale
    if high <= low or abs(top[1] + bottom[1]) > SAME_SHEET:
        return None
    return PaperEdges((low, top[1]), (high, -bottom[1]))

# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Pencil and faint pen made as dark as ordinary writing before a page is
read or measured (vahini-web#487).

Every step finds ink as what is darker than the paper around it by a fixed
number of grey levels. Writing paler than that breaks into bits: the page's
direction was misread, and letters came out as specks.

1. Ink depth is how many grey levels the writing is darker than its paper,
   averaged over the page's thin dark strokes. The real pages of the
   benchmark sets measured 82 or more. Only a page under FAINT is touched;
   any other comes back as it was, the same array.
2. The paper's grain is measured too. Dark specks no deeper than GRAIN times
   it are grain and not writing, so a blank grainy page is left alone.
3. The strokes are deepened to TARGET. The grain is held back first, or it
   would be deepened with them, and nothing gets darker by more than the
   strokes do (a table edge, a printed heading). Printed notebook lines are
   taken out (page_rules.py).
"""

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None

from vision import page_rules

FAINT = 15.0  # grey levels
TARGET = 60.0
GRAIN = 6.0
HELD_BACK = 2.0  # times the grain
WINDOW = 1 / 40.0  # of the page's shorter side: wider than any stroke
LETTER = 9  # pixels tall, at least, once smoothed
DARK = 40  # grey levels: no faint stroke, whatever its grain
STANDS = 7  # pixels tall, more than any printed line
ACROSS = 0.2  # of the page's columns
FLAT = 0.15  # a joined word is taller than this share of its width


def _soft(arr):
    return cv2.GaussianBlur(arr, (5, 5), 0)


def _window(page):
    return max(9, int(min(page.shape[:2]) * WINDOW)) | 1


def _strokes(gray):
    """How much darker each pixel is than the paper around it, and the
    level that splits strokes from paper."""
    k = _window(gray)
    dark = cv2.morphologyEx(
        _soft(gray), cv2.MORPH_BLACKHAT, np.ones((k, k), np.uint8)
    )
    split, _ = cv2.threshold(dark, 0, 255, cv2.THRESH_OTSU)
    return dark, split


def depth(gray):
    """(depth, grain) in grey levels: how much darker the page's thin dark
    strokes are than the paper, and how much the smoothed paper varies from
    pixel to pixel. None on a page with nothing dark on it."""
    k = _window(gray)
    dark, split = _strokes(gray)
    ink = dark > split
    if not ink.any():
        return None
    fine = _soft(gray.astype(np.float32))
    away = np.abs(fine - cv2.blur(fine, (k, k)))
    # The median distance of evenly spread grain is 0.67 of its deviation.
    return float(dark[ink].mean()), float(np.median(away)) / 0.67


def deepened(arr):
    """The RGB page with faint writing made as dark as ordinary writing;
    the same array when its writing is dark enough already."""
    if cv2 is None or min(arr.shape[:2]) < 40:
        return arr
    # Pencil on dark printed lines is still pencil: the lines are taken out,
    # or they would hide how faint it is and be deepened with it.
    if _plainly_dark(cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)):
        return arr
    plain = page_rules.without(arr)
    found = depth(cv2.cvtColor(plain, cv2.COLOR_RGB2GRAY))
    if found is None or not GRAIN * found[1] <= found[0] < FAINT:
        return arr
    level, grain = found
    k = _window(arr)
    soft = _soft(plain)
    # The middle grey around each pixel is the paper's: strokes are thin.
    paper = cv2.blur(cv2.medianBlur(soft, min(k * 2 + 1, 255)), (k, k))
    below = paper.astype(np.float32) - soft
    held = HELD_BACK * grain
    stroke = np.clip(below - held, 0, level)
    gain = (TARGET - level) / max(1.0, level - held)
    page = np.clip(np.rint(plain - gain * stroke), 0, 255).astype(np.uint8)
    # Printed lines too faint to find before are plain to see now.
    page = page_rules.without(page)
    return page if _written(page) else arr


def _plainly_dark(gray):
    """Whether dark strokes stand up across the page, which a printed line,
    a margin or the edge of the paper does not do. Most photos are told
    from faint ones by this alone, without looking for printed lines."""
    paper = cv2.dilate(gray, np.ones((9, 15), np.uint8))
    dark = (cv2.subtract(paper, gray) >= DARK).astype(np.uint8)
    tall = cv2.erode(dark, np.ones((STANDS, 1), np.uint8), borderValue=0)
    return bool(tall.any(axis=0).mean() >= ACROSS)


def _written(page):
    """Whether most of the page's ink stands up like letters. What is left
    of a printed line lies flat: an empty ruled page is not writing."""
    dark, _split = _strokes(cv2.cvtColor(page, cv2.COLOR_RGB2GRAY))
    ink = (dark > TARGET / 3.0).astype(np.uint8)
    _n, _l, stats, _c = cv2.connectedComponentsWithStats(ink, 8)
    stats = stats[1:]
    tall = stats[:, cv2.CC_STAT_HEIGHT]
    stands = (tall >= LETTER) & (tall >= FLAT * stats[:, cv2.CC_STAT_WIDTH])
    area = stats[:, cv2.CC_STAT_AREA]
    return bool(area[stands].sum() > 0.5 * area.sum())

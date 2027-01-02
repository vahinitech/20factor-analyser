# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""A photo taken a few degrees askew, turned level before it is read (#459).

The same page photographed straight and 3 degrees askew scored up to 10
points apart on a factor. The line finder joins two rows, or cuts one,
when the lines climb across its boxes, and everything measured from those
boxes follows. Measuring around the tilt cannot mend a wrong row, so the
photo itself is turned level first, as page_turn.py does for a page on
its side, and the reader, the factors and the report see one picture.

The angle is the one whose rows of ink are sharpest: the page's ink is
summed along slanted rows, and level writing gives dark rows with light
gaps between them. It stays within 0.1 degrees of the turn given to 14
of 15 test pages.

- LEFT degrees of the tilt stay in the photo. features.TILT_FREE takes a
  tilt that small as the writer's own, so a page whose lines all sink
  keeps the same score it had.
- A page within START degrees is left exactly as it was, pixel for pixel,
  and so is one whose rows are not clearly sharper when turned (GAIN):
  a drawing, a few words, lines that fan out. Test pages more than
  2 degrees askew measure 2.4 and over.

Deterministic for the same pixels, no model of its own.
"""

import io
import math

import numpy as np
from PIL import Image

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None

from vision import page_turn

LIMIT = 8.0
LEFT = 1.0
START = 1.5
GAIN = 2.0
COARSE, FINE = 0.5, 0.1


def _sharpness(xs, ys, h, angle):
    """How sharp the rows are along lines sinking `angle` degrees."""
    r = math.radians(angle)
    rows = (ys * math.cos(r) - xs * math.sin(r) + h).astype(int)
    ink = np.bincount(rows, minlength=3 * h).astype(float)
    ink = np.convolve(ink, np.ones(3) / 3.0, "same")
    return float(((ink[1:] - ink[:-1]) ** 2).sum())


def measure(rgb):
    """(degrees the lines sink to the right, how many times sharper the
    rows are along them than straight across the photo)."""
    ink = page_turn._ink(
        cv2.cvtColor(page_turn._small(rgb), cv2.COLOR_RGB2GRAY)
    )
    h, w = ink.shape
    ys, xs = np.nonzero(ink)
    if len(xs) < page_turn.MIN_INK:
        return 0.0, 1.0
    xs, ys = xs - w / 2.0, ys - h / 2.0
    # The bins must hold every row at the widest angle on a wide photo.
    half = int(math.ceil(math.hypot(h, w) / 2.0)) + 1

    def best(angles):
        found = [_sharpness(xs, ys, half, a) for a in angles]
        i = int(np.argmax(found))
        return float(angles[i]), found[i]

    near, _ = best(np.arange(-LIMIT, LIMIT + COARSE / 2, COARSE))
    angle, sharp = best(
        np.arange(near - COARSE, near + COARSE + FINE / 2, FINE)
    )
    straight = _sharpness(xs, ys, half, 0.0)
    return angle, sharp / straight if straight else 1.0


def correction(rgb):
    """Degrees clockwise to turn the photo, 0.0 to leave it as it is."""
    if cv2 is None:
        return 0.0
    angle, gain = measure(rgb)
    # An angle at the end of the search is a page that fits no angle.
    if not START < abs(angle) < LIMIT or gain < GAIN:
        return 0.0
    return round(-math.copysign(abs(angle) - LEFT, angle), 1)


def levelled(rgb, degrees):
    """`rgb` turned `degrees` clockwise on a canvas that holds all of it,
    the corners filled from the photo's own edge."""
    h, w = rgb.shape[:2]
    r = math.radians(abs(degrees))
    wide = int(round(w * math.cos(r) + h * math.sin(r)))
    high = int(round(h * math.cos(r) + w * math.sin(r)))
    m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), -degrees, 1.0)
    m[0, 2] += (wide - w) / 2.0
    m[1, 2] += (high - h) / 2.0
    return cv2.warpAffine(
        rgb,
        m,
        (wide, high),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )


def level_photo(rgb, degrees):
    """`levelled` as a lossless PNG, to stand in for the upload from here
    on, as facing_pages.page_photo does."""
    buf = io.BytesIO()
    Image.fromarray(levelled(rgb, degrees)).save(
        buf, format="PNG", compress_level=1
    )
    return buf.getvalue()

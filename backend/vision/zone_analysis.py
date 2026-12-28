# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
#
# zone_analysis.py — the three-zone letter-size rule, measured.
#
# Handwriting coaches teach letter size with one proportion rule: Latin
# letters live in three vertical zones (upper / middle / lower), and the
# proper reach is ONE-TO-TWO — a 't' stands two x-heights tall, a 'g'
# hangs two x-heights deep. The three classic mistakes are writing
# everything in one zone, over-reaching the upper zone, and over-reaching
# the lower zone.
#
# This module measures that rule directly from ink, per detected line:
#
#   1. binarise the line crop (iterative midpoint threshold, numpy only)
#   2. horizontal projection profile (ink pixels per row)
#   3. the densest contiguous row band is the MIDDLE zone: its top edge
#      is the midline, its bottom edge the baseline
#   4. topmost / bottommost rows with meaningful ink give the ascender
#      and descender extents
#   5. ascender reach = (upper + middle) / middle   (target 2.0)
#      descender reach = (lower + middle) / middle  (target 2.0)
#
# Aggregated over lines (medians, robust to one bad detection), the
# result scores Factor 6 from real geometry instead of the tall-letter
# share proxy, and fills the zoneProfile output with measured numbers.
# Latin-script only: zone conventions differ for Indic scripts (matras
# occupy the zones differently), so pages without enough Latin letters
# fall back to the proxy and say so.

import re

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None

import languages
from vision import page_rules
from vision.geometry import clamp_box

# The coach's rule: reach two x-heights up and down.
ZONE_TARGET_REACH = 2.0
# Full credit within this error; zero credit beyond ZONE_ZERO_ERR.
ZONE_FULL_ERR = 0.35
ZONE_ZERO_ERR = 1.00
# Over-emphasis ("heavy importance to a zone") beyond this reach.
ZONE_HEAVY_REACH = 3.2
# A line needs a middle band at least this tall (pixels) to be usable.
MIN_XHEIGHT_PX = 6
# A row this full, against the fullest row, is in the middle band.
DENSE_FRAC = 0.40

# Which letters rise above the small letters, drop below the line, and
# count as letters: the language pack (backend/languages, #206).
_PACK = languages.language()
_ASCENDER_RE = re.compile(_PACK.char_class("ascender"))
_DESCENDER_RE = re.compile(_PACK.char_class("descender"))
_LATIN_RE = re.compile(_PACK.char_class("letter"))


# A shadow across a line (#487): one threshold for the whole line takes
# shaded paper as ink once the paper's own brightness varies enough. The
# paper is what is left when strokes narrower than PAPER_WINDOW of the
# crop's height are closed over. Below PAPER_EVEN (its dark end against
# its light end, 5th and 95th percentiles) the crop is evened out first.
# The benchmark's photos measure 0.94 or more and are left untouched.
PAPER_WINDOW = 0.25
PAPER_EVEN = 0.9


def even_paper(crop):
    """The crop with a shadow's effect on the paper divided out, or the
    crop itself when its paper is evenly lit (or cv2 is missing)."""
    if cv2 is None or crop.size == 0:
        return crop
    k = max(9, int(crop.shape[0] * PAPER_WINDOW)) | 1
    paper = cv2.morphologyEx(
        np.ascontiguousarray(crop),
        cv2.MORPH_CLOSE,
        np.ones((k, k), np.uint8),
        borderType=cv2.BORDER_REPLICATE,
    )
    # Every fourth row and column is enough: the paper changes slowly.
    dark, light = np.percentile(paper[::4, ::4], (5, 95))
    if dark >= PAPER_EVEN * light:
        return crop
    soft = max(3, k // 3) | 1
    paper = cv2.blur(paper, (soft, soft), borderType=cv2.BORDER_REPLICATE)
    level = crop.astype(np.float32) * float(light) / np.maximum(paper, 1)
    return np.clip(np.rint(level), 0, 255).astype(np.uint8)


def binarise(crop):
    """Iterative midpoint threshold (Ridler-Calvard style), numpy only,
    on evenly lit paper (even_paper). Returns a boolean ink mask (True =
    ink). crop: uint8.

    The means come from the crop's 256 grey-level counts, not from its
    pixels again on every pass: the same sums of whole numbers, so the
    same threshold to the bit."""
    crop = even_paper(crop)
    counts = np.bincount(crop.ravel(), minlength=256)
    levels = np.nonzero(counts)[0]
    lo, hi = float(levels[0]), float(levels[-1])
    if hi - lo < 8.0:
        return np.zeros(crop.shape, dtype=bool)
    pixels = np.cumsum(counts)
    greys = np.cumsum(counts * np.arange(256))
    thr = 0.5 * (lo + hi)
    for _ in range(6):
        at = int(thr)  # grey levels up to thr are dark
        dark, light = int(pixels[at]), int(pixels[-1] - pixels[at])
        if dark == 0 or light == 0:
            break
        new = 0.5 * (
            float(greys[at]) / dark + float(greys[-1] - greys[at]) / light
        )
        if abs(new - thr) < 0.5:
            break
        thr = new
    return crop <= thr


def dense_band(profile):
    """Longest contiguous run of rows at >= DENSE_FRAC of peak density:
    the middle-zone (x-height) band."""
    peak = float(profile.max())
    dense = profile >= (peak * DENSE_FRAC)
    best = (0, -1)
    start = None
    for i, d in enumerate(list(dense) + [False]):
        if d and start is None:
            start = i
        elif not d and start is not None:
            if i - start > best[1] - best[0] + 1 or best[1] < best[0]:
                best = (start, i - 1)
            start = None
    return best if best[1] >= best[0] else None


def line_zone_bands(gray, line, others=()):
    """Zone geometry for one detected line.

    gray: full-page uint8 grayscale array. line: a line dict with its
    "box" [x, y, w, h]; others: the page's other lines, whose ink is left
    out. Returns dict with pixel heights (middle, upper, lower) and the
    reach ratios, or None when the line is unusable.

    The rows are summed on the line's own ink with its baseline levelled.
    Summed on the straight crop, a line climbing 3 degrees across the
    page smeared its small letters over the tall ones: the same page
    scored 7.3 flat and 3 tilted (vahini-web#482)."""
    # letter_geometry reads binarise and dense_band from this module.
    # pylint: disable-next=import-outside-toplevel,cyclic-import
    from vision import letter_geometry

    ink = letter_geometry.levelled_ink(gray, line, others)
    if ink is None:
        return None
    profile = ink.sum(axis=1).astype(np.float64)
    if float(profile.max()) < 3.0:
        return None

    band = dense_band(profile)
    if band is None:
        return None
    midline, baseline = band
    h_m = baseline - midline + 1
    if h_m < MIN_XHEIGHT_PX:
        return None
    own = _own_ink_extent(ink, midline, baseline)
    if own is None:
        return None
    asc_top, desc_bot = own
    h_u = max(0, midline - asc_top)
    h_l = max(0, desc_bot - baseline)

    return {
        "h_m": int(h_m),
        "h_u": int(h_u),
        "h_l": int(h_l),
        "asc_reach": (h_u + h_m) / float(h_m),
        "desc_reach": (h_l + h_m) / float(h_m),
    }


def _own_ink_extent(ink, midline, baseline):
    """Top and bottom rows of the ink blobs that belong to this line:
    those covering at least half of its x-height band. A neighbour's
    tail can dip into the band's edge but does not span it. None when
    cv2 is unavailable or no blob qualifies."""
    if cv2 is None:
        return None
    n, _, stats, _ = cv2.connectedComponentsWithStats(
        (ink > 0).astype(np.uint8), connectivity=8
    )
    need = 0.5 * (baseline - midline + 1)
    tops, bottoms = [], []
    for i in range(1, n):
        top = int(stats[i, cv2.CC_STAT_TOP])
        bottom = top + int(stats[i, cv2.CC_STAT_HEIGHT]) - 1
        if min(bottom, baseline) - max(top, midline) + 1 >= need:
            tops.append(top)
            bottoms.append(bottom)
    if not tops:
        return None
    return min(tops), max(bottoms)


# Printed ruling (#194): a worksheet's guide lines, or a notebook's
# four-line ruling, give each line's small-letter band from the paper
# instead of from the writing, so the band no longer moves with
# whatever else changes in the line. A rule is a row of pixels at least
# RULE_DARK grey levels darker than the paper RULE_THICK rows above and
# below it (thin, so a letter's stroke does not count), on at least
# RULE_COVER of the columns where the paper above and below is clear (a
# dashed midline counts), on rows clear across 30% of the writing.
RULE_DARK = 40
RULE_THICK = 4
RULE_COVER = 0.45
# A line is on the ruling when one gap between two rules holds this
# many times the ink per row of the gaps either side (_ruled_band).
RULE_DENSE = 1.5
# The page is measured against the ruling when at least this share of
# its measurable lines is on it, and at least two lines are.
RULED_SHARE = 0.5
# On four-line ruling the small-letter band is a third of the way from one
# written line to the next. Where it would be more than this share of it,
# the paper has one rule per line, an ordinary notebook, and the "band" is
# the whole line: the page is measured from its ink (web#483).
RULED_BAND_MAX = 0.6
# Someone who writes on every second line of an ordinary notebook passes the
# check above: the space between two rules is then half of the way. But the
# small letters fill a band printed for them, and reach less than this share
# of a notebook's line (#418: such pages scored 0 for tidy letters). The
# benchmark's planted four-line pages fill 0.79 or more; its writing on every
# second line of a drawn notebook fills 0.38 at most.
RULED_BAND_FILL = 0.6


def find_ruling(gray, x0, x1):
    """Printed ruling across columns x0 to x1 of the page: (rows, mask),
    the rule rows (each the middle of its run of rows) and the rule's
    pixels, to take out of the ink. ([], None) when there is none.

    A pixel is on a rule when it is RULE_DARK darker than the pixels
    RULE_THICK rows above and below it, and those two are paper. Only
    such columns are counted: where a letter stands on or crosses the
    rule, the column says nothing either way. The top and bottom edges
    of a line of writing are not rules: one side of them is ink."""
    if cv2 is None or x1 - x0 < 20:
        return [], None
    crop = np.ascontiguousarray(gray[:, x0:x1])
    k = RULE_THICK
    c = crop.astype(np.int16)
    up = np.full_like(c, 255)
    up[k:] = c[:-k]
    down = np.full_like(c, 255)
    down[:-k] = c[k:]
    paper = cv2.dilate(crop, np.ones((2 * k + 1, 15), np.uint8))
    light = paper.astype(np.int16) - RULE_DARK // 2
    clear = (up >= light) & (down >= light)
    thin = clear & (c < np.minimum(up, down) - RULE_DARK)
    near = thin.copy()
    near[1:] |= thin[:-1]
    near[:-1] |= thin[1:]
    counted = clear.sum(axis=1)
    cover = near.sum(axis=1) / np.maximum(1, counted)
    width = x1 - x0
    rows = np.nonzero((cover >= RULE_COVER) & (counted >= 0.3 * width))[0]
    if rows.size == 0:
        return [], None
    runs, start = [], rows[0]
    for a, b in zip(rows, list(rows[1:]) + [None]):
        if b is None or b != a + 1:
            runs.append((int(start), int(a)))
            start = b
    centres = [(a + b) / 2.0 for a, b in runs]
    # The rule's pixels: dark ones on its rows with paper above and
    # below, so a letter crossing or ending on the rule keeps its ink.
    dark = c < paper.astype(np.int16) - RULE_DARK
    stroke = (up < light) | (down < light)
    mask = np.zeros(gray.shape[:2], dtype=bool)
    for a, b in runs:
        lo, hi = max(0, a - 1), min(gray.shape[0], b + 2)
        mask[lo:hi, x0:x1] = dark[lo:hi] & ~stroke[lo:hi]
    return centres, mask


def ruled_zone_bands(gray, box, rules, rule_mask):
    """Zone geometry for one line measured against the printed ruling:
    the two rules around its small letters (_ruled_band) are its
    midline and baseline, and its letters' reach is taken from them.
    None when the line is not written on the ruling."""
    h_img, w_img = gray.shape[:2]
    x, y, w, h = [int(round(float(v))) for v in box[:4]]
    pad = max(4, h // 2)
    clamped = clamp_box(x, y - pad, max(1, w), h + 2 * pad, w_img, h_img)
    if clamped is None:
        return None
    x0, y0, x1, y1 = clamped
    if y1 - y0 < MIN_XHEIGHT_PX:
        return None
    ink = binarise(gray[y0:y1, x0:x1]) & ~rule_mask[y0:y1, x0:x1]
    profile = ink.sum(axis=1).astype(np.float64)
    if float(profile.max()) < 3.0:
        return None
    band = _ruled_band(
        profile,
        [r - y0 for r in rules if y0 <= r < y1],
        (y - y0, y + h - y0),
    )
    if band is None:
        return None
    top, bottom = band
    h_m = bottom - top
    reach = _ruled_reach(ink, top, bottom)
    if reach is None:
        return None
    asc, desc = reach
    return {
        "h_m": int(round(h_m)),
        "h_u": int(round(((asc or 1.0) - 1.0) * h_m)),
        "h_l": int(round(((desc or 1.0) - 1.0) * h_m)),
        "asc_reach": asc,
        "desc_reach": desc,
    }


def _ruled_band(profile, rules, inside):
    """The line's small-letter band on the ruling: of the gaps between
    two neighbouring rules (at least MIN_XHEIGHT_PX apart) whose middle
    lies inside the line's box (inside: its top and bottom rows), the one
    with the most ink per row, when it holds RULE_DENSE times the ink per row
    of the gaps either side. (top, bottom) in the profile's rows, or
    None.

    Small letters fill their band; only tall letters and tails cross the
    bands above and below. Where one dotted rule runs under each line,
    each gap holds a whole line of writing and no gap stands out, so
    the page keeps the measurement from the ink. The band does not come
    from the ink's own densest rows: a line of long ascenders thickens
    the rows above the midline, and that band would leave the ruling."""
    rules = sorted(rules)
    gaps = [
        (a, b) for a, b in zip(rules, rules[1:]) if b - a >= MIN_XHEIGHT_PX
    ]
    dens = [
        float(profile[int(round(a)) : int(round(b))].mean()) for a, b in gaps
    ]
    mine = [
        i
        for i, (a, b) in enumerate(gaps)
        if inside[0] <= (a + b) / 2 <= inside[1]
    ]
    if not mine:
        return None
    best = max(mine, key=lambda i: (dens[i], -i))
    others = [dens[i] for i in (best - 1, best + 1) if 0 <= i < len(dens)]
    if dens[best] <= 0 or not others:
        return None
    if dens[best] < RULE_DENSE * max(others):
        return None
    return gaps[best]


# A letter rises above the ruled small-letter band (or hangs below it)
# when it passes the band by more than this share of it.
TALL_PAST = 0.5


def _ruled_reach(ink, top, bottom):
    """The line's ascender and descender reach against its ruled band
    (rows top to bottom of the crop): the median over the letters that
    rise above it, and over those that hang below, each in ruled
    x-heights; None for a side no letter reaches, which says nothing
    about how long that side's letters are. The line's own letters are the ink
    blobs covering at least half of the band (_own_ink_extent).

    The median, not the tallest letter: a tail from the line above that
    touches one of this line's ascenders makes one blob as tall as both,
    and whether it touches differs from one page of the same passage to
    the next. A line whose tall letters are all longer still moves."""
    if cv2 is None:
        return None
    n, _, stats, _ = cv2.connectedComponentsWithStats(
        ink.astype(np.uint8), connectivity=8
    )
    h_m = bottom - top
    need = 0.5 * h_m
    ups, downs, own = [], [], 0
    for i in range(1, n):
        y0 = int(stats[i, cv2.CC_STAT_TOP])
        y1 = y0 + int(stats[i, cv2.CC_STAT_HEIGHT]) - 1
        if min(y1, bottom) - max(y0, top) + 1 < need:
            continue
        own += 1
        if top - y0 > TALL_PAST * h_m:
            ups.append((bottom - y0) / h_m)
        if y1 - bottom > TALL_PAST * h_m:
            downs.append((y1 - top) / h_m)
    if not own:
        return None
    asc = float(np.median(ups)) if ups else None
    desc = float(np.median(downs)) if downs else None
    return asc, desc


def _levelled_page(gray, boxes):
    """(gray, boxes) with each column moved up by what the printed lines
    drop there (page_rules.drift), so a rule keeps to its row: turned by
    one degree, a rule leaves its row after a sixth of the page, and
    find_ruling saw none (vahini-web#488). The same page back when its
    rules are level already."""
    drop = page_rules.drift(gray)
    if drop is None or np.ptp(drop) < 2:
        return gray, boxes
    h, w = gray.shape[:2]
    drop = drop - int(drop.min())
    rows = np.minimum(np.arange(h)[:, None] + drop[None, :], h - 1)
    out = []
    for box in boxes:
        x, y, bw, bh = [float(v) for v in box[:4]]
        a = min(w - 1, max(0, int(x)))
        own = drop[a : max(a + 1, int(x + bw))]
        # The box of a turned line is taller by what the line drops.
        tall = max(bh - float(np.ptp(own)), 0.5 * bh)
        middle = y + bh / 2.0 - (own.min() + own.max()) / 2.0
        out.append([x, middle - tall / 2.0, bw, tall])
    return np.take_along_axis(gray, rows, axis=0), out


def _ink_bands(gray, lines):
    """Each measurable line's zone bands taken from its own ink."""
    boxed = [l for l in lines if l.get("box")]
    bands = [
        line_zone_bands(gray, l, [o for o in boxed if o is not l])
        for l in boxed
    ]
    return [z for z in bands if z is not None]


def _ruled_lines(gray, lines):
    """Each line's zone bands measured against the page's printed
    ruling, or None when the page is not ruled (RULED_SHARE)."""
    boxes = [l.get("box") for l in lines if l.get("box")]
    if len(boxes) < 2:
        return None
    x0 = max(0, int(min(float(b[0]) for b in boxes)))
    x1 = min(gray.shape[1], int(max(float(b[0]) + float(b[2]) for b in boxes)))
    gray, boxes = _levelled_page(gray, boxes)
    rules, mask = find_ruling(gray, x0, x1)
    if len(rules) < 2:
        return None
    per_line = [ruled_zone_bands(gray, b, rules, mask) for b in boxes]
    middles = sorted(float(b[1]) + float(b[3]) / 2.0 for b in boxes)
    tall = _median([float(b[3]) for b in boxes])
    # Boxes side by side are one written line.
    steps = [s for s in np.diff(middles) if s >= 0.5 * tall]
    most = RULED_BAND_MAX * _median(steps) if steps else np.inf
    per_line = [z for z in per_line if z is not None and z["h_m"] <= most]
    if len(per_line) < max(2, RULED_SHARE * len(boxes)):
        return None
    return per_line


def _median(vals):
    return float(np.median(np.asarray(vals, dtype=np.float64)))


def _cv(vals):
    arr = np.asarray(vals, dtype=np.float64)
    if arr.size < 2 or abs(arr.mean()) < 1e-9:
        return 0.0
    return float(arr.std() / arr.mean())


def analyze_zones(gray, lines, clean=None):
    """Aggregate the three-zone rule over a page.

    gray: uint8 grayscale page. lines: OCR line dicts with 'box' and
    'text'. clean: the page without its printed lines (page_rules), for
    the bands taken from the ink; gray when not given. Returns a dict; available=False (with a reason) when the
    page cannot support the measurement, so callers can fall back to
    the proxy honestly."""
    text = " ".join(str(l.get("text", "") or "") for l in lines)
    latin = len(_LATIN_RE.findall(text))
    has_asc = bool(_ASCENDER_RE.search(text.lower()))
    has_desc = bool(_DESCENDER_RE.search(text.lower()))
    if latin < 12 or not (has_asc or has_desc):
        return {
            "available": False,
            "reason": "not enough Latin letters to apply the zone rule",
        }

    # On ruled paper the bands come from the printed lines; otherwise
    # from each line's own ink, as before.
    per_line = _ruled_lines(gray, lines)
    by_ink = _ink_bands(gray if clean is None else clean, lines)
    if per_line is not None and len(by_ink) >= 2:
        small, band = (
            _median([z["h_m"] for z in rows]) for rows in (by_ink, per_line)
        )
        if small < RULED_BAND_FILL * band:
            per_line = None
    ruled = per_line is not None
    if not ruled:
        per_line = by_ink
    if len(per_line) < 2:
        return {
            "available": False,
            "reason": "too few measurable lines for zone bands",
        }

    # A ruled line with no tall letter (or no tail) is left out of that
    # side; when no line has one, the letters stay in one zone (1.0).
    asc = [z["asc_reach"] for z in per_line if z["asc_reach"] is not None]
    desc = [z["desc_reach"] for z in per_line if z["desc_reach"] is not None]
    asc, desc = asc or [1.0], desc or [1.0]
    out = {
        "available": True,
        "linesUsed": len(per_line),
        "xHeightPx": _median([z["h_m"] for z in per_line]),
        "targetReach": ZONE_TARGET_REACH,
        "ascReach": round(_median(asc), 2) if has_asc else None,
        "descReach": round(_median(desc), 2) if has_desc else None,
        "ascReachCv": round(_cv(asc), 3) if has_asc else None,
        "descReachCv": round(_cv(desc), 3) if has_desc else None,
    }
    if ruled:
        out["ruled"] = True
    # The coach's three mistakes, named.
    flags = []
    for key, present in (("ascReach", has_asc), ("descReach", has_desc)):
        r = out[key]
        if not present or r is None:
            continue
        if r < 1.0 + ZONE_FULL_ERR:
            flags.append("single-zone")  # everything squashed into one zone
        elif r > ZONE_HEAVY_REACH:
            flags.append("upper-heavy" if key == "ascReach" else "lower-heavy")
    out["flags"] = sorted(set(flags))
    return out


def _reach_score(reach):
    """0..1 credit for one zone's reach against the 1:2 rule."""
    err = abs(reach - ZONE_TARGET_REACH)
    if err <= ZONE_FULL_ERR:
        return 1.0
    if err >= ZONE_ZERO_ERR:
        return 0.0
    return 1.0 - (err - ZONE_FULL_ERR) / (ZONE_ZERO_ERR - ZONE_FULL_ERR)


def zone_score(z):
    """Factor-6 score (0-10) from a measured zone analysis.

    Mean reach credit over the zones the text actually uses, minus a
    consistency penalty (up to 2 points) when reach varies line to
    line. Only call when z['available'] is True."""
    credits = []
    cvs = []
    if z.get("ascReach") is not None:
        credits.append(_reach_score(z["ascReach"]))
        cvs.append(z.get("ascReachCv") or 0.0)
    if z.get("descReach") is not None:
        credits.append(_reach_score(z["descReach"]))
        cvs.append(z.get("descReachCv") or 0.0)
    if not credits:
        return None
    base = 10.0 * (sum(credits) / len(credits))
    penalty = min(2.0, (max(cvs) / 0.35) * 2.0) if cvs else 0.0
    return max(0.0, min(10.0, base - penalty))

# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""The places a report circles for the five free skills.

Each place is one measurement that went into the skill's score: a line
whose height, angle or reading confidence stands apart from the rest of
the page, or one word gap measured from the ink. Nothing here measures
anything new; it keeps the position of numbers the scorer already uses,
so a circle can say "this is part of why" and nothing more.

Every place is a dict in processed-image pixels:

    bbox        [x, y, w, h] of the line or the gap
    kind        "line" or "gap"
    role        "look" (stands apart) or "keep" (closest to the page's
                usual, the writing to keep doing)
    region_id   the handwriting line it is in ("line_3")
    measure     what was compared: line_height, line_angle,
                read_confidence, word_gap
    value       the measurement (pixels, degrees, 0-1 confidence, or a
                gap divided by its line's height)
    reference   what it was compared with: the page median, level (0
                degrees) or the 0.85 confidence the report calls reliable
    deviation   how far value is from reference, as a share of the
                reference (or of the score's full scale for angles).
                This ranks places; it is not a probability.
    direction   taller/shorter, wider/narrower, tilted/level,
                unclear/clear
    line_confidence  the OCR confidence of the line the place is in

Selection is deterministic: sorted by deviation, then top, then left.
docs/02-how-a-scan-works.md, section 7, explains each rule.
"""

import re

import numpy as np

from vision import computer_vision
from vision import letter_boxes
from vision import letter_geometry
from vision.geometry import line_angles

MAX_LOOK = 3
# A line is "taller" or "shorter" when its height is this share away
# from the page's median line height; "keep" when within KEEP_SHARE.
SIZE_LOOK_SHARE = 0.20
# A word's small letters 30% taller or shorter than the page's usual.
WORD_SIZE_LOOK_SHARE = 0.30
# Lines tilted at least this many degrees. Factor 7 loses its full 10
# points at 8 degrees, so 2 degrees costs a quarter of the scale.
ANGLE_LOOK_DEG = 2.0
ANGLE_KEEP_DEG = 1.0
ANGLE_FULL_SCALE_DEG = 8.0
# The recognition level the report calls high (server/app.py).
RELIABLE_READ = 0.85
# A word gap at least half again, or half as much, as the usual gap.
GAP_LOOK_SHARE = 0.50
KEEP_SHARE = 0.10
GAP_KEEP_SHARE = 0.15
# Word Spacing is unmeasured below three gaps (scoring._MIN_WORD_GAPS).
MIN_GAPS = 3
MIN_LINES = 3
# A line that starts this far from the usual edge is marked, as a share
# of the writing's width (scoring_parts.margin).
MARGIN_OFF = 0.047
# Legibility (18) blends 1, 5, 8 and 7 in this order of weight.
LEGIBILITY_PARTS = ("1", "5", "8", "7")


def _place(
    item, bbox, kind, role, measure, value, reference, deviation, direction
):
    return {
        "bbox": [int(round(v)) for v in bbox],
        "kind": kind,
        "role": role,
        "region_id": item["evidence_id"],
        "measure": measure,
        "value": round(float(value), 3),
        "reference": round(float(reference), 3),
        "deviation": round(float(deviation), 3),
        "direction": direction,
        "line_confidence": round(float(item.get("score", 0) or 0), 3),
    }


def _order(entries):
    """entries: (deviation, item, bbox, ...). Largest deviation first,
    then top to bottom, then left to right."""
    return sorted(entries, key=lambda e: (-e[0], e[2][1], e[2][0]))


def _word_size_places(lines, geo, page_h):
    """Words whose small-letter height is far from the size expected
    where they sit (letter_geometry.size_words), the measurement Letter
    size is scored from."""
    words = letter_geometry.size_words(lines, geo, page_h)
    if len(words) < MIN_LINES:
        return None
    rows = _order(
        [
            (abs(wd["xheight"] - want) / want, item, wd["bbox"], wd, want)
            for item, wd, want in words
            if want > 0
        ]
    )
    if not rows:
        return None
    out = [
        _place(
            item,
            box,
            "word",
            "look",
            "word_xheight",
            wd["xheight"],
            want,
            dev,
            "taller" if wd["xheight"] > want else "shorter",
        )
        for dev, item, box, wd, want in rows
        if dev >= WORD_SIZE_LOOK_SHARE
    ][:MAX_LOOK]
    dev, item, box, wd, want = rows[-1]
    if dev <= KEEP_SHARE:
        out.append(
            _place(
                item,
                box,
                "word",
                "keep",
                "word_xheight",
                wd["xheight"],
                want,
                dev,
                "even",
            )
        )
    return out


def _size_places(lines):
    if len(lines) < MIN_LINES:
        return []
    heights = [float(l["box"][3]) for l in lines]
    median = float(np.median(heights))
    if median <= 0:
        return []
    rows = _order(
        [
            (abs(h - median) / median, l, l["box"], h)
            for l, h in zip(lines, heights)
        ]
    )
    out = [
        _place(
            l,
            box,
            "line",
            "look",
            "line_height",
            h,
            median,
            dev,
            "taller" if h > median else "shorter",
        )
        for dev, l, box, h in rows
        if dev >= SIZE_LOOK_SHARE
    ][:MAX_LOOK]
    dev, l, box, h = rows[-1]
    if dev <= KEEP_SHARE:
        out.append(
            _place(
                l, box, "line", "keep", "line_height", h, median, dev, "even"
            )
        )
    return out


def angles_on_page(lines, paper=None):
    """(line, angle) for the lines the line-angle scores count
    (geometry.line_angles: a short outline is left out), each angle in
    degrees against the page as those scores measure it
    (features.page_angles, #306), unsigned, so a mark and its score agree
    on a turned photo. paper: the page's printed rules (page_rules.ruling)."""
    # The scorer imports vision; importing it back at load time would
    # make a loop (computer_vision does the same).
    # pylint: disable=import-outside-toplevel
    from scoring_parts.features import page_angles
    from scoring_parts.page import _page_tilt_degrees

    angled = line_angles(lines)
    against = page_angles(
        [(l["box"], a) for l, a in angled], _page_tilt_degrees(lines), paper
    )
    return [(l, abs(a)) for (l, _), a in zip(angled, against)]


def _angle_places(lines, paper=None):
    angled = angles_on_page(lines, paper)
    if len(angled) < 2:
        return []
    rows = _order(
        [(a / ANGLE_FULL_SCALE_DEG, l, l["box"], a) for l, a in angled]
    )
    out = [
        _place(l, box, "line", "look", "line_angle", a, 0.0, dev, "tilted")
        for dev, l, box, a in rows
        if a >= ANGLE_LOOK_DEG
    ][:MAX_LOOK]
    dev, l, box, a = rows[-1]
    if a <= ANGLE_KEEP_DEG:
        out.append(
            _place(l, box, "line", "keep", "line_angle", a, 0.0, dev, "level")
        )
    return out


def _wordy(item):
    """A line of letters: three or more, and more letters than anything
    else (not a row of slashes or a row of digits; #140)."""
    text = re.sub(r"\s+", "", str(item.get("text") or ""))
    letters = sum(1 for ch in text if ch.isalpha())
    return letters >= 3 and letters > len(text) / 2


def _reading_places(lines):
    read = [l for l in lines if _wordy(l)]
    if len(read) < 2:
        return []
    rows = _order(
        [
            (
                (RELIABLE_READ - float(l.get("score", 0) or 0))
                / RELIABLE_READ,
                l,
                l["box"],
            )
            for l in read
        ]
    )
    out = [
        _place(
            l,
            box,
            "line",
            "look",
            "read_confidence",
            l.get("score", 0) or 0,
            RELIABLE_READ,
            dev,
            "unclear",
        )
        for dev, l, box in rows
        if dev > 0
    ][:MAX_LOOK]
    dev, l, box = rows[-1]
    if dev <= 0:
        out.append(
            _place(
                l,
                box,
                "line",
                "keep",
                "read_confidence",
                l.get("score", 0) or 0,
                RELIABLE_READ,
                0.0,
                "clear",
            )
        )
    return out


def _gap_places(arr, lines, geo):
    """Every gap the scorer counts for Word Spacing, with its place: the
    ink gaps inside each line, each divided by its small letters' height
    (letter_geometry.gap_units), geo: measure_page's for lines. The
    space between two boxes on one row is not a word gap (scoring.py)."""
    gaps = []
    for l, unit in zip(lines, letter_geometry.gap_units(lines, geo)):
        breaks = computer_vision.line_word_breaks(arr, l, unit=unit)
        for px, x0, x1 in breaks or []:
            _x, y, _w, h = l["box"]
            gaps.append((px / unit, l, [x0, y, x1 - x0, h]))
    widest = letter_geometry.gap_limit([g for g, _, _ in gaps])
    gaps = [found for found in gaps if found[0] <= widest]
    if len(gaps) < MIN_GAPS:
        return []
    median = float(np.median([g for g, _, _ in gaps]))
    if median <= 0:
        return []
    rows_ = _order(
        [(abs(g - median) / median, l, box, g) for g, l, box in gaps]
    )
    out = [
        _place(
            l,
            box,
            "gap",
            "look",
            "word_gap",
            g,
            median,
            dev,
            "wider" if g > median else "narrower",
        )
        for dev, l, box, g in rows_
        if dev >= GAP_LOOK_SHARE and box[2] > 0
    ][:MAX_LOOK]
    dev, l, box, g = rows_[-1]
    if dev <= GAP_KEEP_SHARE and box[2] > 0:
        out.append(
            _place(l, box, "gap", "keep", "word_gap", g, median, dev, "even")
        )
    return out


def _legibility_places(places):
    """The look places of the skills Legibility blends, taken in turn by
    weight, one place per line or gap."""
    out, seen = [], set()
    queues = [
        [p for p in places.get(n, []) if p["role"] == "look"]
        for n in LEGIBILITY_PARTS
    ]
    for depth in range(MAX_LOOK):
        for n, queue in zip(LEGIBILITY_PARTS, queues):
            if depth < len(queue) and len(out) < MAX_LOOK:
                p = queue[depth]
                key = (p["kind"], tuple(p["bbox"]))
                if key not in seen:
                    seen.add(key)
                    out.append({**p, "from_factor": int(n)})
    return out


def free_skill_places(arr, accepted, geo=None, paper=None):
    """{"1": [...], "5": [...], "7": [...], "8": [...], "18": [...]} for
    accepted handwriting lines (computer_vision._factor_region_map's
    list, already numbered). Skills that need reading get no places when
    nothing was read (the cv-fallback path). geo: the lines' measurements
    (letter_geometry.measure_page), when the caller has them."""
    read = any(str(l.get("text") or "").strip() for l in accepted)
    if geo is None:
        geo = letter_geometry.measure_page(arr, accepted)
    by_word = _word_size_places(accepted, geo, arr.shape[0])
    places = {"5": by_word if by_word is not None else _size_places(accepted)}
    if read:
        places["1"] = _reading_places(accepted)
        places["7"] = _angle_places(accepted, paper)
        places["8"] = _gap_places(arr, accepted, geo)
        places["18"] = _legibility_places(places)
    return places


def _point_pairs(pts):
    return [[round(float(x), 1), round(float(y), 1)] for x, y in pts]


def _resting_line(poly, line_geo):
    """The outline's bottom edge, moved up to where the line's letters
    rest. The edge keeps the angle that was scored but wraps the tails:
    drawn there, a line ending in "handwriting" showed the red line under
    the tail of its g, slipping away from level writing
    (vahini-web#476). line_geo: letter_geometry.measure_line's, or None."""
    left, right = [list(map(float, p[:2])) for p in (poly[3], poly[2])]
    if line_geo:
        (ax, ay), (bx, by) = line_geo["baseline"]
        middle = (left[0] + right[0]) / 2.0
        rests = ay + (by - ay) * (middle - ax) / max(1.0, bx - ax)
        up = min(0.0, rests - (left[1] + right[1]) / 2.0)
        left[1] += up
        right[1] += up
    return [left, right]


def _margin(arr, accepted):
    """The usual starting edge and up to two lines that start off it, from
    the rows' starts Margin Discipline is scored on (scoring_parts.margin),
    or None when it has too few to score. On a leaning photo the edge is
    drawn where it passes the line the report shows."""
    # pylint: disable-next=import-outside-toplevel
    from scoring_parts import margin

    begins = margin.measure(arr, accepted)
    if begins["spread"] is None:
        return None
    rows = [
        (item, x)
        for item, x, counted in zip(
            begins["starts"], begins["lefts"], begins["counted"]
        )
        if counted
    ]
    middle = float(np.median([x for _, x in rows]))
    off = sorted(
        [(i, x - middle) for i, x in rows if abs(x - middle) >= MARGIN_OFF],
        key=lambda p: (-abs(p[1]), p[0]["box"][1]),
    )[:2]
    usual = float(np.median([i["box"][0] for i, _ in rows]))
    if off:
        usual = float(off[0][0]["box"][0]) - off[0][1] * begins["width"]
    return {
        "usual_x": round(usual, 1),
        "top": int(min(i["box"][1] for i in accepted)),
        "bottom": int(max(i["box"][1] + i["box"][3] for i in accepted)),
        "off": [
            {
                "region_id": i["evidence_id"],
                "bbox": [int(v) for v in i["box"]],
            }
            for i, _ in off
        ],
    }


def page_measurements(arr, accepted, read_letters=None, paper=None):
    """What was measured on the page, as geometry to draw beside the
    scores (the report's "What we measured on your page"): the steepest
    line's fitted baseline, one line's small-letter band, the usual
    starting edge and the lines that start off it, and the line the
    reader found hardest. Coordinates are processed-image pixels. Holds
    measurements only, never a score, so every tier may receive it."""
    if not accepted:
        return {}
    width = float(arr.shape[1])
    geo = letter_geometry.measure_page(arr, accepted)
    out = {"lines": len(accepted)}
    # The slope drawn is the one Writing on the line is scored from: each
    # line's outline from the reader (its top edge gives the angle,
    # scoring.py), against the page as the score measures it (#306),
    # drawn along the outline's bottom edge. A fitted baseline can catch
    # a neighbouring line where outlines overlap.
    angled = [
        (item, a)
        for item, a in angles_on_page(accepted, paper)
        if len(item.get("poly") or []) >= 4
    ]
    if angled:
        item, angle = sorted(angled, key=lambda p: (-p[1], p[0]["box"][1]))[0]
        poly = item["poly"]
        geo_of = {id(i): g for i, g in zip(accepted, geo)}
        out["slope"] = {
            "mean_deg": round(float(np.mean([a for _, a in angled])), 2),
            "line": {
                "region_id": item["evidence_id"],
                "bbox": [int(v) for v in item["box"]],
                "angle": round(float(angle), 2),
                "baseline": _point_pairs(
                    _resting_line(poly, geo_of.get(id(item)))
                ),
            },
        }
    banded = [
        (item, g)
        for item, g in zip(accepted, geo)
        if g and len(g["words"]) >= 3
    ]
    if banded:
        median = float(np.median([g["xheight"] for _, g in banded]))
        item, g = sorted(
            banded,
            key=lambda p: (
                abs(p[1]["xheight"] - median),
                -len(p[1]["words"]),
                p[0]["box"][1],
            ),
        )[0]
        out["size"] = {
            "line": {
                "region_id": item["evidence_id"],
                "bbox": [int(v) for v in item["box"]],
                "baseline": _point_pairs(g["baseline"]),
                "midline": _point_pairs(g["midline"]),
            },
        }
    begins = _margin(arr, accepted)
    if begins:
        out["margin"] = begins
    read = [item for item in accepted if _wordy(item)]
    if len(read) >= 2:
        item = sorted(
            read, key=lambda i: (float(i.get("score", 0) or 0), i["box"][1])
        )[0]
        line = {
            "region_id": item["evidence_id"],
            "bbox": [int(v) for v in item["box"]],
        }
        poly = item.get("poly") or []
        if len(poly) >= 4:
            line["underline"] = _point_pairs([poly[3], poly[2]])
            # The letters the reader found hardest on that line, when the
            # scan's recogniser can read it again (letter_boxes.py).
            if read_letters is not None:
                letters = letter_boxes.hardest_letters(arr, item, read_letters)
                if letters:
                    line["letters"] = letters
        out["reading"] = {
            "confidence_pct": int(
                round(
                    100
                    * float(
                        np.mean([float(i.get("score", 0) or 0) for i in read])
                    )
                )
            ),
            "line": line,
        }
    return out

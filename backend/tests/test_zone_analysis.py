# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
#
# Tests for zone_analysis.py: the coaches' three-zone 1:2 letter-size
# rule measured from ink. Synthetic pages are drawn with known zone
# geometry, so every assertion checks the algorithm against ground
# truth: correct 1:2 writing scores high, one-zone writing scores low,
# and the coach's three named mistakes are flagged.

import os
import sys

import cv2
import numpy as np

from backend.tests import function_tests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from vision import letter_geometry  # noqa: E402
from vision.zone_analysis import (  # noqa: E402
    ZONE_TARGET_REACH,
    analyze_zones,
    binarise,
    even_paper,
    line_zone_bands,
    zone_score,
)


def _draw_line(page, x, y_mid_top, h_m, h_u, h_l, width):
    """Draw one synthetic text line: a dense x-height band with sparse
    ascender/descender strokes, like real writing's projection profile.
    y_mid_top is the midline row; baseline = y_mid_top + h_m - 1."""
    # middle zone: dense ink across the width (letter bodies)
    for col in range(x, x + width):
        if (col // 3) % 2 == 0:  # ~half the columns inked
            page[y_mid_top : y_mid_top + h_m, col] = 20
    # ascender strokes: a few columns reaching h_u above the midline
    if h_u > 0:
        for col in range(x + 6, x + width, 24):
            page[y_mid_top - h_u : y_mid_top + h_m, col : col + 2] = 20
    # descender strokes: a few columns hanging h_l below the baseline
    if h_l > 0:
        for col in range(x + 14, x + width, 30):
            page[
                y_mid_top : y_mid_top + h_m + h_l,
                col : col + 2,
            ] = 20


def _page_with_lines(n_lines, h_m, h_u, h_l, text, width=320):
    """White page with n_lines synthetic lines; returns (gray, lines)."""
    pitch = (h_m + h_u + h_l) * 3 + 30
    page = np.full((pitch * (n_lines + 1), width + 80), 245, dtype=np.uint8)
    lines = []
    for i in range(n_lines):
        y_mid = pitch * (i + 1)
        _draw_line(page, 30, y_mid, h_m, h_u, h_l, width)
        # detector-style box around the middle band (tight, like OCR)
        lines.append(
            {
                "text": text,
                "score": 0.9,
                "box": [30, y_mid - h_u, width, h_m + h_u + h_l],
            }
        )
    return page, lines


GOOD_TEXT = "the quick fog jumped by that lazy dog height"  # asc + desc


# --- band detection against ground truth ------------------------------------


def test_line_bands_recover_known_geometry():
    page, lines = _page_with_lines(1, h_m=20, h_u=20, h_l=20, text=GOOD_TEXT)
    z = line_zone_bands(page, lines[0])
    assert z is not None
    assert abs(z["h_m"] - 20) <= 3
    assert abs(z["asc_reach"] - 2.0) <= 0.25
    assert abs(z["desc_reach"] - 2.0) <= 0.25


def test_tightly_ruled_neighbour_line_does_not_count_as_reach():
    # The next line sits inside this line's padded crop, as on closely
    # ruled notebook paper. Its ink must not read as a descender.
    page = np.full((260, 400), 245, dtype=np.uint8)
    _draw_line(page, 30, 100, 20, 20, 20, 320)
    _draw_line(page, 35, 150, 20, 20, 20, 320)
    z = line_zone_bands(page, {"box": [30, 80, 320, 60]})
    assert z is not None
    assert abs(z["asc_reach"] - 2.0) <= 0.25
    assert abs(z["desc_reach"] - 2.0) <= 0.25


def test_unusable_crop_returns_none():
    page = np.full((60, 60), 245, dtype=np.uint8)  # blank paper
    assert line_zone_bands(page, {"box": [5, 5, 40, 20]}) is None


# --- a tilted photo (vahini-web#482) -------------------------------------------


def _tilted(page, lines, degrees):
    """The page and its line boxes turned about the page's middle."""
    h, w = page.shape
    turn = cv2.getRotationMatrix2D((w / 2, h / 2), -degrees, 1.0)
    out = []
    for l in lines:
        x, y, bw, bh = l["box"]
        corners = np.array(
            [[x, y, 1], [x + bw, y, 1], [x + bw, y + bh, 1], [x, y + bh, 1]]
        )
        poly = corners @ turn.T
        x0, y0 = poly.min(axis=0)
        x1, y1 = poly.max(axis=0)
        out.append(
            {**l, "poly": poly.tolist(), "box": [x0, y0, x1 - x0, y1 - y0]}
        )
    return cv2.warpAffine(page, turn, (w, h), borderValue=245), out


def test_the_same_writing_scores_the_same_on_a_tilted_photo():
    # As wide as a real line: 3 degrees is a rise of 47 px over it, more
    # than two small letters.
    page, lines = _page_with_lines(
        3, h_m=20, h_u=20, h_l=20, text=GOOD_TEXT, width=900
    )
    flat = zone_score(analyze_zones(page, lines))
    for degrees in (-3, -1.5, 1.5, 3):
        z = analyze_zones(*_tilted(page, lines, degrees))
        assert z["available"] is True, degrees
        assert "single-zone" not in z["flags"], degrees
        assert abs(zone_score(z) - flat) <= 1.0, (degrees, zone_score(z))


def test_a_tail_joined_to_the_line_below_is_not_this_lines_reach():
    page, lines = _page_with_lines(2, h_m=20, h_u=20, h_l=20, text=GOOD_TEXT)
    alone = line_zone_bands(page, lines[0], [lines[1]])
    y0 = int(lines[0]["box"][1])
    y1 = int(lines[1]["box"][1] + lines[1]["box"][3])
    page[y0 + 20 : y1, 44:46] = 20  # one stroke down through both lines
    z = line_zone_bands(page, lines[0], [lines[1]])
    assert abs(z["desc_reach"] - alone["desc_reach"]) <= 0.1


def test_a_row_read_twice_does_not_lose_its_ink():
    page, lines = _page_with_lines(1, h_m=20, h_u=20, h_l=20, text=GOOD_TEXT)
    again = {**lines[0], "box": [30, lines[0]["box"][1] + 4, 320, 60]}
    z = line_zone_bands(page, lines[0], [again])
    assert abs(z["asc_reach"] - 2.0) <= 0.25


def test_a_tail_at_the_end_does_not_tilt_a_joined_line():
    # Two joined words on a level line, the second ending in a long tail:
    # a fit through the two words' bottoms would lean towards it.
    mask = np.zeros((100, 400), dtype=bool)
    mask[40:60, 20:180] = True
    mask[40:60, 220:380] = True
    mask[60:95, 370:376] = True
    assert abs(letter_geometry._line_tilt(mask)) < 0.005


# --- the 1:2 rule scored ------------------------------------------------------


def test_correct_one_to_two_writing_scores_high():
    page, lines = _page_with_lines(3, h_m=20, h_u=20, h_l=20, text=GOOD_TEXT)
    z = analyze_zones(page, lines)
    assert z["available"] is True
    assert z["flags"] == []
    assert zone_score(z) >= 8.0


def test_single_zone_writing_scores_low_and_is_flagged():
    # the coach's first mistake: everything squashed into one zone
    page, lines = _page_with_lines(3, h_m=20, h_u=2, h_l=2, text=GOOD_TEXT)
    z = analyze_zones(page, lines)
    assert z["available"] is True
    assert "single-zone" in z["flags"]
    assert zone_score(z) <= 3.0


def test_upper_heavy_writing_is_flagged():
    # the coach's second mistake: heavy importance to the upper zone
    page, lines = _page_with_lines(3, h_m=14, h_u=36, h_l=14, text=GOOD_TEXT)
    z = analyze_zones(page, lines)
    assert z["available"] is True
    assert "upper-heavy" in z["flags"]
    assert zone_score(z) < 8.0


def test_target_is_the_coaches_rule():
    assert ZONE_TARGET_REACH == 2.0


# --- honest fallbacks ----------------------------------------------------------


def test_non_latin_page_is_unavailable_with_reason():
    page, lines = _page_with_lines(3, h_m=20, h_u=20, h_l=20, text="123 456")
    z = analyze_zones(page, lines)
    assert z["available"] is False
    assert "Latin" in z["reason"]


def test_too_few_lines_is_unavailable():
    page, lines = _page_with_lines(1, h_m=20, h_u=20, h_l=20, text=GOOD_TEXT)
    z = analyze_zones(page, lines)
    assert z["available"] is False


# --- integration: factor 6 uses the measurement -------------------------------


def test_build_analysis_scores_factor6_from_zones():
    import scoring

    h_m, h_u, h_l = 20, 20, 20
    page, lines = _page_with_lines(4, h_m, h_u, h_l, GOOD_TEXT)
    rgb = np.stack([page] * 3, axis=2)
    # polys keep the other factors happy
    for l in lines:
        x, y, w, h = l["box"]
        l["poly"] = [[x, y], [x + w, y]]
    a = scoring.build_analysis(rgb, lines, {})
    d = a.to_dict()
    f6 = next(r for r in d["results"] if r["n"] == 6)
    assert "Measured zone bands" in f6["evidence"]
    assert f6["score"] >= 8.0
    zp = d["zoneProfile"]
    assert zp["method"].startswith("measured")
    assert abs(zp["ascenderReach"] - 2.0) <= 0.3


# ---- a shadow across the writing (#487)


def _uji_line():
    """A strip of one of the benchmark's real pages, in grey, one line of
    writing tall."""
    path = os.path.join(
        os.path.dirname(__file__),
        "..",
        "..",
        "benchmarks",
        "uji-clean",
        "pages",
        "UJI_W16.jpg",
    )
    gray = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    dark = (gray < 128).sum(axis=1)
    mid = int(np.argmax(dark))
    return gray[max(0, mid - 50) : mid + 50]


def _shadow(crop, depth):
    """A phone's shadow with a soft edge over the right half."""
    x = np.arange(crop.shape[1], dtype=np.float32)
    edge = 1.0 / (1.0 + np.exp(-(x - 0.5 * x.size) / 12.0))
    return np.clip(crop * (1.0 - depth * edge), 0, 255).astype(np.uint8)


def test_shadow_is_not_ink():
    """The ink found under a shadow is the ink found without it, on a
    real page's line; one threshold alone took the shaded paper too."""
    line = _uji_line()
    plain = binarise(line)
    assert 0.01 < plain.mean() < 0.3
    for depth in (0.15, 0.3, 0.5):
        ink = binarise(_shadow(line, depth))
        extra = (ink & ~plain).sum() / plain.sum()
        lost = (plain & ~ink).sum() / plain.sum()
        assert extra < 0.15, (depth, extra)
        assert lost < 0.15, (depth, lost)


def test_even_paper_leaves_an_evenly_lit_line_alone():
    """No correction, not even a rounding, where the light is even."""
    line = _uji_line()
    assert even_paper(line) is line
    dim = np.full((60, 300), 140, dtype=np.uint8)
    assert even_paper(dim) is dim
    black = np.zeros((60, 300), dtype=np.uint8)
    assert even_paper(black) is black


def test_shadow_keeps_the_letter_zones():
    """The zones of a shaded line match the same line in even light."""
    line = _uji_line()
    h, w = line.shape
    box = [0, h // 4, w, h // 2]
    plain = line_zone_bands(line, {"box": box})
    shaded = line_zone_bands(_shadow(line, 0.45), {"box": box})
    assert plain is not None and shaded is not None
    assert abs(plain["h_m"] - shaded["h_m"]) <= 2


# unittest discovery collects TestCase classes only (#228).
FunctionTests = function_tests(globals())

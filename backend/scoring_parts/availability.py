# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
#
# availability.py - which factors this page cannot measure, and the
# "Not measured" wording, reason and scoring_inputs each one reports.
# What each factor needs lives in factor_needs.py (#207); this adds the
# two rules it does not hold: Word Spacing's three gaps, Loop
# Closure's five letters with a bowl and Margin Discipline's three
# line starts.

from scoring_parts import needs as factor_needs

_MIN_WORD_GAPS = 3
# Factors that used to fall back to another measurement when the page
# held too little for their own (vahini-web#484), by the feature that is
# None then. A stand-in measures something else, so the factor is not
# measured instead. Ascender/Descender Control has the same rule, by its
# zone check (missing_kind).
_OWN_MEASURE = {
    9: "letter_gap_spread",
    11: "line_wave",
    12: "line_lean_std",
    17: "slant_std",
}
# Loop Closure needs this many letters with a bowl on lines measured in
# the ink (features._stroke_features); with fewer, one open bowl moves
# the score by a fifth or more.
MIN_BOWLS = 5
# Why a factor is not measured, by the kind its missing need gives
# (factor_needs.py).
_UNMEASURED_REASONS = {
    "imu": "Requires time-series data from the sensor pen.",
    "ocr": "Requires recognised text from the page.",
    "insufficient": "Needs at least three measurable word gaps.",
    "script": "Reads English letters; not measured on this script.",
    # Joined cursive (#277): the reason code is the scoring_inputs
    # method, letters_joined. Words for families wait for the owner's
    # approval (docs/12-report-rules.md), so none are given yet.
    "joined": None,
}
# Factors whose "insufficient" has its own reason and evidence:
# Loop Closure (#200) and Margin Discipline (#201).
_FACTOR_REASONS = {
    3: f"Needs at least {MIN_BOWLS} letters with a bowl on measured lines.",
    10: "Needs at least three lines starting at the margin.",
    6: "Needs more tall and tail letters on measured lines.",
    9: "Needs at least five gaps between letters.",
    11: "Needs a line with enough letters to follow.",
    12: "Needs at least three lines with upright strokes.",
    17: "Needs at least three words with upright strokes.",
}
_FACTOR_EVIDENCE = {
    3: (
        f"Fewer than {MIN_BOWLS} letters with a bowl (a, b, d, e, g, o, "
        "p, q) were found on lines measured in the ink."
    ),
    10: "Fewer than three lines start at the left margin on this page.",
    6: "Too few tall and tail letters could be measured on this page.",
    9: "Fewer than five gaps between letters could be measured.",
    11: "No line held enough letters to see whether it waves.",
    12: "The lean of fewer than three lines could be measured.",
    17: "The lean of fewer than three words could be measured.",
}
# The evidence line an unmeasured factor shows, by kind.
_UNMEASURED_EVIDENCE = {
    "imu": "A still photo cannot measure pen motion or pressure.",
    "script": (
        "This measure reads English letters, and none were "
        "recognised on this page."
    ),
    "insufficient": (
        "Fewer than three gaps between words could be measured on "
        "this page."
    ),
    "ocr": (
        "Text recognition did not read this page, so this factor "
        "could not be measured."
    ),
}


def page_supplies(lines, fx, zone_based, style=None):
    """The needs this page supplied (factor_needs.page_supplies). style:
    the style check (style_analysis.analyze_style); a page it calls
    cursive has its letters joined."""
    # Lines from computer_vision.fallback_line_regions() (no OCR engine
    # produced any line) carry empty text, a placeholder 0.0 confidence
    # and level rectangles. Factors that read those inputs would publish
    # 0.0 for letter formation and a perfect 10.0 for line angle that the
    # page never produced, so they are reported as not measured instead.
    joined = bool(
        style and style.get("available") and style["verdict"] == "cursive"
    )
    return factor_needs.page_supplies(
        lines, fx.get("latin_letters", 0), zone_based, joined
    )


def missing_kind(n, fx, supplied):
    """Why factor n is not measured on this page ("imu", "ocr",
    "insufficient", "script" or "joined"), or None when it is
    measured."""
    # The one check (factor_needs.py): which need, if any, this page
    # did not supply for this factor.
    lacking = factor_needs.missing_kind(n, supplied)
    if lacking is not None:
        return lacking
    if n == 8 and fx.get("word_gap_count", 0) < _MIN_WORD_GAPS:
        return "insufficient"
    if n == 3 and fx.get("bowl_share") is None:
        return "insufficient"
    if n == 10 and fx.get("left_spread", 0.0) is None:
        return "insufficient"
    if n in _OWN_MEASURE and fx.get(_OWN_MEASURE[n]) is None:
        return "insufficient"
    if n == 6 and "zones" not in supplied:
        return "insufficient"
    return None


# What a photo cannot show, for the Structure factors only the sensor
# pen measures (needs.py, #192); the Dynamics keep the line above.
_PEN_EVIDENCE = {
    2: "A still photo shows the finished letter, not the order its "
    "strokes were made in.",
    4: "At photo size a shaky stroke looks like the letters' own curves, "
    "so smoothness is measured by the sensor pen.",
}


def unmeasured_reason(kind, n=None):
    if kind == "insufficient" and n in _FACTOR_REASONS:
        return _FACTOR_REASONS[n]
    return _UNMEASURED_REASONS.get(kind)


def unmeasured_evidence(kind, n=None):
    if kind == "imu" and n in _PEN_EVIDENCE:
        return _PEN_EVIDENCE[n]
    if kind == "insufficient" and n in _FACTOR_EVIDENCE:
        return _FACTOR_EVIDENCE[n]
    return _UNMEASURED_EVIDENCE.get(kind) or ""


def unmeasured_inputs(kind, fx, n=None):
    """The scoring_inputs an unmeasured factor reports."""
    if kind == "imu":
        return {"method": "sensor_required", "features": {}}
    if kind == "ocr":
        return {"method": "recognition_required", "features": {}}
    if kind == "script":
        return {
            "method": "script_not_supported",
            "features": {"latin_letters": 0},
        }
    if kind == "joined":
        return {"method": "letters_joined", "features": {"style": "cursive"}}
    if n == 3:
        return {
            "method": "insufficient_data",
            "features": {"bowl_letters": fx.get("bowl_letters", 0)},
        }
    if n == 10:
        return {
            "method": "insufficient_data",
            "features": {"margin_rows": fx.get("margin_rows", 0)},
        }
    if n in (6, 9, 11, 12, 17):
        return {"method": "insufficient_data", "features": {}}
    return {
        "method": "insufficient_data",
        "features": {"word_gap_count": fx.get("word_gap_count", 0)},
    }

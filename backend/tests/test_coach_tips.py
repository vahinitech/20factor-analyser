# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
#
# Tests for the coach-tip engine: the library will hold hundreds of
# tips, so what matters is SELECTION - relevance gating, score-driven
# priority, the report cap, and the 'why' that names the measurement
# behind every chosen tip.

import ast
import os
import sys
from pathlib import Path

from backend.tests import function_tests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from report import coach_tips, practice_catalog  # noqa: E402
from report.coach_tips import (  # noqa: E402
    MAX_TIPS,
    PILLARS,
    TIP_LIBRARY,
    pillar_summary,
    select_tips,
)


def _ctx(scores=None, style=None, finishing=None, text=""):
    return {
        "scores": scores or {},
        "style": style,
        "finishing": finishing,
        "text": text,
    }


MIXED_STYLE = {
    "available": True,
    "verdict": "mixed",
    "shares": {"cursive": 0.4, "print": 0.3, "mixed": 0.3},
    "advice": "Pick one style and stay with it.",
}

FINISHING = {
    "available": True,
    "wordCount": 5,
    "tip": {
        "id": "finishing-letters",
        "title": "The 10 letters that improve your handwriting",
        "text": "finish with a small upward stroke",
    },
}


def test_library_ids_are_unique():
    ids = [t["id"] for t in TIP_LIBRARY]
    assert len(ids) == len(set(ids))


def test_selection_never_exceeds_the_cap():
    selected, count = select_tips(
        _ctx(scores={13: 2.0}, style=MIXED_STYLE, finishing=FINISHING)
    )
    assert len(selected) <= MAX_TIPS
    assert count == len(TIP_LIBRARY)


def test_coaching_selection_is_exactly_capped_at_max_tips():
    # No ctx["text"], so the "fun" letter-n-tops card can't qualify
    # (_latin_share of an empty text is 0.0): every selected entry here
    # is a coaching tip, and there are comfortably more than MAX_TIPS
    # relevant ones for this context, so the coaching cap is exact.
    selected, _ = select_tips(
        _ctx(scores={13: 2.0}, style=MIXED_STYLE, finishing=FINISHING)
    )
    assert all(t["kind"] != "fun" for t in selected)
    assert len(selected) == MAX_TIPS


def test_selection_allows_one_fun_card_beyond_the_coaching_cap():
    # Real contract (see select_tips' docstring): at most MAX_TIPS
    # COACHING entries, plus at most one additional "fun" card - so
    # the total list can be MAX_TIPS + 1 long. English text with 5+
    # n's qualifies the letter-n-tops fun card.
    ctx = _ctx(
        scores={13: 2.0},
        style=MIXED_STYLE,
        finishing=FINISHING,
        text="many friendly northern penguins nap near ponds",
    )
    selected, _ = select_tips(ctx)
    coaching = [t for t in selected if t["kind"] != "fun"]
    fun = [t for t in selected if t["kind"] == "fun"]
    assert len(coaching) == MAX_TIPS
    assert len(fun) == 1
    assert fun[0]["id"] == "letter-n-tops"
    assert len(selected) == MAX_TIPS + 1
    # documents the real contract: total is bounded by cap + 1 fun card
    assert len(selected) <= MAX_TIPS + 1


def test_mixed_style_outranks_everything():
    selected, _ = select_tips(
        _ctx(scores={13: 2.0}, style=MIXED_STYLE, finishing=FINISHING)
    )
    assert selected[0]["id"] == "one-style-only"


def test_low_speed_score_floats_the_speed_tip():
    weak = select_tips(_ctx(scores={13: 2.0}))[0]
    strong = select_tips(_ctx(scores={13: 9.5}))[0]
    # relevant either way (practice helps everyone), but a weak page
    # ranks it first and says so in the why
    assert weak[0]["id"] == "speed-three-ways"
    assert "2.0/10" in weak[0]["why"]
    assert "general practice habit" in strong[0]["why"]


def test_irrelevant_tips_stay_silent():
    # clean style + no qualifying words: only the speed tip applies
    selected, _ = select_tips(_ctx(scores={13: 8.0}))
    ids = [t["id"] for t in selected]
    assert "one-style-only" not in ids
    assert "finishing-letters" not in ids


def test_every_selected_tip_carries_a_why():
    selected, _ = select_tips(
        _ctx(scores={1: 4.0, 13: 4.0}, finishing=FINISHING)
    )
    assert selected
    for tip in selected:
        assert tip["why"]
        assert tip["title"]
        assert tip["text"]


def test_weak_formation_boosts_the_finishing_tip():
    weak = select_tips(_ctx(scores={1: 2.0, 13: 9.0}, finishing=FINISHING))
    strong = select_tips(
        _ctx(scores={1: 9.5, 3: 9.5, 13: 9.0}, finishing=FINISHING)
    )
    weak_ids = [t["id"] for t in weak[0]]
    strong_ids = [t["id"] for t in strong[0]]
    # weak formation ranks the craft tip above the speed habit
    assert weak_ids.index("finishing-letters") < weak_ids.index(
        "speed-three-ways"
    )
    # strong page keeps it available but below the general habit
    assert strong_ids.index("speed-three-ways") < strong_ids.index(
        "finishing-letters"
    )


def test_a_broken_tip_never_breaks_the_report():
    bad = {
        "id": "explodes",
        "title": "boom",
        "relevant": lambda ctx: True,
        "priority": lambda ctx: 1 / 0,
        "text": lambda ctx: "never",
        "why": lambda ctx: "never",
    }
    TIP_LIBRARY.append(bad)
    try:
        selected, _ = select_tips(_ctx(scores={13: 5.0}))
        assert all(t["id"] != "explodes" for t in selected)
    finally:
        TIP_LIBRARY.remove(bad)


# --- the fun track ------------------------------------------------------------


def _english_ctx(scores=None):
    return _ctx(
        scores=scores or {},
    ) | {"text": "running down nine lanes when nothing went wrong"}


def test_letter_n_card_appears_on_english_pages_only():
    selected, _ = select_tips(_english_ctx())
    ids = [t["id"] for t in selected]
    assert "letter-n-tops" in ids
    card = [t for t in selected if t["id"] == "letter-n-tops"][0]
    assert card["kind"] == "fun"
    assert "same top" in card["text"]

    telugu = _ctx() | {"text": "చేతిరాత అందம" * 10}
    ids = [t["id"] for t in select_tips(telugu)[0]]
    assert "letter-n-tops" not in ids


# Words that read the writer from the writing. The terms of use promise
# the check "does not judge personality, character, intelligence", and a
# child reads these cards; an earlier fun card read decisiveness from the
# letter n. Checked in every card's text and title, in the source, so a
# card that only fires on some pages cannot slip past.
_WRITER_WORDS = (
    "grapholog",
    "personality",
    "character trait",
    "decisive",
    "thinker",
    "introvert",
    "extrovert",
    "temperament",
    "your nature",
    "reveals who",
)


def test_no_card_reads_the_writer():
    # Every string in the tip library (titles, texts, whys, examples and
    # the pieces of f-strings), read from the source with ast so a card
    # that only fires on some pages is checked too.
    tree = ast.parse(Path(coach_tips.__file__).read_text(encoding="utf-8"))
    library = next(
        node.value
        for node in ast.walk(tree)
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        and any(
            isinstance(t, ast.Name) and t.id == "TIP_LIBRARY"
            for t in (
                node.targets if isinstance(node, ast.Assign) else [node.target]
            )
        )
    )
    strings = " ".join(
        node.value.lower()
        for node in ast.walk(library)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    )
    assert "letter n" in strings  # the walk reached the cards
    for word in _WRITER_WORDS:
        assert word not in strings, word


def _tip_strings(tip_id):
    return " ".join(
        str(part)
        for score in (2.0, 9.5)
        for tip in TIP_LIBRARY
        if tip["id"] == tip_id
        for part in (
            tip["title"],
            tip["text"](_ctx(scores={13: score})),
            tip["why"](_ctx(scores={13: score})),
        )
    )


def test_speed_tip_rests_and_stops_when_the_hand_hurts():
    # vahini-web#613: it used to say "write as fast as you can".
    text = _tip_strings("speed-three-ways").lower()
    for words in ("rest your hand", "if your hand hurts", "less clear"):
        assert words in text, words


def test_no_card_promises_speed_or_writes_through_pain():
    tree = ast.parse(Path(coach_tips.__file__).read_text(encoding="utf-8"))
    docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    strings = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docs
    ]
    claims = practice_catalog.claim_pattern()
    assert claims.search("write as fast as you can")
    assert not claims.search("Exercises alone do not make you faster")
    for text in strings:
        found = claims.search(text)
        assert found is None, (found.group(0), text)


def test_fun_card_never_displaces_coaching():
    # weakest possible page: every coaching tip fires at high priority
    ctx = _english_ctx(scores={1: 1.0, 13: 1.0, 15: 1.0})
    ctx["style"] = MIXED_STYLE
    ctx["finishing"] = FINISHING
    selected, _ = select_tips(ctx)
    coaching = [t for t in selected if t["kind"] == "coach"]
    fun = [t for t in selected if t["kind"] == "fun"]
    assert len(coaching) == MAX_TIPS  # full coaching allocation intact
    assert len(fun) == 1  # the fun card rides its own slot
    assert selected[-1]["id"] == "letter-n-tops"  # after the coaching


def test_magic_strokes_floats_on_weak_formation():
    selected, _ = select_tips(_ctx(scores={1: 2.0, 13: 9.0}))
    assert selected[0]["id"] == "magic-strokes"
    assert "circle drills rebuild it" in selected[0]["why"]


def test_letter_x_tip_needs_an_x_on_the_page():
    with_x = _ctx() | {"text": "six extra boxes fixed next to the taxi"}
    ids = [t["id"] for t in select_tips(with_x)[0]]
    assert "letter-x-two-curves" in ids

    without_x = _ctx() | {"text": "running down the lane one morning"}
    ids = [t["id"] for t in select_tips(without_x)[0]]
    assert "letter-x-two-curves" not in ids

    # advice describes the Latin letterform: never on a non-Latin page
    telugu = _ctx() | {"text": "చేతిరాత అందం x " + "అకషర " * 20}
    ids = [t["id"] for t in select_tips(telugu)[0]]
    assert "letter-x-two-curves" not in ids


def test_letter_x_tip_floats_on_weak_scores_and_cites_evidence():
    ctx = _ctx(scores={1: 3.0}) | {"text": "six boxes of tax forms"}
    selected, _ = select_tips(ctx)
    assert selected[0]["id"] == "letter-x-two-curves"
    card = selected[0]
    assert "3 time(s)" in card["why"]
    assert "3.0/10" in card["why"]
    assert "reverse e" in card["text"]


def _ids(ctx):
    return [t["id"] for t in select_tips(ctx)[0]]


def test_r_vs_s_tip_gates_on_the_rs_cluster():
    # "Mars" and "cars" put r directly before s - the confusion spot
    assert "letter-r-vs-s" in _ids(
        _ctx(scores={1: 2.0}) | {"text": "life on mars and cars"}
    )
    # r and s present but never adjacent: stays silent
    assert "letter-r-vs-s" not in _ids(
        _ctx(scores={1: 2.0}) | {"text": "red sand on the road"}
    )


def test_c_family_tip_needs_three_of_the_five_letters():
    assert "c-family-rhythm" in _ids(
        _ctx(scores={3: 2.0}) | {"text": "a good quad dog"}
    )
    # only o and a present: not enough of the family on the page
    assert "c-family-rhythm" not in _ids(
        _ctx(scores={3: 2.0}) | {"text": "on a boat"}
    )


def test_z_tip_gates_on_z():
    assert "letter-z-easy-build" in _ids(
        _ctx(scores={1: 2.0}) | {"text": "the zoo was open"}
    )
    assert "letter-z-easy-build" not in _ids(
        _ctx(scores={1: 2.0}) | {"text": "the park was open"}
    )


def test_s_join_tip_is_cursive_only():
    cursive = {
        "available": True,
        "verdict": "cursive",
        "shares": {"cursive": 0.9, "print": 0.05, "mixed": 0.05},
        "advice": "",
    }
    printed = dict(cursive, verdict="print")
    text = {"text": "save some sums"}
    assert "joining-s-outside" in _ids(
        _ctx(scores={15: 2.0}, style=cursive) | text
    )
    # a print page never joins, so the join tip stays silent
    assert "joining-s-outside" not in _ids(
        _ctx(scores={15: 2.0}, style=printed) | text
    )


def test_calligraphy_tip_is_low_priority_general_guidance():
    # relevant on any page, but never the headline: craft tips with
    # page evidence must outrank it
    ctx = _ctx(scores={1: 2.0}) | {"text": "the zoo was amazing"}
    ids = _ids(ctx)
    assert "no-calligraphy-fonts" not in ids[:1]
    # near the bottom of the always-relevant coaching track by design:
    # it only surfaces on pages with room in the report
    neutral = _ctx()
    always = {
        t["id"]: t["priority"](neutral)
        for t in TIP_LIBRARY
        if t.get("kind", "coach") == "coach" and t["relevant"](neutral)
    }
    assert always["no-calligraphy-fonts"] == min(always.values())


# --- the TIP diagnosis (Techniques / Interest / Practice) --------------------


def test_every_tip_declares_a_valid_pillar():
    for tip in TIP_LIBRARY:
        assert tip.get("pillar") in PILLARS, tip["id"]


def test_selected_cards_carry_their_pillar():
    selected, _ = select_tips(_ctx(scores={13: 2.0}))
    assert selected
    for tip in selected:
        assert tip["pillar"] in PILLARS


def test_pillar_summary_points_at_the_short_leg():
    # weak craft, decent speed: the technique leg is short
    weak_craft = pillar_summary(_ctx(scores={1: 2.0, 3: 6.0, 13: 8.0}))
    assert weak_craft["focus"] == "technique"
    assert weak_craft["pillars"]["technique"]["score"] == 2.0
    # sound craft, weak speed: the practice leg is short
    weak_practice = pillar_summary(_ctx(scores={1: 9.0, 3: 9.0, 13: 3.0}))
    assert weak_practice["focus"] == "practice"


def test_pillar_summary_needs_two_pillars_to_name_one():
    # a photo never measures practice, so there is nothing to compare
    photo = pillar_summary(_ctx(scores={1: 2.0, 3: 6.0}))
    assert photo["focus"] is None
    assert photo["pillars"]["technique"]["score"] == 2.0


def test_pillar_summary_never_pretends_to_measure_interest():
    s = pillar_summary(_ctx(scores={1: 2.0, 13: 2.0}))
    interest = s["pillars"]["interest"]
    assert interest["measured"] is False
    assert interest["score"] is None
    assert "only you know" in interest["note"]
    # and with no scores at all, nothing is invented
    empty = pillar_summary(_ctx())
    assert empty["focus"] is None


def test_skill_card_floats_on_a_weak_page():
    # a page weak across the board needs the mindset card most
    weak = select_tips(_ctx(scores={1: 2.0, 3: 2.0, 13: 8.0}))[0]
    assert any(t["id"] == "skill-not-subject" for t in weak)
    card = [t for t in weak if t["id"] == "skill-not-subject"][0]
    assert "skill gap" in card["why"]


def test_orwell_card_is_english_only():
    english = _ctx(scores={13: 2.0}) | {"text": "the answer was long"}
    assert "orwell-six-rules" in [
        t["id"] for t in select_tips(english, max_tips=6)[0]
    ]
    telugu = _ctx(scores={13: 2.0}) | {"text": "చేతిరాత అందం " * 10}
    assert "orwell-six-rules" not in [
        t["id"] for t in select_tips(telugu, max_tips=6)[0]
    ]


def test_slate_method_is_evidence_gated_remedial():
    # tracing only makes sense when Letter Formation is measurably
    # weak: a strong page (or an unmeasured one) never sees it
    weak = select_tips(_ctx(scores={1: 3.0}), max_tips=8)[0]
    assert "slate-method" in [t["id"] for t in weak]
    card = [t for t in weak if t["id"] == "slate-method"][0]
    assert "3.0/10" in card["why"]
    assert card["pillar"] == "practice"
    strong = select_tips(_ctx(scores={1: 9.0}), max_tips=8)[0]
    assert "slate-method" not in [t["id"] for t in strong]
    unmeasured = select_tips(_ctx(), max_tips=8)[0]
    assert "slate-method" not in [t["id"] for t in unmeasured]


def test_handwriting_vs_typing_stays_within_the_research():
    selected = select_tips(_ctx(scores={13: 5.0}), max_tips=8)[0]
    cards = [t for t in selected if t["id"] == "handwriting-vs-typing"]
    assert cards, "motivation card missing"
    card = cards[0]
    assert card["pillar"] == "interest"
    assert "by hand" in card["text"]
    # the lesson's claims about the writer are deliberately NOT
    # repeated: the cards describe the writing only
    assert "personality" not in card["text"].lower()
    assert "marker of who you are" not in card["text"].lower()


def test_tips_carry_handwritten_examples():
    # every selected card ships the examples the report draws in a
    # handwriting-style face - the tip is shown, not just told
    ctx = _ctx(scores={1: 2.0, 13: 2.0}) | {
        "text": "life on mars was a good quad dog zoo six"
    }
    selected, _ = select_tips(ctx)
    assert selected
    for tip in selected:
        assert tip["examples"], f"{tip['id']} has no examples"
        assert all(isinstance(e, str) and e for e in tip["examples"])


# unittest discovery collects TestCase classes only (#228).
FunctionTests = function_tests(globals())

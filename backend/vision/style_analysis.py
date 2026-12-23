# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Writing-style classification: cursive, print, or mixed.

The coach's rule (Telugu lesson transcript, Jul 2026): English can be
written three ways - cursive, non-cursive (print), or semi-cursive.
Cursive is correct. Print is also good. But NEVER mix the two in one
word: lifting the hand in some places and joining in others turns
"significant" into what reads as "sign if i cant" - inconsistent
joins create false word breaks for every reader, human or machine.

Measurement: each line's own ink is split into the words its text names
and into separate pieces (vision/letter_geometry.line_pieces: other
lines' tails are left out, and the dot of an i or a crossed bar belongs
to the letter it sits over). A word of n letters has n - 1 places where
the pen can join or lift, so its lift share is

    (pieces - 1) / (letters - 1)

    <= CURSIVE_MAX_LIFTS  -> nearly every letter joined: cursive
    >= PRINT_MIN_LIFTS    -> nearly every letter on its own: print
    in between            -> joined in places, lifted in others: mixed

The ink can also say "joined" without the text, which matters when the
reader read the page in pieces and missed words: a printed letter is
about one small-letter height wide, a joined word many. A page with
JOINED_INK_SHARE of its ink in pieces wider than JOINED_WIDTH is
cursive. The reverse proves nothing (a faint hairline breaks a joined
word into letters), so narrow pieces alone never make a page print.

Until vahini-web#481 the words were cut where a column gap of the padded
crop held no ink. The tails of the lines above and below fill those
gaps, so a whole line was often one "word" whose pieces were compared
with one word's letters, and 22 of the 31 pages of joined writing in
benchmarks/ were called print.

English/Latin writing-style rule only (the cursive/print/mixed craft
is a Latin-script convention): gated the same way zone_analysis gates
on Latin text, unavailable otherwise. A page whose text does not fit its
ink (the reader read other words than were written) is unavailable too,
never guessed.
"""

import languages
from vision import letter_geometry

# What counts as a Latin letter: the language pack (backend/languages).
_PACK = languages.language()
_LETTERS = _PACK.letter_set("letter")

# Minimum share of Latin letters (of all alphabetic characters, page-
# wide) required to run the style check - the same pack value
# coach_tips.py's _latin_share gates English-only lessons on.
MIN_LATIN_SHARE = _PACK.get("min_script_share")
# Lift share boundaries (module docstring). On the benchmark pages the
# middle word of joined writing lifts at 0 to 0.2 of its joins and that
# of printed writing at 1.0.
CURSIVE_MAX_LIFTS = 0.34
PRINT_MIN_LIFTS = 0.67
# Two-letter words have one join: they are all joined or all lifted and
# say little about the hand, and "is" or "it" is often lifted for its
# dot or bar in the neatest cursive.
MIN_LETTERS = 3
# A word in more pieces than it has letters, and one to spare for a
# broken stroke, is not the word the reader read.
SPARE_PIECES = 1
# The verdict needs this many words, and the text has to fit the ink on
# at least this share of the words looked at.
MIN_WORDS = 4
MIN_FIT_SHARE = 0.5
# Joined by width (module docstring). On the benchmark pages printed
# writing has 0 to 7% of its ink in pieces this wide, looped cursive 90%
# or more; one page needs MIN_WIDE such pieces.
JOINED_WIDTH = 2.5
JOINED_INK_SHARE = 0.7
MIN_WIDE = 4
# Page verdict: a style must own this share of words to be the verdict.
DOMINANT_SHARE = 0.65
STYLES = ("cursive", "print", "mixed")


def _is_latin_letter(c):
    return c in _LETTERS


def _latin_letter_count(word):
    return sum(1 for c in word if _is_latin_letter(c))


def _latin_share(text):
    """Share of Latin letters among all alphabetic characters in `text`.
    Same convention as coach_tips.py's _latin_share."""
    return _PACK.share(text)


def _word_lifts(words):
    """(lift shares, words that did not fit) from a line's (word, pieces)
    pairs: each word of MIN_LETTERS Latin letters or more gives its share
    of joins where the pen lifted, 0 (all joined) to 1 (all apart)."""
    lifts, misfits = [], 0
    for word, pieces in words:
        letters = _latin_letter_count(word)
        # Numerals and other scripts do not follow the join rule.
        if letters < MIN_LETTERS or any(
            c.isalnum() and not _is_latin_letter(c) for c in word
        ):
            continue
        if pieces > letters + SPARE_PIECES:
            misfits += 1
            continue
        lifts.append(min(1.0, (pieces - 1) / (letters - 1.0)))
    return lifts, misfits


def _joined_by_width(widths):
    """Whether most of the ink lies in pieces too wide to be a letter."""
    wide = [w for w in widths if w >= JOINED_WIDTH]
    return len(wide) >= MIN_WIDE and (
        sum(wide) >= JOINED_INK_SHARE * sum(widths)
    )


def _shares(lifts):
    """The words' shares of each style, summing to 1."""
    n = float(len(lifts))
    cursive = sum(1 for r in lifts if r <= CURSIVE_MAX_LIFTS) / n
    printed = sum(1 for r in lifts if r >= PRINT_MIN_LIFTS) / n
    return {
        "cursive": cursive,
        "print": printed,
        "mixed": max(0.0, 1.0 - cursive - printed),
    }


def analyze_style(gray, lines):
    """Classify the page's writing style: cursive, print, or mixed.

    gray: uint8 grayscale page. lines: OCR line dicts with 'box' and
    'text'. Returns availability honestly, per the coach's framing:
    cursive is correct, print is also good, mixing the two is the
    mistake to fix. English/Latin only: pages without enough Latin
    text return available=False rather than a guess (Telugu and other
    non-Latin scripts don't follow this cursive/print convention)."""
    full_text = " ".join(str(l.get("text", "") or "") for l in lines)
    if _latin_share(full_text) < MIN_LATIN_SHARE:
        return {
            "available": False,
            "reason": "not enough Latin text for the cursive/print rule",
        }

    lifts, misfits, widths = [], 0, []
    for l in lines:
        if not l.get("box"):
            continue
        pieces = letter_geometry.line_pieces(
            gray, l, [o for o in lines if o is not l and o.get("box")]
        )
        got, missed = _word_lifts(pieces["words"])
        lifts.extend(got)
        misfits += missed
        widths.extend(pieces["widths"])
    joined = _joined_by_width(widths)
    if not joined and len(lifts) < MIN_WORDS:
        return {
            "available": False,
            "reason": "too few measurable words to classify the style",
        }
    if not joined and len(lifts) < MIN_FIT_SHARE * (len(lifts) + misfits):
        return {
            "available": False,
            "reason": "the text read does not fit the ink on this page",
        }

    # Verdict is decided from the raw (unrounded) shares: rounding
    # first can flip a borderline case (e.g. 0.646 rounds to 0.65 and
    # would wrongly clear the DOMINANT_SHARE bar). Rounding is only for
    # the reported numbers below. shares and wordsUsed always describe
    # the words the text fitted, none on a page joined by width alone.
    raw = _shares(lifts) if lifts else dict.fromkeys(STYLES, 0.0)
    if joined or raw["cursive"] >= DOMINANT_SHARE:
        verdict, quality = "cursive", "good"
    elif raw["print"] >= DOMINANT_SHARE:
        verdict, quality = "print", "good"
    else:
        verdict, quality = "mixed", "needs-change"

    shares = {k: round(raw[k], 2) for k in STYLES}
    out = {
        "available": True,
        "wordsUsed": len(lifts),
        "shares": shares,
        "verdict": verdict,
        "quality": quality,
    }
    if verdict == "mixed":
        out["advice"] = (
            "Pick one style and stay with it. Cursive (no lifts inside "
            "a word) is correct; print (every letter separate, evenly "
            "spaced) is also good; joining in some places and lifting "
            "in others makes words break apart for the reader - the "
            "coach's example: 'significant' reads as 'sign if i cant'."
        )
    return out

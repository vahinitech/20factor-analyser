# SPDX-License-Identifier: AGPL-3.0-only
"""The report describes how letters are made, never the person who made
them (CLAUDE.md, "The report describes the writing, never the writer").

No text that reaches the report, the check page or the catalogue may
claim graphology (reading personality, character, mood, honesty or
intelligence from handwriting) or graphotherapy (changing handwriting to
change a person). The test reads every such source:

* the report tables in Python, by ast, so it needs none of the scan
  dependencies: the factor tables, the coach's extra aspects, the style
  check's advice and the finishing-letters tip;
* the practice catalogue as the browser and the server serve it;
* every versioned catalogue in backend/catalogs;
* every string in frontend/src, the pages in frontend/ and
  frontend/static/, and the "What's new" lines.

It also gives the encouraging-words rule (practice_catalog.AVOID_WORDS)
to report text that no other test reads: the style advice, the
finishing-letters tip and the report scripts outside
tests/report-words.test.mjs's list. The coach and factor tables have
their own test, and the catalogue checks its own text on import.
"""

import ast
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from report import practice_catalog  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
FRONTEND = ROOT / "frontend"

# Words that read a person from their handwriting. Bare "character" is
# not here: the report names letters "characters" ("Character
# Distinction"); only "character trait" and "your character" are.
# "confident" is not here either ("reading confidence" is a measurement);
# only "self-confidence" and "reads as confidence" are.
CLAIM_TERMS = re.compile(
    r"\bgrapholog\w*"
    r"|\bgraphotherap\w*"
    r"|\bpersonalit(?:y|ies)\b"
    r"|\bcharacter[ -]traits?\b"
    r"|\b(?:your|his|her|their|the writer's|a child's) character\b"
    r"|\bintrovert\w*|\bextr[ao]vert\w*"
    r"|\breveals? (?:your|who|the writer|a person|their|his|her)\b"
    r"|\bsays? about (?:you|the writer|a person)\b"
    r"|\b(?:dis)?honest(?:y|ly)?\b"
    r"|\bintelligen(?:ce|t)\b|(?-i:\bIQ\b)"
    r"|\bmood(?:s|y)?\b"
    r"|\bemotion(?:s|al|ally)?\b"
    r"|\btemperament\w*"
    r"|\b(?:in)?decisive\b|\bstubborn\b|\bambitious\b"
    r"|\b(?:optimis|pessimis)\w*"
    r"|\bself[- ]confiden\w*|\breads? as confiden\w*",
    re.I,
)

# Text that holds a claim word and makes no claim, by file and exact
# phrase. Keep each one narrow; an entry that no longer matches fails
# test_every_allowance_is_still_needed, so none outlives its text.
ALLOWED = (
    # The check page's FAQ (and its JSON-LD copy) says the check does
    # NOT read personality and is not graphology.
    ("frontend/analyser.html", "Does it say anything about personality?"),
    ("frontend/analyser.html", "It is not graphology"),
    # The old brand line on the demo pages names the product.
    ("frontend/static/vahini-demo-guide.html", "Handwriting Intelligence"),
    ("frontend/static/vahini-practice-sheet.html", "Handwriting Intelligence"),
    (
        "frontend/static/why-handwriting-matters.html",
        "Handwriting Intelligence",
    ),
    # Labelling pen-only qualities keeps the tool honest with adults.
    ("frontend/static/why-handwriting-matters.html", "keeps adults honest"),
)

# The Python tables whose strings reach a report, by file: whole
# assignments by name, or the values of these dictionary keys. The coach
# tips (report/coach_tips.py, TIP_LIBRARY) are not here yet: their
# letter-n "fun" card still reads the writer on main, and #381 rewrites
# it with its own check (test_coach_tips.test_no_card_reads_the_writer).
# Add TIP_LIBRARY here once #381 is on main.
PY_TABLES = {
    "scoring.py": {"names": ("_FACTOR_META", "_FACTOR_EXTRAS")},
    "report/plain_groups.py": {"names": ("COACH_EXTRA_ASPECTS",)},
    "vision/style_analysis.py": {"keys": ("advice",)},
    "vision/finishing_letters.py": {
        "names": ("TIP_TITLE",),
        "keys": ("tip",),
    },
}

# Report text that tests/report-words.test.mjs does not read, and the
# Python report text the coach-table test does not read.
AVOID_JS = (
    "frontend/src/engine/narrate.js",
    "frontend/src/engine/craft.js",
    "frontend/src/engine/forecast.js",
    "frontend/src/report/worksheets.js",
    "frontend/src/report/worksheet-catalog.js",
    "frontend/src/report/practice-select.js",
)
AVOID_PY = ("vision/style_analysis.py", "vision/finishing_letters.py")


def _strings_in(node):
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            yield sub.lineno, sub.value


def py_strings(rel, names=(), keys=()):
    """(line, text) for every string assigned to one of names, or held
    under one of keys in a dict literal or a ``x["key"] = ...``."""
    tree = ast.parse((BACKEND / rel).read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = (
                node.targets if isinstance(node, ast.Assign) else [node.target]
            )
            for t in targets:
                if isinstance(t, ast.Name) and t.id in names:
                    found.add(t.id)
                    yield from _strings_in(node.value)
                elif (
                    isinstance(t, ast.Subscript)
                    and isinstance(t.slice, ast.Constant)
                    and t.slice.value in keys
                ):
                    found.add(t.slice.value)
                    yield from _strings_in(node.value)
        elif isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values):
                if isinstance(k, ast.Constant) and k.value in keys:
                    found.add(k.value)
                    yield from _strings_in(v)
    missing = (set(names) | set(keys)) - found
    if missing:
        raise AssertionError(f"{rel}: nothing under {sorted(missing)}")


_JS_COMMENTS = re.compile(r"/\*[\s\S]*?\*/|^\s*//.*$", re.M)
_JS_STRINGS = re.compile(
    r"'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|`(?:[^`\\]|\\.)*`"
)


def js_strings(path):
    """Quoted and template strings, comments stripped first (the same
    reading as tests/report-words.test.mjs)."""
    code = _JS_COMMENTS.sub("", path.read_text(encoding="utf-8"))
    return [m.group(0) for m in _JS_STRINGS.finditer(code)]


def json_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from json_strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from json_strings(v)


def rel(path):
    return path.relative_to(ROOT).as_posix()


def claim_sources():
    """(where, text) for every text source the rule covers."""
    for name, spec in PY_TABLES.items():
        for line, text in py_strings(
            name, spec.get("names", ()), spec.get("keys", ())
        ):
            yield f"backend/{name}:{line}", text
    for text in json_strings(practice_catalog.browser_catalog()):
        yield "backend/report/practice_catalog.py", text
    for path in sorted((BACKEND / "catalogs").glob("*.json")):
        for text in json_strings(json.loads(path.read_text("utf-8"))):
            yield rel(path), text
    for path in sorted((FRONTEND / "src").rglob("*.js")):
        for text in js_strings(path):
            yield rel(path), text
    pages = [*FRONTEND.glob("*.html"), *(FRONTEND / "static").glob("*.html")]
    for path in sorted(pages):
        for n, line in enumerate(path.read_text("utf-8").splitlines(), 1):
            yield f"{rel(path)}:{n}", line
    whats_new = FRONTEND / "whats-new.json"
    for text in json_strings(json.loads(whats_new.read_text("utf-8"))):
        yield rel(whats_new), text


def without_allowed(where, text, used):
    for path, phrase in ALLOWED:
        if where.split(":")[0] == path and phrase in text:
            used.add((path, phrase))
            text = text.replace(phrase, "")
    return text


class ReportClaimsTest(unittest.TestCase):
    def test_no_graphology_or_personality_claims(self):
        hits, used, count = [], set(), 0
        for where, text in claim_sources():
            count += 1
            m = CLAIM_TERMS.search(without_allowed(where, text, used))
            if m:
                hits.append(f"{where}: {m.group(0)!r} in {text[:160]!r}")
        self.assertGreater(count, 5000, "the sources were not read")
        self.assertEqual(hits, [], "\n".join(hits))

    def test_every_allowance_is_still_needed(self):
        used = set()
        for where, text in claim_sources():
            without_allowed(where, text, used)
        self.assertEqual(set(ALLOWED) - used, set())

    def test_remaining_report_text_uses_encouraging_words(self):
        avoid = practice_catalog.avoid_pattern()
        bad = []
        for name in AVOID_PY:
            spec = PY_TABLES[name]
            for line, text in py_strings(
                name, spec.get("names", ()), spec.get("keys", ())
            ):
                if avoid.search(text):
                    bad.append(f"backend/{name}:{line}: {text[:120]!r}")
        for name in AVOID_JS:
            for text in js_strings(ROOT / name):
                m = avoid.search(text)
                if m:
                    bad.append(f"{name}: {m.group(0)!r} in {text[:120]!r}")
        self.assertEqual(bad, [], "\n".join(bad))

    def test_the_check_catches_a_planted_claim(self):
        planted = (
            "Your slant reveals your personality.",
            "Graphotherapy: change your handwriting, change your life.",
            "A graphologist reads a decisive thinker in a sharp n.",
            "Neat letters are a sign of intelligence.",
            "Big loops show an extrovert.",
            "Pressure shows your mood and emotional state.",
            "Tidy writing means an honest child.",
            "One steady lean reads as confidence.",
            "This is a character trait of the writer.",
        )
        for text in planted:
            self.assertTrue(CLAIM_TERMS.search(text), text)

    def test_the_check_leaves_letter_words_alone(self):
        # Today's real text that sits close to a claim word.
        clean = (
            "Character Distinction",
            "loop-bearing character consistency",
            "word-by-word reading confidence",
            "Smooth strokes make your page look calm and clear.",
            "every Unicode character on the line",
            "squid and liquid",
        )
        for text in clean:
            self.assertIsNone(CLAIM_TERMS.search(text), text)


if __name__ == "__main__":
    unittest.main()

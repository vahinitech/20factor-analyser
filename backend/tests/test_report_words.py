# SPDX-License-Identifier: AGPL-3.0-only
"""Children read the report, so its words encourage (CLAUDE.md): no "weak",
"wrong", "lowest" and the rest of practice_catalog.AVOID_WORDS in the coach
tips, the factor tips or the coach's extra aspects, as in the catalogue.

The text is read from the source with ast, so the test needs none of the
scan dependencies. Docstrings and comments are not report text and are
skipped; a tip that names the problem it helps with in a comment is fine."""

import ast
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from report import practice_catalog

BACKEND = Path(__file__).resolve().parents[1]

# The tables whose strings reach the report, by file.
REPORT_TABLES = {
    "report/coach_tips.py": ("TIP_LIBRARY",),
    "scoring.py": ("_FACTOR_META", "_FACTOR_EXTRAS"),
    "report/plain_groups.py": ("COACH_EXTRA_ASPECTS",),
}


def table_strings(rel, names):
    """(line, text) for every string constant assigned to one of names."""
    tree = ast.parse((BACKEND / rel).read_text(encoding="utf-8"))
    found = set()
    for node in tree.body:
        targets = []
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(
            node.target, ast.Name
        ):
            targets = [node.target.id]
        hit = [t for t in targets if t in names]
        if not hit:
            continue
        found.update(hit)
        for sub in ast.walk(node.value):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                yield sub.lineno, sub.value
    missing = set(names) - found
    if missing:
        raise AssertionError(f"{rel}: no table named {sorted(missing)}")


class ReportWordsTest(unittest.TestCase):
    def test_report_tables_use_encouraging_words(self):
        avoid = practice_catalog.avoid_pattern()
        bad = []
        for rel, names in REPORT_TABLES.items():
            for line, text in table_strings(rel, names):
                m = avoid.search(text)
                if m:
                    bad.append(f"{rel}:{line}: {m.group(0)!r} in {text!r}")
        self.assertEqual(bad, [], "\n".join(bad))

    def test_the_check_finds_an_avoided_word(self):
        # The pattern the test relies on still catches the words it should.
        avoid = practice_catalog.avoid_pattern()
        self.assertTrue(avoid.search("letters built in the wrong order"))
        self.assertTrue(avoid.search("your two lowest factors"))


if __name__ == "__main__":
    unittest.main()

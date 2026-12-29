# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""The checks registry (checks/checks.json, #348): the table fits its
schema and the check page holds each check's words, written for readers
who run no script."""

import html
import json
import os
import unittest

import jsonschema

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(os.path.dirname(BACKEND), "frontend", "analyser.html")


def _read(name):
    with open(os.path.join(BACKEND, "checks", name), encoding="utf-8") as f:
        return json.load(f)


class ChecksTests(unittest.TestCase):
    def setUp(self):
        self.table = _read("checks.json")

    def test_the_table_fits_its_schema(self):
        schema = _read("checks.schema.json")
        jsonschema.Draft7Validator.check_schema(schema)
        jsonschema.validate(self.table, schema)
        ids = [c["id"] for c in self.table["checks"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_a_check_cannot_carry_a_score(self):
        self.table["checks"][0]["score"] = 1
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(self.table, _read("checks.schema.json"))

    def test_the_page_holds_every_check(self):
        with open(PAGE, encoding="utf-8") as f:
            page = f.read()
        for check in self.table["checks"]:
            self.assertIn(f'id="check-{check["id"]}"', page)
            self.assertIn(f'id="{check["opens"]}"', page)
            for text in [check["intro"]] + [
                q["q"] for q in check["questions"]
            ]:
                self.assertIn(html.escape(text), page)


if __name__ == "__main__":
    unittest.main()

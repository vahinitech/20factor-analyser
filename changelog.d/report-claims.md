- The report describes the writing, never the writer. A new test,
  `backend/tests/test_report_claims.py`, reads the report, catalogue and
  check-page text sources and fails on graphology, personality, mood,
  honesty or intelligence claims. A slant line in narrate.js no longer
  says a steady lean "reads as confidence".
- The encouraging-words check now covers the report scripts and Python text
  no other test read (narrate.js, craft.js, forecast.js, the worksheet
  scripts, the style advice and the finishing-letters tip); two narrate.js
  drills no longer say "lowest".
- CLAUDE.md, AGENTS.md, the report skill and docs/12-report-rules.md make
  test-before-PR a hard rule: open a pull request only when the whole CI
  list passes locally, and name any suite that could not run.

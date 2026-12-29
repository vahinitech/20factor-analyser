# Scoring criteria: the 20 factors, targets and bands

What the analyser scores, how each score is computed, and where the
cut-offs sit. Everything on this page is read from the code, not
described from memory: sections from `_SECTIONS`, the overall's points
from `_OVERALL_POINTS`, factor
definitions from `_FACTOR_META` / `_FACTOR_EXTRAS` and `build_analysis()`,
all in `backend/scoring.py`; the formulas from `_score_factor_map()`,
which runs one file per section in `backend/scoring_parts/`
(`structure.py`, `spatial.py`, `dynamics.py`, `style.py`); and the zone
rule from `backend/vision/zone_analysis.py`.
If this page and the code ever disagree, the code wins; please file an
issue.

A worked report using these criteria is in
[`08-example-report.md`](08-example-report.md); before/after arcs in
[`09-case-studies.md`](09-case-studies.md). How the underlying pixel
measurements are made is a separate walkthrough:
[`05-computer-vision-algorithms.md`](05-computer-vision-algorithms.md).

## Sections, weights and the overall score

Each factor scores 0-10. A section's score is the plain average of its
measured factors:

| Section | Factors |
|---|---|
| Structure: letter shapes, size and control | 1-6 |
| Spatial: spacing, baseline and layout | 7-12 |
| Dynamics: speed, pressure and flow | 13-16 |
| Style and Readability: slant, legibility and neatness | 17-20 |

The overall 0-100 score counts five factors, as points out of 100
(owner, 23 October 2026; the evidence is in
[history/neat-pages-score-2026-10-23.md](history/neat-pages-score-2026-10-23.md)):

| Factor | Points |
|---|---|
| 1 Letter Formation | 40 |
| 7 Baseline Alignment | 20 |
| 5 Size Consistency | 20 |
| 11 Line Straightness | 10 |
| 17 Slant Consistency | 10 |

overall = sum of points x score / 10, over the five that are measured,
scaled back to 100 when one is not. Size counts only when it was
measured on at least 10 words or letter groups
(`_OVERALL_MIN_SIZE_WORDS`): from 3 words its score was 2 or more points
off the page's own in 20% of samples, from 10 in 8%. The other fifteen factors are still
scored and shown as practice findings; they do not move the overall. On
neat photos of real pages they misread good writing, and each comes back
once it passes a neat-page test. A page with none of the five measured
gets the earlier blend (the section scores weighted 0.30, 0.30, 0.20 and
0.20). A section's serialized `weight` is its share of the overall: the
points of its counted factors on that page.

A page with fewer than three lines of writing has no overall
(`_OVERALL_MIN_LINES`, vahini-web#480); a line read in pieces counts once
(`page.written_lines`). Single lines of the benchmark's real pages scored
5 points over their whole page on average and 90 or more on 64 of 77;
three lines came within 2 points of it. The factors that could be
measured are still scored, and the report asks for a longer page.

## Bands

Four bands, one threshold set for the whole report (`_band()`):

| Band | Range (0-10) |
|---|---|
| strong | ≥ 8.5 |
| good | 7.0 - 8.4 |
| developing ("dev") | 4.5 - 6.9 |
| focus | < 4.5 |

## The 20 factors

The measurement inputs are the OCR layer's detected lines (box, corner
polygon, recognized text, confidence) plus the page image. "CV" below is
the coefficient of variation (spread ÷ mean): 0 means perfectly
consistent. Each formula clamps to 0-10; `min(1, x/limit)` means the
score falls linearly and hits zero at the stated limit.

| # | Factor | What is measured | Score (0-10) | Report target |
|---|---|---|---|---|
| 1 | Letter Formation Accuracy | how surely each word was read (see "Reading word by word" below), less the most tangled word | `10·reading − 2.5·tangle` | shape dist ≤0.10 |
| 2 | Stroke Order Consistency | sensor pen only: not measured from a photo | — | edit dist ≤2 |
| 3 | Loop Closure | share of the letters read that have a bowl (a b d e g o p q) whose bowl is closed in the ink: a hole of bowl size in the small-letter band, counted word by word and never more than the word's bowl letters. Not measured below five bowl letters on measured lines | `10 · min(1, closed share / 0.9)` | ≥95% closed |
| 4 | Line Quality (Smoothness) | sensor pen only: not measured from a photo | — | jitter ≤0.5 px |
| 5 | Size Consistency | small-letter height consistency across words, measured along each line's baseline, each word against the size expected where it sits on the page (scraps, impossible readings and words with digits left out; `letter_geometry.size_words`); line box heights when fewer than three words can be measured | `10 · (1 − min(1, size CV / 0.60))` (line boxes: `/ 0.65`) | size CV ≤0.12 |
| 6 | Ascender / Descender Control | **measured** three-zone reach when the page supports it, else not measured (vahini-web#484) | see "The three-zone rule" below | ratio err ≤0.15 |
| 7 | Baseline Alignment | mean absolute line angle | `10 · (1 − min(1, mean °/ 8))` | RMS ≤0.08 x-h |
| 8 | Word Spacing | word gaps inside each line, in the line's small-letter heights (where every letter stands apart, placed from the text; otherwise the widest words − 1 ink gaps): their mean distance from the median gap, as a share of it, and the share of gaps under half or over twice the median (#197). Not measured below three gaps | `10 · (1 − min(1, spread / 1.0)) − 2 · min(1, odd share / 0.10)` | ≈1.0 x-h, CV ≤0.25 |
| 9 | Letter Spacing | gaps between the letters inside each word, in small letters: their median distance from their own word's median gap, as a share of it (at least 0.1 of a small letter); the share of gaps over twice their word's; and the share of words whose median gap is over twice the page's (#197). Below five gaps: not measured (vahini-web#484) | `10 · (1 − min(1, spread / 0.5)) − 1 · min(1, odd share / 0.20) − 3 · min(1, words apart / 0.10)` | gap CV ≤0.30 |
| 10 | Margin Discipline | how far the rows' starts stray from their median start, in shares of the writing's width, from the median start to the right end of the longest row and never under half the photo (web#485); the starts are turned back by the lines' angle, or not, whichever leaves them closer to one edge; a start more than 0.18 right of the median (a title, a date) is left out, and so is a paragraph's first line set in 0.024 to 0.18 (the first row, or a row after one that ends a quarter of the block's width short). Not measured below three counted rows, and Overall Neatness then leaves it out (#201) | `10 · (1 − min(1, left spread / 0.06))` | left CV ≤0.05 (the catalogue's wording; see #201) |
| 11 | Line Straightness | how far the most wandering line's letters drift off its own fitted baseline, in small letters (median, tails left out), whichever way the line slopes; no line with six letters or joined pieces: not measured (vahini-web#492) | `10 · (1 − min(1, wave / 0.5))` | drift ≤1° |
| 12 | Vertical Alignment | the spread of the lines' lean in degrees, a line's lean being the median of its words' (at least two); below three such lines: not measured (vahini-web#492) | `10 · (1 − min(1, lean std / 20))` | tilt CV ≤0.20 |
| 13 | Speed Consistency | speed proxy from stroke/line-width regularity | `10 · (1 − min(1, width CV / 0.85))` | velocity CV ≤0.20 |
| 14 | Pressure Consistency | pressure proxy from ink-density variance across lines | `10 · (1 − min(1, ink CV / 0.95))` | CV ≤0.20 |
| 15 | Stroke Continuity | continuity proxy from word morphology (letters per word vs 5) | `10 · (1 − min(1, |chars/word − 5| / 5))` | 0 unintended breaks |
| 16 | Pen Lift Frequency | pen-lift proxy from segmentation (char-width consistency) | `10 · (1 − min(1, char-width CV / 1.4))` | ≤0.3 lifts/char |
| 17 | Slant Consistency | the spread of the words' lean, in degrees; below three measured words: not measured (vahini-web#484) | `10 · (1 − min(1, lean std / 40))` | angle CV low |
| 18 | Legibility Score | how surely the words were read, blended with other factors | `0.30·(10·reading) + 0.30·F1 + 0.15·F5 + 0.15·F8 + 0.10·F7` | even & clear |
| 19 | Character Distinction | how surely the reader told the letters apart, word by word | `10·reading` | clear letter pairs |
| 20 | Overall Neatness | layout composite | `0.30·F5 + 0.20·F8 + 0.20·F10 + 0.15·F11 + 0.15·F17` | weighted variance |

Line angles for 7, 11 and 12 are measured against the page, not the
photo's edges: the page's tilt is its lines' median angle, and the part
of it beyond one degree (`TILT_FREE` in `scoring_parts/features.py`) is
taken as the camera's and taken out first (#304). Within a degree nothing
is taken out, so a page of four lines with one sinking still shows it.
Writing that all sinks looks like a turned photo that way, so the page is
read from its printed lines where it has them (`page_rules.ruling`), and
otherwise from the top and bottom edges of the sheet where the photo shows
both (`paper_edges.py`): the camera then answers for the edges' tilt and at
most 1.5 degrees more (vahini-web#478). The report's
slope row and its line marks (`marked_places.py`) measure the same way,
so a turned photo of level lines is not called sloping beside a high
score.

Every factor's report card also carries a `basedOn` count (how many
letters/words/lines fed it) and an evidence sentence naming the
measurement.

### Reading word by word (factors 1, 18, 19)

A scribbled word among 30 moved the old line-confidence average by about
0.03 (#193), so these three factors look at words, not the page mean
(`scoring._reading_features`):

- **Each word's reading.** The reader (PaddleOCR) returns one confidence
  per line, so each word starts at its line's confidence. Reading every
  line again letter by letter would give per-letter confidence, but in
  testing it took a scan past its memory limit, so it is not done.
- **Tangled words.** For each word, the ink in its small-letter band is
  cut into columns and the strokes each column crosses are counted, and
  the word's outline is followed to see how much it turns
  (`letter_geometry._crossings`, `_turning`). A word's tangle is the
  product of the two, each divided by the page's median word. On the 20
  real benchmark pages the most tangled word reached 1.18 to 1.47; a
  planted scribbled word reached 1.27 to 1.83. From 1.35 (`TANGLE_START`)
  to 1.9 (`TANGLE_FULL`) a word loses that share of its reading, and
  `tangle` in factor 1 is the same share for the page's most tangled
  word (2.5 points at most). Pages with fewer than six measured words
  skip this check.
- **A copied passage.** When the writer copied a known passage
  (`expected_text`), each copied word the reader did not read as written
  counts 0 (`words_read` is the share read as written).
- **reading** is `0.5·mean + 0.5·mean of the lowest quarter`: a word in
  the least sure quarter counts five times as much as another.

Character Distinction no longer takes marks off for digits: a clearly
written number is as distinct as a letter. Legibility's reading share is
not a factor, so the practice selection (`practice-select.js`) passes
Legibility's need to factors 1, 5, 7 and 8 in proportion to their weights.

### The three-zone rule (factor 6)

Handwriting coaches teach letter size as a 1:2 proportion across three
vertical zones: a `t` stands two x-heights tall, a `g` hangs two deep.
When the page has enough Latin letters, factor 6 is scored from
measured ink geometry (`zone_analysis.py`): per line, the line's own
ink is turned level by the angle that makes its rows sharpest, so a
tilted photo scores as a flat one (vahini-web#482), and the densest
horizontal band of ink is the middle zone (x-height); the topmost and
bottommost ink of the blobs that cover at least half of that band give
the ascender/descender extents, so a neighbouring line on closely ruled
paper does not count as reach, nor does a tail joined to a letter of the
next line while most of the line's ink is free of it; reach =
(zone + middle) / middle, target 2.0.

- Full credit within ±0.35 of 2.0; zero credit at an error of 1.0 or
  more; up to 2 points off when reach varies line to line.
- Named flags for the coaches' three classic mistakes: `single-zone`
  (reach < 1.35), `upper-heavy` / `lower-heavy` (reach > 3.2).
- Pages that can't support the measurement fall back to a tall-letter
  share proxy, and the report's `zoneProfile.method` field says which
  path produced the numbers, and why.
- **On printed ruling** (a worksheet's guide lines, a four-line
  notebook; #194) the bands come from the paper. A rule is a thin row
  darker than the paper above and below it across most of the writing
  (a dashed midline counts). A photo that is turned or bowed is levelled
  by its clearest rule first (`page_rules.drift`), because one degree
  takes a rule off its row. Each line's small-letter band is the gap
  between two rules that holds its small letters, with 1.5 times the
  ink per row of the gaps either side; the ruling is taken out of the
  ink, and the line's reach is the median over its letters that rise
  more than half a band above it (and, for tails, below it), in ruled
  x-heights. A line with no tall letter is left out of the ascender
  side, and likewise for tails. The page uses the ruling when at least
  half its lines, and two or more, are on it; otherwise it is measured
  from the ink as above. So is an ordinary notebook with one rule per
  line: there the gap between two rules is more than 0.6 of the way from
  one written line to the next (`RULED_BAND_MAX`), too tall for a
  small-letter band, and the rules are painted out of the ink first.
  `zoneProfile.method` says "the printed guide lines".

## Honesty rules — what a score does and doesn't claim

- **From a photo, Dynamics (13-16), Stroke Order (2) and Line Quality
  (4) are not scored.** True speed, pressure and pen lifts are motion, not
  ink; stroke order cannot be seen in a finished letter; and at
  phone-photo size a tremor wobbles on the same scale as the letters' own
  curves (an edge-roughness measure caught a planted shaky line on 8 of
  20 writers, #192). Photo reports mark these six factors `unmeasured`
  (`conf: "imu"`, `scoringInputs.method: "sensor_required"`, score `null`
  in the version-2 API), leave them out of section averages (Structure
  averages factors 1, 3, 5 and 6), rankings and coaching. None of them
  is in the overall, so Dynamics' serialized weight is 0. The static-ink
  proxy formulas for 13-16 remain only as documentation of what the pen
  path replaces. The dual-IMU sensor pen measures 13-16 directly, and the
  report marks pen-measured factors (`imuMeasured`).
- **Some factors lean on OCR text**: loop closure (#3) takes how many
  bowl letters each word has from the words read (the closing itself is
  measured in the ink), the factor-6 proxy path, and the reading term of
  letter formation, legibility and character distinction (#1, #18, #19).
  The rest is
  pure geometry and survives OCR being wrong or unavailable.
- **Slant (#17) is page-level tilt variability**, not a per-letter
  cursive-lean angle; loop closure counts closed bowls per word, not per
  letter, because the reader gives no letter boxes. Both simplifications
  are stated in
  [`05-computer-vision-algorithms.md`](05-computer-vision-algorithms.md).
- **Fragmented detection hurts spatial scores.** Word Spacing reads the
  gaps between detected segments on one row, so a line detected whole
  shows no measurable gap irregularity (scores 10); a page whose gaps
  split detection also drags Margin Discipline down, since fragments'
  left edges start mid-page. Case 2 in
  [`09-case-studies.md`](09-case-studies.md) shows both sides of this.
- **Sinking writing vs a tilted photo are indistinguishable** on plain
  paper when the photo does not show the sheet's top and bottom edges;
  the report prints that caveat next to the baseline
  drift note, and the margin measurement shares the coupling (audit
  note in [`08-example-report.md`](08-example-report.md)).
- **Two of the coaches' eight questions are never faked**: posture and
  page-to-page endurance appear with an honest note instead of a number
  unless the pen / a multi-page assessment measures them.
- **Determinism over models.** The same page always produces the same
  score — the reason progress tracking works. Where a model helps
  (reading messy words), it labels text and never decides a score.
- **Not a diagnostic tool.** Education and skill-building only: no
  medical, psychological or personality claims. The one graphology card
  in the coach tips is labelled folklore, for fun, and feeds no score.

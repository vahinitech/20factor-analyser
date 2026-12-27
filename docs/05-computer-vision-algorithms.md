# Computer Vision Algorithms in Vahini: How Each One Works

A plain-language walkthrough of **every computer-vision (CV) algorithm** the Vahini engine uses,
in the order they run. For each one: **what it is, why Vahini needs it, how it works step by step**,
and a tiny pseudocode sketch. No prior CV knowledge assumed.

> **Computer Vision (CV)** = software that "looks at" an image and extracts facts from it.
> Vahini's CV is **deterministic**: fixed maths, no randomness: so the same photo always
> produces the same measurements. Code: `backend/vision/computer_vision.py`, `geometry.py` (image, server-side), `imu.js` (pen motion, browser-side).

---

## 0. How it composes, from one stroke to the whole page

The algorithms below are listed in the order they run. This section connects
them: what each level of the page, character, word, line, whole page,
actually measures and which of the 20 factors it feeds. The report shows a
small diagram of exactly this next to a crop of the writer's own page, for
every factor.

**One character.** The page is thresholded to an ink mask (Otsu: pen or
print marks vs paper). Two measurements come straight from that mask:

- *Stroke width.* A distance transform gives every ink pixel its distance
  to the nearest background pixel; the ridge of that map is roughly half
  the stroke's width at that point. Printed type holds this width nearly
  constant end to end, low variance. A pen's width wanders with speed and
  pressure, higher variance: that variance, not the width itself, is the
  signal, and it is the main cue behind the printed-vs-handwriting split.
- *Edge crispness.* Canny edges divided by ink area. Print has sharp,
  mostly straight contours; a drawn line has soft, curved ones.
- *Loop closure* (Structure factor 3, for a/b/d/e/g/o/p/q) counts the
  closed bowls in each word's ink (section 11) against the bowl letters in
  the word read. The closing is measured in the pixels; only how many
  bowls a word should have comes from reading the words.

**One word.** A word's own bounding box, and its neighbours on the same
line, give two more measurements: the gaps between adjacent letters (their
consistency is Letter Spacing, factor 9) and the word's width divided by
its own letter count, an average character width. Inside the word's
small-letter band, the strokes each column of ink crosses are counted, and
the word's outline is followed to see how much it turns: a scribbled word
crosses and turns far more than the writer's other words, and Letter
Formation, Legibility and Character Distinction count it as hard to read
(#193). None of this needs the word read correctly. It only
needs the boxes OCR detection already draws around each cluster of ink,
the same orange boxes shown on the page in the report.

**One line.** A detected line carries a polygon, not just a box, so its
tilt is measurable directly, the angle between its first two corner
points. The average tilt across every line on the page is what Baseline
and Line Straightness measure. How much that tilt varies from line to
line, not its average, is what Vertical Alignment and Slant measure
instead: a page where one line suddenly veers scores worse here than a
page that leans the same modest amount throughout. Slant here is that
page-level tilt-variability signal, not a per-letter cursive-lean angle, a
simplification, like loop closure above. The line's own bounding-box
height, compared against every other line's, feeds Letter Formation and,
on pages too small to measure word by word, Size Consistency. Line
Quality (smoothness) and Stroke Order are left to the sensor pen (#192). Each line's left edge, collected down the
whole page, gives Margins: an edge that steps in and out scores lower than
one that holds steady. The vertical gap between consecutive lines'
centres feeds line-spacing rhythm.

**The whole page.** A few factors are not measured directly. They are
weighted blends of the ones above. Overall Neatness, for example, is 30%
Size Consistency, 20% Word Spacing, 20% Margins, 15% Line Straightness and
15% Slant. Legibility blends how surely the words were read with Letter
Formation, Size Consistency, Word Spacing and Baseline. Character
Distinction is how surely the words were read, word by word: a confident,
easy read implies clearly distinct letterforms.

**What never depends on reading the words correctly:** stroke width, glyph
height, edge crispness, letter and word spacing, baseline tilt, line
straightness, margins, line spacing. Every one of these comes from pixel
geometry and detected boxes, not from what the OCR engine thought the
letters said. **What does lean on it, as a secondary signal only:** loop
closure (how many bowls each word should have; whether they close is
measured in the ink) and the ascender/descender proxy (factor 6, the share
of tall/descending letters like b/d/f/h/k/l/t/g/j/p/q/y in the recognised
text), plus Character Distinction's confidence term. When OCR cannot read
a page at all, those factors are reported as not measured rather than
failing the scan. The geometry-only factors are unaffected either way.

---

## 1. Grayscale conversion (luminance)

**What:** turns the colour photo into shades of gray.
**Why:** handwriting analysis cares about *where ink is*, not its colour. One brightness number per
pixel is simpler and faster than three colour numbers.
**How:** each pixel's red, green and blue are blended with weights matching how bright the human eye
perceives each colour:

```
brightness = 0.299·R + 0.587·G + 0.114·B      # green looks brightest to the eye
```

---

## 2. Otsu's threshold (global binarization)

**What:** automatically picks the single best brightness cut-off separating **ink** from **paper**.
**Why:** we must label every pixel "ink or paper". A fixed cut-off (say 128) fails on dark photos or
faint pencil. Otsu finds the right cut-off *for this photo* with zero user settings.
**How (intuition):** a handwriting photo's brightness histogram has two humps: dark ink, light
paper. Otsu tries every possible cut-off (0–255) and keeps the one that best separates the two humps
(maximises the *between-group variance*):

```
for t in 0..255:
    split pixels into darker-than-t and lighter-than-t
    score(t) = group_size_A · group_size_B · (mean_A − mean_B)²
threshold = t with the highest score
ink(pixel) = brightness(pixel) < threshold
```

**Reference:** Otsu (1979), *A threshold selection method from gray-level histograms.*

---

## 3. Adaptive mean threshold (local binarization)

**What:** a *local* ink/paper cut-off that adjusts across the page.
**Why:** if a shadow falls over half the page, one global cut-off calls the whole shadow "ink".
A local cut-off follows the lighting and stays correct everywhere.
**How:** for each pixel, compare it to the **average brightness of its neighbourhood**: ink must be
noticeably darker than its surroundings. Computing thousands of neighbourhood averages is made
instant by an **integral image** (a running-total table where any rectangle's sum is 4 lookups):

```
integral[x,y] = sum of all brightness above-left of (x,y)      # built once
local_mean    = (rectangle sum via 4 lookups) / area
ink(pixel)    = brightness(pixel) < local_mean − C             # C ≈ 8, a small margin
```

**When used:** Vahini checks the photo's four corners; if their brightness differs a lot (uneven
light), it picks Adaptive, otherwise Otsu. The report states which ran.
**Reference:** Bradley & Roth (2007), *Adaptive thresholding using the integral image.*

---

## 4. Connected components (finding the letters)

**What:** groups touching ink pixels into blobs: in practice, individual letters and marks.
**Why:** every later measurement (size, spacing, lines) needs to know where each letter is.
**How:** flood fill. Start at any unlabelled ink pixel, spread to all touching ink pixels
(including diagonals = "8-connectivity"), label them as one component; repeat:

```
for each ink pixel not yet labelled:
    new label L
    stack = [pixel]
    while stack: p = pop; label p as L; push p's 8 unlabelled ink neighbours
    record component L's bounding box, area, centre
```

---

## 5. Quality gate (filtering noise and non-letters)

**What:** rejects blobs that are not plausible letters before measuring.
**Why:** dust specks, underlines, ruled lines and smudges would poison the statistics.
**How:** simple geometric tests against the **median letter height** (`medH`):

```
reject if: too small (h < 0.28·medH) or too tall (h > 4.2·medH)
        or tiny area (< 8 px) or page-spanning (w > 60% of page)
        or underline-shaped (aspect > 3.5 and short)
        or fill-ratio of bounding box < 4% (hairline) or > 92% (solid blob)
```

---

## 6. Printed-text detection (mixed pages)

**What:** spots lines of *printed* text (letterheads, form labels, tables) and excludes them.
**Why:** a doctor's-prescription pad or worksheet mixes print and handwriting; only the
handwriting should be scored.
**How:** printed lines are unnaturally *regular*. Per line, measure the variation (CV =
coefficient of variation) of letter heights, baseline deviation, and spacing; lines that are
"too perfect" (very low variation on several tests at once) are flagged printed and skipped.
The report then says how many printed lines were excluded.

---

## 7. Line & word grouping

**What:** organises letters into lines of text, and lines into words.
**How:** letters whose vertical centres are within ~0.7·medH of each other share a line; within a
line, a horizontal gap wider than ~0.6·medH starts a new word. From here on, "line" and "word" are
known objects the spacing/margin factors can measure.

---

## 8. Least-squares baseline fitting

**What:** re-discovers the invisible line each row of writing sits on.
**Why:** the baseline is the reference for straightness, drift, zone heights and "do letters sit on
the line?": five factors depend on it.
**How:** take the **bottom point of every letter** in the line and fit the straight line that
minimises the squared distances to them (ordinary least squares):

```
m, c = argmin Σ (letter_bottom_y − (m·x + c))²     # slope m, intercept c
drift_angle = atan(m)                               # F11 line straightness
wobble = RMS distance of letter bottoms off the line, ÷ x-height   # F7 baseline
```

(**RMS** = root-mean-square: a fair average of deviations that treats above/below equally.)

---

## 9. x-height & zone analysis (the 1:2 letter-size rule)

**What:** the height of a normal lowercase letter body (the height of "x"), used as the natural
ruler so all measurements work at any writing size, plus the three vertical **zones**:
upper (l, h, t), middle (a, o, e), lower (g, y, p).
**Why:** handwriting coaches teach letter size as one proportion: a 't' stands **two**
x-heights tall, a 'g' hangs **two** x-heights deep (the 1:2 rule). The three classic
mistakes are writing everything in one zone, over-reaching up, and over-reaching down.
**How** (`backend/vision/zone_analysis.py`, measured per line from ink):

```
even out the paper when its brightness varies by more than 10% (a shadow)
binarise the line crop (iterative midpoint threshold), keep the line's own ink
level it: the angle whose rows are sharpest (sum of squared row counts)
profile = ink pixels per row                       # horizontal projection
middle zone = longest contiguous run of rows ≥ 40% of peak density
midline = band top, baseline = band bottom, x-height = band height
ascender top / descender bottom = outermost rows of the blobs covering half the middle zone
ascender reach  = (upper + middle) / middle        # target 2.0
descender reach = (lower + middle) / middle        # target 2.0
```

**A shadow across the page.** One threshold for a whole line takes shaded paper as ink. The
paper's own brightness is what is left when the strokes are closed over; where its dark end is
under 0.9 of its light end, the line is divided by it first (`even_paper`). The letter shapes,
the writing style and the t-bars use the same step. Ten benchmark pages were shaded by
computer and measured with the same reader output: a hand's shadow (35% darker) took 29 points
off the overall score on average before, and 0.1 after. The benchmark's own photos measure 0.94
or more and are not touched. Two limits: these numbers leave out what a shadow does to the
reader, and pencil or faint pen on printed rules is a separate problem, not solved here.

Aggregated over lines with medians (one bad detection cannot skew the page), the reach
ratios score **F6** directly: full credit within ±0.35 of the 2.0 target, zero credit at
±1.0, minus a consistency penalty when reach varies line to line. The coach's mistakes are
named in the output as flags: `single-zone`, `upper-heavy`, `lower-heavy`. The report's
evidence line shows the measured numbers ("ascenders reach 1.8x the x-height").
Latin-script pages only: zone conventions differ for Indic scripts (matras occupy the
zones differently), so other pages keep the tall-letter-share proxy and the
`zoneProfile.method` field says which method produced the numbers.

---

## 10. Shear-search deslanting (slant measurement)

**What:** finds each word's dominant slant: robustly.
**Why:** per-pixel angle estimates are noisy on cursive. This classic method gives one clean slant
per word, so the spread across words is a true consistency measure (F17).
**How:** *try un-slanting the word at several candidate angles; the angle that makes the vertical
strokes stand most upright is the word's slant:*

```
for angle in [-42°…0°…+42°]:
    shear the word's ink columns by tan(angle)
    score = Σ (column height)²  over columns that are mostly solid ink
slant = angle with the best score
```

**Reference:** projection-profile deslanting as used in classical handwriting-recognition
pre-processing.

---

## 11. Loop-closure topology (flood fill from the border)

**What:** checks whether letters with a bowl (a, b, d, e, g, o, p, q) close it.
**How:** `letter_geometry.py` binarises each line and asks OpenCV for its contours with
`RETR_CCOMP`, which returns the ink's outer edges and, one level down, its holes. A hole is
background fully enclosed by ink: a closed bowl. A bowl left open, like a c, has no hole.

```
for each hole in the line's ink:
    keep it if it is 0.15 to 1.6 small letters across,
       reaches no lower than 0.3 small letters below the baseline,
       and either stays below 1.3 small letters up,
       or starts within 0.3 of the baseline (a bowl written tall)
for each word (or the whole line, when the words found do not match the words read):
    closed += min(holes kept in the word, bowl letters in the word)
closed share = closed ÷ bowl letters                  # F3, not measured below 5
```

The loops of tall letters (l, h, k) start half a small letter or more up their stem and rise
past the band; the loops of tails (g, j, y) hang below the baseline; neither is kept. A hole
that is not a bowl (a joined r, two letters touching) can only count up to its own word's bowl
letters, so it cannot make up for a bowl left open in another word.

---

## 12. Gradient-orientation analysis (stroke angles)

**What:** estimates the direction of every tiny piece of stroke from how brightness changes
around it (the **gradient**); stroke direction is perpendicular to the gradient.
**Why:** feeds vertical-alignment scatter (F12) and is the fallback slant method for very short
samples where shear-search lacks words to work on.

---

## 13. Document-type classification (layout only)

**What:** labels the upload: prose, short answers, equations, diagrams, mixed printed,
with an honest accuracy expectation printed on the report.
**How:** pure layout statistics (it never reads the words): number of lines and words, average
token length, presence of large non-text blobs, printed-line count, ink density. Rule-based and
fully explainable.

---

## 14. Sample-quality validity gate

**What:** judges whether the *photo itself* supports trustworthy scores, and says how to retake it.
**How:** checks sample size (letters, lines), source resolution, lighting evenness (corner spread)
and apparent writing size; grades **Good / Usable / Limited** and surfaces the issues plus one
retake tip ("fill the frame", "face a window") on the report's sample page.

---

## 15. Kalman filtering (pen signals: `imu.js`)

**What:** removes electrical jitter from the pen's 208 Hz sensor streams in real time.
**How:** a predict-then-correct loop per signal: predict where the value should be, then nudge
toward the new reading in proportion to how trustworthy it is (the **Kalman gain**):

```
p += q                  # uncertainty grows a little each step (process noise q)
k  = p / (p + r)        # gain: balance prediction vs new reading (sensor noise r)
x += k · (z − x)        # move estimate toward the reading z
p *= (1 − k)            # uncertainty shrinks after using the reading
```

---

## 16. Velocity-minima stroke segmentation (pen)

**What:** cuts the pen's continuous motion into individual **ballistic strokes** at the moments the
pen-tip speed dips to a minimum: the natural "joints" of handwriting in motor-control research.
**Why:** per-stroke peak velocity and per-stroke force feed the Dynamics factors (F13, F14).
**Reference:** Schomaker & Teulings (1990); Schomaker (1993): the handwriting motor-model school.

---

## 17. Letter-crop evidence (annotated examples)

**What:** crops the writer's **own** letters from the photo as visual proof on factor cards: the
shortest vs tallest letter (size), the wobbliest line with its fitted baseline drawn in, the widest
word gap shaded, the closest letter pair boxed, and the left-margin dot plot.
**How:** the bounding boxes from step 4 plus the fits from step 8 directly identify each example;
the crop is drawn on a small canvas with the annotation overlaid and embedded as a compact JPEG.

---

## 18. Learning-curve forecast (`forecast.js`)

**What:** projects each factor's score over 8 weeks of practice along an exponential learning curve
(fast early gains, then levelling off) toward a realistic ceiling:

```
projected(start, weeks) = start + (ceiling − start) · (1 − e^(−0.30·weeks))
```

Clearly labelled an estimate that assumes ~10 min practice, 3×/week: never a guarantee.

---

## 19. Expected-text alignment & letter-level checks

**What:** lines up the letters of the **known reference passage** with the detected ink blobs, so
the engine can reason about *specific letters* the way a coach does.
**Why:** coaches don't stop at "spacing is uneven": they say "your r changes shape", "that capital
doesn't belong mid-word", "where are your full stops?". Alignment makes those checks computable
without full handwriting recognition.
**How:** the writer copies a known passage, so expected word *k* of line *i* corresponds to detected
word *k* of line *i*. A word whose ink-piece count equals its expected letter count gets a 1:1
letter map:

```
for each line: pair expected words with detected words in order
word style: pieces ÷ letters ≤ 0.62 → joined (cursive);  ≈ 1.0 → print
if pieces == letters: letter k of the word ↔ ink blob k     # 1:1 map
checks on mapped letters:
    mid-word blob taller than 1.55× x-height where a small letter
    is expected → suspected stray capital
    all repeats of one letter: high width/height spread → "written 3 ways"
punctuation: expected marks counted vs dot-sized ink marks
word audit: piece count vs letter count (offline) or OCR word match (server)
```

Joined words are **excluded** from per-letter checks rather than guessed: conservative by design.
Every finding ships with a crop of the writer's own ink as evidence.

---

## 20. Cross-bar craft: the double-t rule (`tbar_analysis.py`)

A handwriting coach's cursive lesson, measured from ink:

* **Two t's side by side** (bottle, little, butter): the craft is **one
  extended cross bar** across both stems - two separate bars means an
  unnecessary extra pen lift.
* **A t beside a tall letter** ("at least" -> tl): the bar must stay on
  the t stem, not ride over the neighbouring ascender.

**The text says which stems, the ink says how they are crossed.** Each
`tt`, and each t beside a tall small letter, is looked up in the ink: a
word's stems, left to right, are its tall letters, left to right, and only
the pair's two stems are judged. A word whose stems and tall letters
differ in number is left out, and so is a capital (the top of a T is meant
to be long). The text used to choose only the lines, and "the" is on
nearly every line, so an l beside an l was reported as a t
(vahini-web#491).

The line's ink is levelled and its slant taken out first. A **stem** is a
run of columns filled just above the midline, with the two sides of a loop
counted as one. A **bar** is a run of ink along one row, at least half an
x-height wide, that sticks out on both sides of its stem; the top of a
loop leaves one side only.

| Ink pattern | Event | Meaning |
|---|---|---|
| One bar reaches past both t's | `shared` | the craft: one bar, one lift saved |
| Two bars, one per t | `separate` | the coach's tip: an extra lift |
| The t's bar reaches the stem of the letter beside it | `overshoot` | bar riding over the l |
| The t's bar stops short of it | `contained` | clean tl |

**Where it lands.** `tbarProfile` in the analysis output (counts +
flags: `double-t-single-bar`, `double-t-extra-lifts`,
`t-bar-overshoot`), an evidence sentence on **Factor 16 (Pen Lift
Frequency)** - the shared bar is literally a saved pen lift - and, when
overshoots exist, on **Factor 1 (Letter Formation)**. Advisory by
design: the observations inform evidence and coaching copy, they do not
silently change scores until field data validates the thresholds.

## One-page cheat sheet

| # | Algorithm | Question it answers | Feeds |
|---|---|---|---|
| 1 | Grayscale | "How bright is each pixel?" | everything |
| 2 | Otsu | "Ink or paper?" (even light) | everything |
| 3 | Adaptive mean | "Ink or paper?" (shadows) | everything |
| 4 | Connected components | "Where is each letter?" | everything |
| 5 | Quality gate | "Is this blob really a letter?" | all factors |
| 6 | Printed-text detection | "Which lines are printed?" | doc type, scoring scope |
| 7 | Line/word grouping | "Which letters form words & lines?" | spacing, margins |
| 8 | Baseline fit | "What line does the writing sit on?" | F7, F11, zones |
| 9 | x-height & zones | "How big is the letter body?" | F5, F6, all ratios |
| 10 | Shear deslant | "How slanted is each word?" | F17 |
| 11 | Loop topology | "Are round letters closed?" | F3, F1, F19 |
| 12 | Gradient angles | "Which way do strokes point?" | F12 |
| 13 | Doc-type classifier | "What kind of page is this?" | report honesty |
| 14 | Quality gate (photo) | "Can these scores be trusted?" | report honesty |
| 15 | Kalman filter | "What's the true pen signal?" | F13–F16 (pen) |
| 16 | Velocity minima | "Where does each stroke start/end?" | F13–F16 (pen) |
| 17 | Letter crops | "Show me MY letters as proof" | factor cards |
| 18 | Learning curve | "Where is this heading?" | forecast page |
| 19 | Expected-text alignment | "Which letter is which, and is it right?" | letter-level findings |
| 20 | Cross-bar craft | "One bar for a double-t? Bar off the l?" | tbarProfile, F16/F1 evidence |

---

© 2026 Vahini Technologies · vahinitech.com · See `04-algorithms-plain-guide.md` for the factor formulas and scoring bands.

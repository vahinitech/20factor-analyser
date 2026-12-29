# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Printed notebook rules, found and painted out before a page's ink is
measured (vahini-web#483).

A rule under the writing joins every letter that stands on it into one
blob as wide as the page. ink_geometry.py drops such a blob as a border,
and the letters with it.

zone_analysis.find_ruling reads a level ruling off whole pixel rows. A
photo is seldom level, so here each rule is followed across the page:

1. A pixel may be a rule's when it is dark and the paper shows RULE_THICK
   rows above and below it. Where a letter stands on the rule or crosses
   it, the paper does not show and the column says nothing either way.
2. The straight line that most of those pixels share is taken, then the
   next, and so on (_lines). Letters break a rule into pieces, so it is
   looked for across the whole page and not piece by piece. A smooth curve
   goes through each one (_curve), as a page is seldom flat either.
3. It is a rule when its pixels lie on that curve in RULE_COVER of the
   columns that could show it. The feet of a row of letters line up too,
   but they wander by a few pixels, and there is paper between words.
4. A dashed rule covers less, but its dashes come at one even step. The
   page is searched again for lines whose pixels repeat that way (_dashed).
   Writing does not: neat joined letters come nearest.
5. A phone photo of a notebook can show rules twice as thick, bowed where
   the page rises to the spine, and darker than the pen. Those are followed
   along the page (_follow) and count only on a page that has several, at
   even distances (_notebook).
6. The rule's band is painted with the paper's colour, except on pixels
   darker than the rule (the pen's) and where a stroke as pale as the rule
   comes into it (pencil): a letter keeps its ink.
"""

import hashlib
import threading

import numpy as np

from vision import paper_edges

try:
    import cv2
except ImportError:  # pragma: no cover - cv2 ships in core
    cv2 = None

RULE_THICK = 4  # pixels
# Grey levels darker than the paper: usual rules, then faint ones.
RULE_DARK = (25, 16)
PAPER_NEAR = 12  # grey levels: this close to the paper's is still paper
RULE_SPAN = 0.25  # of the page width
# Of the columns that could show it. On the unruled benchmark pages the feet
# of a row of letters reach 0.65 at most (neat joined writing); clear rules on
# the ruled ones start at 0.77. A rule missed leaves the page as it was.
RULE_COVER = 0.75
RUN = 9  # pixels of rule in a row, at least: shorter bits are letters'
# A dashed rule: how much of it is dash, at least, and how well it matches
# itself one step along (1 is a perfect repeat).
DASH_COVER = 0.4
DASH_RUN = 5  # pixels
DASH_MATCH = 0.75
DASH_STEP = 80  # pixels from one dash to the next, at most
DASH_STRETCH = 240  # pixels
DASH_SHARE = 0.6  # of the stretches
DASH_WEAK = 0.4  # match, and share, on a page known to be dashed
DASH_SOME = 0.3
MAX_ANGLE = 6.0  # degrees either way
ANGLE_STEP = 0.25
SAME_PAPER = 1.5  # degrees: a page's rules run nearly the same way
MAX_LINES = 80
PAPER_RULES = 3  # printed lines a page needs, and read beside each line
BESIDE = 0.6  # of a line's width, that a rule must run along
REMEMBERED = 4  # pictures and levels, a thread
PEN_DARKER = 0.25  # than the rule, as a share of the rule's own contrast
ON_CURVE = 2.5  # pixels from the curve, still the rule
NEAR = 6.0  # pixels from the straight line: the rule's curve and width
# A notebook's thick rules (_notebook). Measured on phone photos of single-
# ruled pages: rules 4 to 9 pixels thick, 0.76 or more of what could show.
THICK = 8  # pixels
THICK_FROM = 4  # pixels tall: thinner rules are found and painted above
THICK_SPAN = 0.45  # of the page width
THICK_LEAST = 5  # rules, at even distances
# Of the columns that could show them, the middle one of the page's rules:
# 0.91 or more on ruled pages; rows of neat joined writing reach 0.84.
THICK_COVER = 0.88
THICK_PART = 90  # columns: thickness and darkness change towards the spine
THICK_MORE = 2  # pixels taller than the rule nearby: still the rule
# A round letter's foot on the rule, as shares of the rules' distance.
FOOT_WIDE = 0.5
FOOT_TALL = 0.8
FOOT_UNDER = 0.9  # of the foot's columns have the letter's top above
THICK_EVEN = 0.25  # how far a distance may be from the ones beside it
FOLLOW_BACK = 60  # columns the next step is told from
FOLLOW_STEP = 3  # columns
FOLLOW_LOST = 90  # columns that should show the rule and do not

_LAST = threading.local()


def _shifted(gray, rows):
    """The page moved down by rows (up when negative), paper let in."""
    out = np.full_like(gray, 255)
    if rows > 0:
        out[rows:] = gray[:-rows]
    else:
        out[:rows] = gray[-rows:]
    return out


def _fit(xs, ys, degree):
    """np.polyfit for a line or a parabola, by the normal equations. It is
    run thousands of times a page, and is several times faster."""
    middle = xs.mean()
    half = max(1.0, float(np.ptp(xs)) / 2.0)
    u = (xs - middle) / half
    powers = [np.ones_like(u), u, u * u, u * u * u, u * u * u * u]
    sums = [float(p.sum()) for p in powers[: 2 * degree + 1]]
    size = degree + 1
    left = [[sums[r + c] for c in range(size)] for r in range(size)]
    right = [float(np.dot(powers[r], ys)) for r in range(size)]
    try:
        part = np.linalg.solve(left, right)
    except np.linalg.LinAlgError:  # every pixel in one or two columns
        return np.polyfit(xs, ys, degree)
    if degree == 1:
        c, b = part
        return np.array([b / half, c - b * middle / half])
    c, b, a = part
    a, b = a / half**2, b / half
    return np.array(
        [a, b - 2 * a * middle, c - b * middle + a * middle * middle]
    )


def _curve(xs, ys):
    """The smooth curve through a rule's pixels (a parabola), fitted
    again without the pixels far from it: letters' strokes in the same
    piece must not bend it."""
    keep = np.ones(xs.size, bool)
    fit = _fit(xs, ys, 1)
    for reach, degree in ((6.0, 1), (4.0, 2), (2.0, 2), (1.5, 2)):
        near = np.abs(ys - np.polyval(fit, xs)) <= reach
        if near.sum() < 20:
            break
        keep = near
        fit = _fit(xs[keep], ys[keep], degree)
    return fit


def _repeat(there, shown):
    """(match, step): how well a stretch of a rule matches itself one step
    along, 1 for even dashes and 0 without a step, and that step."""
    size = there.size
    seen = shown.astype(np.float64)
    wave = (there - there[shown].mean()) * seen

    def overlap(values):
        spread = np.fft.rfft(values, 2 * size)
        both = np.fft.irfft(spread * np.conj(spread))
        return both[: min(DASH_STEP, size // 3)]

    match = overlap(wave) / np.maximum(overlap(seen), 1.0)
    if match[0] <= 1e-6:
        return 0.0, 0
    match = match / match[0]
    gaps = np.nonzero(match < 0.0)[0]
    # Past the first dash, where the line no longer matches itself.
    later = match[gaps[0] :] if gaps.size else match[:0]
    if later.size == 0 or later.max() <= 0.0:
        return 0.0, 0
    # Two and three steps along match as well: the first good one counts.
    first = int(np.argmax(later >= 0.9 * later.max()))
    step = first + int(np.argmax(later[first : first + 4]))
    return float(later[step]), int(gaps[0]) + step


def _stretches(there, shown):
    """_repeat for each short stretch along a rule: there marks its pixels,
    shown the columns that could show them. Short, as the step narrows
    across a photo taken at an angle."""
    found = []
    for start in range(0, there.size - DASH_STRETCH + 1, DASH_STRETCH // 2):
        part = slice(start, start + DASH_STRETCH)
        if shown[part].sum() >= 0.4 * DASH_STRETCH:
            found.append(_repeat(there[part], shown[part]))
    return found


def _step(found):
    """The step of a rule that is plainly dashed, or 0: most stretches
    repeat, each at much the same step as the one before."""
    if len(found) < 3:
        return 0
    even = [match >= DASH_MATCH for match, _step in found]
    steady = [
        abs(b - a) <= max(1.0, 0.1 * a)
        for (_m, a), (_n, b) in zip(found, found[1:])
    ]
    if min(np.mean(even), np.mean(steady)) < DASH_SHARE:
        return 0
    return float(np.median([step for _match, step in found]))


def _dashed(rules):
    """Those of the lines (_seen) that are dashed rules. On a page with a
    plainly dashed one, a line whose dashes are partly under writing counts
    on less: some stretches at the same step."""
    found = [_stretches(there, shown) for _c, _f, shown, there in rules]
    steps = [_step(f) for f in found]
    if not any(steps):
        return []
    usual = float(np.median([s for s in steps if s]))
    out = []
    for rule, own, stretches in zip(rules, steps, found):
        near = [
            match >= DASH_WEAK and abs(step - usual) <= 0.2 * usual
            for match, step in stretches
        ]
        if own or (near and np.mean(near) >= DASH_SOME):
            out.append(rule)
    return out


def _lines(thin, most=MAX_LINES, run=RUN, cover=RULE_COVER):
    """(curve, xs) for each straight line that holds enough rule-like
    pixels to be a rule, the fullest first: the curve through them and
    the columns of the pixels on it. The curve is fitted near the line,
    then again along itself, as a bowed rule leaves the line at the
    page's edges."""
    h, w = thin.shape
    runs = cv2.dilate(thin, np.ones((3, 1), np.uint8))
    runs = cv2.morphologyEx(runs, cv2.MORPH_OPEN, np.ones((1, run), np.uint8))
    ys, xs = np.nonzero((runs > 0) & (thin > 0))
    slopes = np.tan(
        np.radians(np.arange(-MAX_ANGLE, MAX_ANGLE + 0.01, ANGLE_STEP))
    )
    reach = int(np.ceil(np.abs(slopes).max() * w)) + 2
    # Each slope's rise at each column, whole pixels, kept above zero.
    shifts = np.rint(-slopes[:, None] * np.arange(w)).astype(int) + reach
    out = []
    while len(out) < most:
        best = (0, 0.0, 0)
        for slope, shift in zip(slopes, shifts):
            votes = np.bincount(ys + shift[xs], minlength=h + 2 * reach)
            votes = np.convolve(votes, np.ones(3), mode="same")
            top = int(np.argmax(votes))
            if votes[top] > best[0]:
                best = (votes[top], slope, top - reach)
        if best[0] < RULE_SPAN * cover * w:
            break
        _count, slope, start = best
        off = np.abs(ys - slope * xs - start)
        used = off <= NEAR
        fit = _curve(xs[used], ys[used])
        last = None
        for _ in range(2):
            on = np.abs(ys - np.polyval(fit, xs)) <= ON_CURVE
            if on.sum() < 20 or (last is not None and (on == last).all()):
                break
            fit = _curve(xs[on], ys[on])
            last = on
        on = np.abs(ys - np.polyval(fit, xs)) <= ON_CURVE
        out.append((fit, xs[on]))
        xs, ys = xs[~(on | used)], ys[~(on | used)]
        if len(out) == 1:
            turn = np.degrees(np.arctan(slopes) - np.arctan(slope))
            alike = np.abs(turn) <= SAME_PAPER
            slopes, shifts = slopes[alike], shifts[alike]
    return out


def _paper(gray, least, k=RULE_THICK):
    """(paper, clear, dark): the paper's level around each pixel, where
    the paper shows k rows above and below it, and where it is
    at least so many levels darker."""
    paper = cv2.dilate(gray, np.ones((2 * k + 1, 15), np.uint8))
    paper = paper.astype(np.int16)
    light = paper - PAPER_NEAR
    clear = (_shifted(gray, k) >= light) & (_shifted(gray, -k) >= light)
    return paper, clear, gray < paper - least


def drift(gray):
    """How far the page's clearest printed line drops below its own left
    end at each column, in whole pixels, or None without one. A page
    turned or bowed in the photo is levelled by moving each column up by
    it. A row of letters' feet can answer for the rule on a page that has
    none: whoever levels the page looks for its rules again."""
    if cv2 is None or min(gray.shape[:2]) < 40:
        return None
    _level, clear, dark = _paper(gray, RULE_DARK[0])
    lines = _lines((dark & clear).astype(np.uint8), 1)
    if not lines or lines[0][1].size == 0:
        return None
    cols = np.arange(gray.shape[1])
    drop = np.polyval(lines[0][0], cols)
    return np.rint(drop - drop[0]).astype(int)


def _seen(line, thin, clear, least):
    """(cols, curve, shown, there) for a line (_lines) that spans enough of
    the page and shows on `least` of the columns that could show it, or
    None: its columns and rows, which columns could show it, which do."""
    fit, on = line
    h, w = thin.shape
    if on.size == 0:
        return None
    cols = np.arange(on.min(), on.max() + 1)
    if cols.size < RULE_SPAN * w:
        return None
    curve = np.polyval(fit, cols)
    rows = [
        np.clip(np.rint(curve + d), 0, h - 1).astype(int) for d in (0, -1, 1)
    ]
    shown = clear[rows[0], cols]
    there = shown & np.any([thin[r, cols] for r in rows], axis=0)
    if shown.sum() < RULE_SPAN * cols.size or (
        there.sum() < least * shown.sum()
    ):
        return None
    return cols, curve, shown, there


def find(gray, levels=RULE_DARK):
    """The page's printed rules as a mask of the pixels to paint, or
    None. Faint rules are looked for only when no darker one is found:
    at that depth the paper's own grain breaks rules up."""
    return _found(gray, levels)[0]


def ruling(arr):
    """The page's printed rules as a Ruling, which tells how the page runs
    beside a line of writing, or None when fewer than PAPER_RULES are
    found. The writing has no part in it, so lines of writing that all sink
    are not taken for a turned photo (web#478)."""
    if cv2 is None:
        return None
    rules = _found(cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY), RULE_DARK)[1]
    if not rules or len(rules) < PAPER_RULES:
        return None
    return Ruling(rules, arr.shape[1])


def page_run(arr):
    """How the page runs in the photo, for measuring line angles against
    it: its printed rules (ruling), else the edges of the sheet
    (paper_edges.find), else None."""
    return ruling(arr) or paper_edges.find(arr)


class Ruling:
    """Where a page's printed rules run in the photo.

    A notebook page bows, so its rules do not share one angle: on two real
    pages they went from 3 degrees sinking at the top to 6 climbing at the
    foot. A line of writing is therefore compared with the rules beside it,
    over the columns it covers."""

    def __init__(self, rules, wide):
        self._rules = rules
        self._wide = wide
        # The rules that cross the page's middle, a row at every column.
        every = np.arange(wide)
        self._full = np.array(
            [
                np.interp(every, cols, rows)
                for cols, rows in rules
                if cols[0] <= wide / 2.0 <= cols[-1]
            ]
        )
        self._usual = float(np.median([_degrees(c, r) for c, r in rules]))

    def beside(self, box):
        """The page's angle beside a line's box (x, y, width, height), in
        degrees, positive sinking to the right. Where no rule runs along
        enough of the line, or those that do disagree, the page's middle
        one."""
        x, y, wide, tall = [float(v) for v in box[:4]]
        near = []
        for cols, rows in self._rules:
            along = (cols >= x) & (cols <= x + wide)
            if along.sum() < max(2.0, BESIDE * wide):
                continue
            off = abs(float(np.median(rows[along])) - (y + tall / 2.0))
            near.append((off, _degrees(cols[along], rows[along])))
        angles = [a for _off, a in sorted(near)[:PAPER_RULES]]
        if not angles:
            return self._usual
        middle = float(np.median(angles))
        agree = sum(abs(a - middle) <= SAME_PAPER for a in angles)
        return middle if agree >= 2 else self._usual

    def drop(self, box):
        """How much lower the page's rules run at the middle of a box than
        at the middle of the page, in pixels: the middle answer of the
        PAPER_RULES nearest rules. Two pieces of one written row, each
        moved up by its own drop, lie at one height on a bowed page."""
        if not len(self._full):
            return 0.0
        x, y, wide, tall = [float(v) for v in box[:4]]
        col = min(self._wide - 1, max(0, int(round(x + wide / 2.0))))
        here = self._full[:, col]
        near = np.argsort(np.abs(here - (y + tall / 2.0)), kind="stable")
        near = near[:PAPER_RULES]
        return float(np.median(here[near] - self._full[near, self._wide // 2]))


def _degrees(cols, rows):
    """The angle of a rule, or of a part of it, from its points."""
    return float(np.degrees(np.arctan(_fit(cols, rows, 1)[0])))


def _found(gray, levels):
    """(mask, rules) for find and ruling, (None, None) without rules."""
    if cv2 is None or min(gray.shape[:2]) < 40:
        return None, None
    for least in levels:
        mask, rules = _once(gray, least)
        if mask is not None:
            return mask, rules
    return None, None


def _once(gray, least):
    """_find, remembered for the last few pictures: the steps of a scan
    each ask about the same page. Kept by the picture's own bytes, so the
    answer is the one a new search gives. Only the mask and where the
    rules run are kept, in this thread's memory."""
    dots = np.ascontiguousarray(gray)
    key = (hashlib.sha256(dots).digest(), gray.shape, least)
    known = _LAST.__dict__.setdefault("masks", {})
    if key not in known:
        mask, rules = _find(gray, least)
        if mask is not None:
            mask.setflags(write=False)
        while len(known) >= REMEMBERED:
            del known[next(iter(known))]
        known[key] = (mask, rules)
    return known[key]


def _follow(thin, clear, xs, fit):
    """The rule's row at each column (cols, rows), followed both ways from
    where the seed's curve holds best. The page may bow: each step is told
    from the last columns that showed the rule. Where writing hides it the
    line is carried on; it ends where the paper shows and the rule does
    not."""
    h, w = thin.shape
    count = np.bincount(xs, minlength=w) > 0
    held = np.convolve(count, np.ones(FOLLOW_BACK), mode="same")
    start = int(np.argmax(held))
    near = [x for x in range(max(0, start - 30), min(w, start + 31), 3)]
    # fit: a curve's numbers, or a path's columns and rows (_between).
    first = (
        np.interp(near, *fit)
        if isinstance(fit, tuple)
        else np.polyval(fit, near)
    )
    seed = list(zip(near, first.tolist()))
    sides = []
    for way in (-FOLLOW_STEP, FOLLOW_STEP):
        seen, path, lost, x = list(seed), [], 0, start
        while 0 <= x < w and lost < FOLLOW_LOST:
            last = seen[-FOLLOW_BACK // FOLLOW_STEP :]
            px = np.array([p[0] for p in last], float)
            py = np.array([p[1] for p in last], float)
            slope, base = _fit(px, py, 1)
            row = slope * x + base
            top = int(round(row)) - 3
            if top < 0 or top + 7 > h:
                break
            rows = np.nonzero(thin[top : top + 7, x])[0]
            if rows.size:
                row = 0.5 * row + 0.5 * (top + float(rows.mean()))
                seen.append((x, row))
                lost = 0
            elif clear[min(h - 1, max(0, int(round(row)))), x]:
                lost += FOLLOW_STEP
            path.append((x, row))
            x += way
        # The columns after the last one that showed the rule are not its.
        end = seen[-1][0]
        sides.append([p for p in path if (p[0] - end) * way <= 0])
    points = sides[0][::-1] + sides[1][1:]
    if len(points) < 2:
        return np.arange(0), np.zeros(0)
    px, py = zip(*points)
    cols = np.arange(px[0], px[-1] + 1)
    return cols, np.interp(cols, px, py)


def _even(rules):
    """The longest run of rules, top to bottom, whose distances change
    little from one to the next: a photo taken at an angle narrows them
    slowly."""
    middle = [float(np.median(rows)) for _c, rows, _s, _t in rules]
    order = np.argsort(middle)
    best, run = [], [order[0]] if len(order) else []
    gap = None
    for one, two in zip(order, order[1:]):
        now = middle[two] - middle[one]
        # A rule that was not found leaves a double distance.
        whole = max(1, int(round(now / gap))) if gap else 1
        if gap is None or (
            whole <= 3 and abs(now / whole - gap) <= THICK_EVEN * gap
        ):
            run.append(two)
        else:
            best = max(best, run, key=len)
            run = [one, two]
            whole = 1
        gap = now / whole
    return [rules[i] for i in max(best, run, key=len)]


def _judged(path, thin, clear, span):
    """(cols, rows, shown, there) for a followed rule (_follow) that spans
    enough of the page and shows where it could, or None."""
    h, w = thin.shape
    cols, rows = path
    if cols.size < span * w:
        return None
    near = [
        np.clip(np.rint(rows + d), 0, h - 1).astype(int) for d in (0, -1, 1)
    ]
    shown = clear[near[0], cols]
    there = shown & np.any([thin[r, cols] for r in near], axis=0)
    if shown.sum() < RULE_SPAN * cols.size or (
        there.sum() < RULE_COVER * shown.sum()
    ):
        return None
    return cols, rows, shown, there


def _add(found, rule):
    """Adds a rule, or keeps the longer of the two when the same one was
    followed from another of its pieces."""
    cols, rows = rule[:2]
    for i, (other, others, _s, _t) in enumerate(found):
        both, mine, its = np.intersect1d(
            cols, other, assume_unique=True, return_indices=True
        )
        if both.size and (
            np.median(np.abs(rows[mine] - others[its])) <= THICK
        ):
            if cols.size > other.size:
                found[i] = rule
            return
    found.append(rule)


def _notebook(gray, least):
    """The thick rules of a single-ruled notebook page, as _seen gives
    them, or none: writing alone does not make THICK_LEAST long lines at
    even distances."""
    _level, clear, dark = _paper(gray, least, THICK)
    thin = dark & clear
    lines = _lines(thin.astype(np.uint8))
    # Following is slow: only on a page where several lines are plain
    # before it.
    plain = [_seen(l, thin, clear, THICK_COVER) for l in lines]
    if sum(rule is not None for rule in plain) < THICK_LEAST:
        return []
    found = []
    for fit, xs in lines:
        if xs.size == 0:
            continue
        path = _follow(thin, clear, xs, fit)
        rule = _judged(path, thin, clear, THICK_SPAN)
        if rule:
            _add(found, rule)
    if len(found) < THICK_LEAST:
        return []
    kept = _even(found)
    if len(kept) < THICK_LEAST:
        return []
    plain = np.median([t.sum() / s.sum() for _c, _r, s, t in kept])
    if plain < THICK_COVER or _height(dark, kept) < THICK_FROM:
        return []
    return _between(kept, thin, clear)


def _height(dark, rules):
    """How many dark pixels tall the page's rules are, the middle one."""
    h = dark.shape[0]
    tall = []
    for cols, rows, _shown, there in rules:
        band = [
            dark[_rows(rows, d, h), cols] for d in range(-THICK, THICK + 1)
        ]
        tall.append(float(np.median(np.sum(band, axis=0)[there])))
    return float(np.median(tall))


def _between(rules, thin, clear):
    """The rules, and those the even distances say are still missing
    between, above and below them: under a full row of writing a rule shows
    too little to be found on its own."""
    h = thin.shape[0]
    middles = [float(np.median(rows)) for _c, rows, _s, _t in rules]
    usual = float(np.median(np.diff(middles)))
    out = list(rules)
    for i, (cols, rows, _s, _t) in enumerate(rules):
        ways = [-1, 1] if i in (0, len(rules) - 1) else [1]
        for way in ways:
            beside = i + way
            step = usual
            if 0 <= beside < len(rules):
                far = abs(middles[beside] - middles[i])
                if far < 1.5 * usual:
                    continue
                step = far / round(far / usual)
            for guess in range(-THICK, THICK + 1, 2):
                line = rows + way * step + guess
                if line.min() < 0 or line.max() > h - 1:
                    continue
                on = thin[np.rint(line).astype(int), cols]
                if on.sum() < 0.15 * cols.size:
                    continue
                path = _follow(thin, clear, cols[on], (cols, line))
                rule = _judged(path, thin, clear, THICK_SPAN)
                if rule:
                    _add(out, rule)
                    break
    return out


def _find(gray, least):
    """(mask, [(cols, rows)]): the pixels to paint and where the rules run,
    for rules at least so many grey levels darker than the paper."""
    _level, clear, dark = _paper(gray, least)
    thin = dark & clear
    dots = thin.astype(np.uint8)
    solid = [_seen(l, thin, clear, RULE_COVER) for l in _lines(dots)]
    broken = [
        _seen(l, thin, clear, DASH_COVER)
        for l in _lines(dots, run=DASH_RUN, cover=DASH_COVER)
    ]
    rules = [r for r in solid if r] + _dashed([r for r in broken if r])
    mask = np.zeros(gray.shape[:2], bool)
    _paint(mask, gray, least, rules)
    thick = _notebook(gray, least)
    _paint_thick(mask, gray, least, thick)
    if not mask.any():
        return None, None
    return mask, [(cols, rows) for cols, rows, _s, _t in rules + thick]


def _rows(curve, offset, h):
    return np.clip(np.rint(curve + offset), 0, h - 1).astype(int)


def _paint(mask, gray, least, rules):
    """Marks in mask the pixels of these rules, without the pen's."""
    k = RULE_THICK
    h = gray.shape[0]
    paper, clear, dark = _paper(gray, least)
    thin = dark & clear
    for cols, curve, _shown, there in rules:
        deep = np.sum(
            [thin[_rows(curve, d, h), cols] for d in range(-k, k + 1)], axis=0
        )
        half = float(np.median(deep[there])) / 2.0
        # The pen is darker than the print, so its ink is kept by colour,
        # along a letter's foot too. Pencil can be as pale as the rule:
        # where such a stroke comes in, the whole column is kept.
        middle = _rows(curve, 0, h)
        level = float(np.median(gray[middle, cols][there]))
        around = float(np.median(paper[middle, cols][there]))
        pen = level - PEN_DARKER * (around - level)
        pencil = np.zeros(cols.size, bool)
        for d in (half + 2.0, half + 3.0):
            for rows in (_rows(curve, -d, h), _rows(curve, d, h)):
                pencil |= dark[rows, cols] & (gray[rows, cols] >= pen)
        for d in np.arange(-half - 1.0, half + 1.5, 0.5):
            rows = _rows(curve, d, h)
            paint = ~pencil & (gray[rows, cols] >= pen)
            mask[rows[paint], cols[paint]] = True


def _feet(dark, cols, curve, bare, thick, far):
    """The bare columns that are the foot of a round letter standing on the
    rule: a short stretch with the letter's sides left and right of it and
    its top above. far: the distance between two rules."""
    h = dark.shape[0]
    out = np.zeros(cols.size, bool)
    low, high = int(thick / 2 + 4), int(FOOT_TALL * far)
    if high <= low:
        return out
    above = np.any(
        [dark[_rows(curve, -d, h), cols] for d in range(low, high)], axis=0
    )
    edges = np.flatnonzero(np.diff(np.r_[0, bare.astype(np.int8), 0]))
    for start, end in zip(edges[::2], edges[1::2]):
        inside = 0 < start and end < cols.size
        if inside and end - start <= FOOT_WIDE * far:
            out[start:end] = above[start:end].mean() >= FOOT_UNDER
    return out


def _paint_thick(mask, gray, least, rules):
    """_paint for a notebook's thick rules, which may be darker than a
    ballpoint, so colour does not tell the two apart: height does. In a
    column where the dark band around the rule is no taller than the rule
    is nearby, the band is the rule. Where a letter stands on it or crosses
    it, the band is taller and the column is kept."""
    h = gray.shape[0]
    _level, _clear, dark = _paper(gray, least, THICK)
    reach = 2 * THICK
    middles = sorted(float(np.median(r[1])) for r in rules)
    far = float(np.median(np.diff(middles))) if len(rules) > 1 else 0.0
    for cols, curve, _shown, there in rules:
        around = np.array(
            [dark[_rows(curve, d, h), cols] for d in range(-reach, reach + 1)]
        )
        # The dark pixels joined to the rule's middle, up and down.
        middle = around[reach - 1 : reach + 2].any(axis=0)
        up = np.cumprod(around[: reach - 1][::-1], axis=0).sum(axis=0)
        down = np.cumprod(around[reach + 2 :], axis=0).sum(axis=0)
        tall = up + down
        usual = float(np.median(tall[there]))
        for start in range(0, cols.size, THICK_PART):
            part = slice(start, start + THICK_PART)
            shows = there[part]
            here = usual
            if shows.sum() >= THICK_PART // 6:
                here = float(np.median(tall[part][shows]))
            bare = middle[part] & (tall[part] <= here + THICK_MORE)
            bare &= ~_feet(dark, cols[part], curve[part], bare, here, far)
            for d in range(-reach, reach + 1):
                inside = bare & (d >= -up[part] - 2) & (d <= down[part] + 2)
                rows = _rows(curve[part], d, h)
                mask[rows[inside], cols[part][inside]] = True


def without(arr, levels=RULE_DARK):
    """The page with its printed rules painted over in the colour of the
    paper around them; the same array when it has none."""
    if cv2 is None:
        return arr
    mask = find(cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY), levels)
    if mask is None:
        return arr
    k = THICK
    paper = cv2.dilate(arr, np.ones((2 * k + 1, 15), np.uint8))
    out = arr.copy()
    out[mask] = paper[mask]
    return out

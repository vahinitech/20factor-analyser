# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Computer-vision algorithms for the recognition server.

Everything here operates on raw pixels: decoding an upload (image or PDF)
to a numpy array, cropping and JPEG-encoding evidence previews, and the
layout/document-context signals shown in the "context-aware" report
section. Nothing in this module knows about OCR engines or the 20-factor
scoring model; it only turns bytes into arrays and arrays into previews.
"""

import math
import io
import re
import base64

import numpy as np
from PIL import Image, ImageOps, ImageDraw

from reading import detector
import languages
from vision import faint_ink, page_rules
from server import perf
from vision.geometry import (
    clamp_box,
    line_band,
    resize,
)

try:
    import cv2
except Exception:  # pragma: no cover - cv2 optional
    cv2 = None

# What counts as a letter, and the letters and digits written with a
# closed loop: the language pack (backend/languages, #206).
_PACK = languages.language()
_LETTER_RE = re.compile(_PACK.char_class("letter"))
_LOOP_SHAPE_RE = re.compile(_PACK.char_class("loop_shapes"))


# --------------------------------------------------------------------------- #
# Decoding an upload (image or PDF) to a working array
# --------------------------------------------------------------------------- #
MAX_DECODE_PIXELS = 24_000_000
MAX_PDF_PAGES = 100
# The only image formats this server decodes. The analyser page and the
# Android app send JPEG (the page sends PNG only where a canvas cannot make
# JPEG); WebP is allowed for direct API callers. Pillow can open about forty
# formats, each with its own decoder, and every one reachable from the public
# /ocr endpoint was attack surface we never use. Anything else is a 422
# before a decoder runs. PDFs take their own path (pypdfium2, page 1).
IMAGE_FORMATS = ("JPEG", "PNG", "WEBP")


class UploadLimitError(ValueError):
    """An upload exceeds the bounded decode budget."""


def _check_dimensions(width, height):
    if (
        not math.isfinite(width * height)
        or min(width, height) <= 0
        or width * height > MAX_DECODE_PIXELS
    ):
        raise UploadLimitError("Decoded page exceeds 24 million pixels")


def _pdf_first_page(raw: bytes) -> Image.Image:
    """Render ONLY the first page of a PDF to an image. Multi-page PDFs are
    intentionally restricted to page 1 (the analyser scores a single
    handwriting page); the rest are ignored."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(raw)
    try:
        if not 1 <= len(pdf) <= MAX_PDF_PAGES:
            raise UploadLimitError("PDF must contain 1 to 100 pages")
        page = pdf[0]
        width, height = page.get_size()
        _check_dimensions(
            math.ceil(width * 150 / 72), math.ceil(height * 150 / 72)
        )
        # ~150 DPI (scale = 150/72) is plenty for handwriting OCR.
        bitmap = page.render(scale=150.0 / 72.0)
        return bitmap.to_pil().convert("RGB")
    finally:
        pdf.close()


# A clockwise turn in degrees as Pillow's transpose (which turns
# anticlockwise): page_turn.py says how far a page lies from upright.
_TURNS = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}


def decode_image(raw: bytes, turn: int = 0) -> Image.Image:
    """Decode an upload to an RGB PIL image. Accepts normal images and PDFs;
    for a PDF only the first page is used. turn: degrees clockwise to turn
    the page after its EXIF rotation (page_turn.py), so every decode of
    one scan, the working copy and the full-size crops alike, is upright."""
    if raw[:4] == b"%PDF":
        image = _pdf_first_page(raw)
    else:
        with Image.open(io.BytesIO(raw), formats=IMAGE_FORMATS) as opened:
            _check_dimensions(*opened.size)
            image = ImageOps.exif_transpose(opened).convert("RGB")
    if turn in _TURNS:
        image = image.transpose(_TURNS[turn])
    return image


# EXIF orientations that turn the picture a quarter turn, so the shown
# width and height swap (ImageOps.exif_transpose applies the same).
_QUARTER_TURNS = (5, 6, 7, 8)


def photo_size(raw: bytes, turn: int = 0):
    """Width and height of the upload as a viewer shows it: after its EXIF
    rotation and the analyser's own turn (page_turn.py), before its
    downscale; a PDF's first page as rendered at 150 dpi. Reads the
    header only. None when it cannot."""
    size = _shown_size(raw)
    if size and turn in (90, 270):
        return size[1], size[0]
    return size


def _shown_size(raw: bytes):
    try:
        if raw[:4] == b"%PDF":
            import pypdfium2 as pdfium

            pdf = pdfium.PdfDocument(raw)
            try:
                width, height = pdf[0].get_size()
            finally:
                pdf.close()
            return (
                max(1, round(width * 150 / 72)),
                max(1, round(height * 150 / 72)),
            )
        with Image.open(io.BytesIO(raw), formats=IMAGE_FORMATS) as image:
            width, height = image.size
            if image.getexif().get(0x0112) in _QUARTER_TURNS:
                width, height = height, width
            return width, height
    except Exception:  # pylint: disable=broad-except
        return None


def to_numpy(raw: bytes, max_side: int = 2200, turn: int = 0) -> np.ndarray:
    """Decode an upload and downscale it so its longest side is at most
    `max_side` (the caller passes the server's configured limit). The
    turn comes before the downscale, so a turned photo gives exactly the
    pixels its upright copy would. Pencil and faint pen are made darker
    here (faint_ink.py), so every step reads and measures the same page."""
    with perf.stage("decode", bytes=len(raw)) as step:
        img = decode_image(raw, turn)
        w, h = img.size
        step.size(pixels=w * h)
        m = max(w, h)
        if m > max_side:
            scale = max_side / float(m)
            img = resize(
                img,
                (max(1, int(w * scale)), max(1, int(h * scale))),
                Image.Resampling.LANCZOS,
            )
        arr = faint_ink.deepened(np.array(img))
        step.size(working_pixels=arr.shape[0] * arr.shape[1])
    return arr


# --------------------------------------------------------------------------- #
# Crops and JPEG previews (evidence images shown on the report)
# --------------------------------------------------------------------------- #
def _to_data_url(rgb_arr: np.ndarray, quality: int = 82) -> str:
    img = Image.fromarray(rgb_arr.astype(np.uint8), mode="RGB")
    buf = io.BytesIO()
    img.save(
        buf,
        format="JPEG",
        quality=int(max(35, min(95, quality))),
        optimize=True,
    )
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _crop_rgb(arr: np.ndarray, box):
    x, y, w, h = box
    box_px = clamp_box(x, y, w, h, arr.shape[1], arr.shape[0])
    if box_px is None:
        return None
    x0, y0, x1, y1 = box_px
    return arr[y0:y1, x0:x1]


def _build_region_previews(arr: np.ndarray, lines, max_regions: int = 8):
    if not lines:
        return []

    # Rank by region AREA, not OCR score. Ranking by score surfaced the most
    # confident (i.e. most printed-like) lines first, so any residual printed
    # leak became the evidence crop for every factor. Larger handwriting regions
    # are the more representative evidence; printed lines are already excluded.
    def _area(l):
        b = l.get("box") or [0, 0, 0, 0]
        return float(max(0.0, b[2] if len(b) >= 3 else 0.0)) * float(
            max(0.0, b[3] if len(b) >= 4 else 0.0)
        )

    ranked = sorted(lines, key=_area, reverse=True)
    out = []
    for idx, l in enumerate(ranked[:max_regions]):
        box = l.get("box") or [0, 0, 0, 0]
        crop = _crop_rgb(arr, box)
        if crop is None or crop.size == 0:
            continue
        out.append(
            {
                "id": f"line_{idx+1}",
                "type": "line",
                "text": l.get("text", ""),
                "score": float(l.get("score", 0.0)),
                "bbox": [
                    float(box[0]),
                    float(box[1]),
                    float(box[2]),
                    float(box[3]),
                ],
                "preview": _to_data_url(crop, quality=90),
            }
        )
    return out


def fallback_line_regions(arr: np.ndarray, max_lines: int = 40):
    """OCR-free text-line detection, used when NO OCR engine could run
    (model weights unavailable/offline, engine init failure, missing
    backend). The 20 factors are measured from the geometry of the writing
    — not from reading the words — so a scan must still yield line regions
    (with empty text) instead of failing outright. Returns lines in the
    same shape the OCR backends produce."""
    h, w = arr.shape[:2]
    if h < 8 or w < 8:
        return []

    boxes = []
    if cv2 is not None:
        # An empty ruled page has no lines of writing.
        plain = page_rules.without(arr)
        gray = cv2.cvtColor(plain, cv2.COLOR_RGB2GRAY)
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        ink = cv2.adaptiveThreshold(
            blur,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY_INV,
            31,
            9,
        )
        # Merge letters/words into line blobs: strong horizontal dilation.
        kx = max(12, w // 40)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kx, 3))
        blob = cv2.dilate(ink, kernel, iterations=1)
        n_labels, _, stats, _ = cv2.connectedComponentsWithStats(
            blob, connectivity=8
        )
        for i in range(1, n_labels):
            x = float(stats[i, cv2.CC_STAT_LEFT])
            y = float(stats[i, cv2.CC_STAT_TOP])
            bw = float(stats[i, cv2.CC_STAT_WIDTH])
            bh = float(stats[i, cv2.CC_STAT_HEIGHT])
            area = float(stats[i, cv2.CC_STAT_AREA])
            # Keep line-shaped regions; drop specks and page-scale blobs.
            if bw < w * 0.03 or bh < 6 or area < 40:
                continue
            if bh > h * 0.5 or (bw > w * 0.98 and bh > h * 0.25):
                continue
            boxes.append([x, y, bw, bh])
    else:
        # No OpenCV: luminance threshold + row-projection line segmentation.
        gray = np.dot(arr[..., :3], [0.299, 0.587, 0.114]).astype(np.float32)
        ink = gray < float(np.mean(gray) - 15.0)
        row_frac = ink.mean(axis=1)
        thr = max(0.004, float(np.percentile(row_frac, 75)) * 0.5)
        y0 = None
        for y in range(h + 1):
            on = y < h and row_frac[y] > thr
            if on and y0 is None:
                y0 = y
            elif not on and y0 is not None:
                if y - y0 >= 6:
                    cols = np.where(ink[y0:y].any(axis=0))[0]
                    if cols.size >= 2:
                        boxes.append(
                            [
                                float(cols[0]),
                                float(y0),
                                float(cols[-1] - cols[0] + 1),
                                float(y - y0),
                            ]
                        )
                y0 = None

    boxes.sort(key=lambda b: (b[1], b[0]))
    out = []
    for x, y, bw, bh in boxes[:max_lines]:
        poly = [[x, y], [x + bw, y], [x + bw, y + bh], [x, y + bh]]
        out.append(
            {
                "text": "",
                "poly": poly,
                "box": [x, y, bw, bh],
                "score": 0.0,
                "lang": languages.DEFAULT_LANG,
                "printed_hint": False,
                "cv_fallback": True,
            }
        )
    return out


def _accepted_lines(arr, regions, lines):
    """Handwriting lines with valid boxes clamped to the image, sorted top
    to bottom and numbered line_1, line_2, ... (the numbering evidence,
    places and measurements share). The number is also written back onto
    the caller's line so classification can name the same region."""
    height, width = arr.shape[:2]
    source = (
        lines
        if lines is not None
        else [{**r, "box": r.get("bbox")} for r in regions]
    )
    accepted = []
    for item in source:
        box = item.get("box")
        if item.get("printed_hint") or not box or len(box) != 4:
            continue
        if not all(np.isfinite(float(v)) for v in box):
            continue
        bounds = clamp_box(*box, width, height)
        if bounds is None:
            continue
        x0, y0, x1, y1 = bounds
        accepted.append(
            {
                **item,
                "box": [x0, y0, x1 - x0, y1 - y0],
                "_source": item,
            }
        )
    accepted.sort(key=lambda l: (l["box"][1], l["box"][0]))
    for i, item in enumerate(accepted):
        item["evidence_id"] = f"line_{i+1}"
        # Also stamp the caller's line so classification can name the
        # same region; a plain dict copy would otherwise lose the link.
        source = item.pop("_source")
        if isinstance(source, dict):
            source["evidence_id"] = item["evidence_id"]

    return accepted


def _factor_region_map(arr: np.ndarray, regions, lines=None, page=None):
    """Locate score inputs in the full handwriting set, never the preview cap.

    Boxes use processed-image pixels, the same space as hand_lines/proc_w/h.
    A context crop is not proof of a local defect. In particular, OCR proxies
    and composite scores cannot identify an exact faulty character.
    page is the photo without its printed lines, where the ink is
    measured; the crops are cut from arr, the photo itself.
    """
    page = arr if page is None else page
    # Reuse the scorer's camera-tilt correction so evidence selection
    # follows the measurements that produced the report.
    from vision import letter_geometry, marked_places
    from scoring_parts import margin

    height, width = arr.shape[:2]
    accepted = _accepted_lines(arr, regions, lines)

    # Only accepted handwriting rectangles reach page-wide context or
    # multi-region crops. Printed headers between regions remain white.
    masked = np.full_like(arr, 255)
    for item in accepted:
        x, y, w, h = item["box"]
        masked[y : y + h, x : x + w] = arr[y : y + h, x : x + w]

    def unavailable(reason):
        return {
            "url": "",
            "caption": reason,
            "status": "unavailable",
            "bbox": None,
            "region_ids": [],
            "location_url": "",
            "coordinate_space": "processed-image",
            "source_size": [width, height],
            "selection_method": "unavailable",
        }

    if not accepted:
        return {
            str(n): unavailable("No handwriting region available.")
            for n in range(1, 21)
        }

    encoded = {}
    locators = {}

    def evidence(items, method, caption, status="context", page=False):
        boxes = [item["box"] for item in items]
        x = min(b[0] for b in boxes)
        y = min(b[1] for b in boxes)
        right = max(b[0] + b[2] for b in boxes)
        bottom = max(b[1] + b[3] for b in boxes)
        bbox = [x, y, right - x, bottom - y]
        crop_box = [0, 0, width, height] if page else bbox
        key = tuple(crop_box)
        if key not in encoded:
            encoded[key] = _to_data_url(
                _crop_rgb(masked, crop_box), quality=90
            )
        ids = [item["evidence_id"] for item in items]
        locator_key = tuple(ids)
        if locator_key not in locators:
            # A small page map preserves each region's position without
            # exposing the rejected printed content surrounding the writing.
            preview = Image.fromarray(masked)
            preview.thumbnail((180, 180), Image.Resampling.LANCZOS)
            draw = ImageDraw.Draw(preview)
            sx, sy = preview.width / width, preview.height / height
            for bx, by, bw, bh in boxes:
                draw.rectangle(
                    [bx * sx, by * sy, (bx + bw - 1) * sx, (by + bh - 1) * sy],
                    outline=(210, 85, 25),
                    width=2,
                )
            locators[locator_key] = _to_data_url(np.array(preview), quality=90)
        location = (
            ", ".join(
                f"region {item['evidence_id'].split('_')[1]}" for item in items
            )
            if len(items) <= 2
            else f"{len(items)} handwriting regions"
        )
        return {
            "url": encoded[key],
            "caption": f"{location}: {caption}",
            "status": status,
            "bbox": crop_box,
            "region_ids": ids,
            "location_url": locators[locator_key],
            "coordinate_space": "processed-image",
            "source_size": [width, height],
            "selection_method": method,
        }

    def outlier(values, items=None):
        items = accepted if items is None else items
        center = float(np.median(values))
        return items[
            max(range(len(values)), key=lambda i: abs(values[i] - center))
        ]

    heights = [item["box"][3] for item in accepted]
    low_confidence = min(accepted, key=lambda l: float(l.get("score", 0) or 0))
    char_widths = [
        item["box"][2]
        / max(1, len(re.sub(r"\s+", "", str(item.get("text") or ""))))
        for item in accepted
    ]
    char_outlier = outlier(char_widths)
    height_outlier = outlier(heights)
    loop_context = max(
        accepted,
        key=lambda l: len(_LOOP_SHAPE_RE.findall(str(l.get("text") or ""))),
    )
    out = {
        "1": evidence(
            [low_confidence],
            "ocr-confidence-context",
            "OCR-confidence context; letter-shape fault not localized.",
        ),
        "3": evidence(
            [loop_context],
            "loop-text-context",
            "Loop-letter text context; open loop not localized.",
        ),
        "5": evidence(
            [height_outlier],
            "height-deviation",
            "Region height differs most from the page median.",
            "measurement",
        ),
        "6": evidence(
            [max(accepted, key=lambda l: l["box"][3])],
            "zone-context",
            "Tall-region zone context; individual zone fault not localized.",
        ),
        "9": evidence(
            [char_outlier],
            "character-width-proxy-context",
            "Character-width proxy context; individual letter gap not localized.",
        ),
        "18": evidence(
            accepted,
            "aggregate-context",
            "Handwriting-only context for a composite score.",
            page=True,
        ),
        "19": evidence(
            [low_confidence],
            "ocr-confidence-context",
            "OCR-confidence context; confused character not localized.",
        ),
        "20": evidence(
            accepted,
            "aggregate-context",
            "Handwriting-only context for a composite score.",
            page=True,
        ),
    }
    # Baseline Alignment (7) scores line angles against the page,
    # so on a turned photo the line that stands out is not the steepest
    # one. A long level line must never displace a shorter tilted line
    # merely because its crop is wider. Only the lines the score counts: a
    # short outline is left out.
    paper = page_rules.page_run(arr)
    angled = marked_places.angles_on_page(accepted, paper)
    geo = letter_geometry.measure_page(page, accepted)
    # The line that waves most (11), and the one whose upright strokes
    # lean furthest from the other lines' (12, 17).
    waves = [
        (item, g["wave"])
        for item, g in zip(accepted, geo)
        if g and g.get("wave") is not None
    ]
    leans = [
        (item, lean)
        for item, lean in zip(accepted, letter_geometry.line_leans(geo))
        if lean is not None
    ]
    usual = float(np.median([lean for _, lean in leans])) if leans else 0.0
    apart = [(item, abs(lean - usual)) for item, lean in leans]
    for n, found, method, caption in (
        (
            "7",
            angled,
            "absolute-line-angle",
            "Line angle furthest from the page's own tilt.",
        ),
        (
            "11",
            waves,
            "line-wave",
            "Line that wanders furthest off its own baseline.",
        ),
        (
            "12",
            apart,
            "line-lean-deviation",
            "Line whose upright strokes lean furthest from the other lines'.",
        ),
        (
            "17",
            apart,
            "line-lean-deviation",
            "Line whose upright strokes lean furthest from the other lines'.",
        ),
    ):
        out[n] = (
            evidence(
                [max(found, key=lambda p: p[1])[0]],
                method,
                caption,
                "measurement",
            )
            if found
            else evidence(
                accepted,
                "line-context",
                "No line could be measured; fault not localized.",
                page=True,
            )
        )

    # The rows' starts the score counts: a piece left over to the right of
    # a line, a title or a paragraph's first line is not a margin.
    begins = margin.measure(page, accepted)
    rows = [
        (x, l)
        for x, l, counted in zip(
            begins["lefts"], begins["starts"], begins["counted"]
        )
        if counted
    ]
    out["10"] = evidence(
        [outlier([x for x, _ in rows], [l for _, l in rows])],
        "detilted-left-deviation",
        "Left edge differs most from the corrected page median.",
        "measurement",
    )

    places = marked_places.free_skill_places(page, accepted, geo, paper)
    # The gaps the scorer counts are inside lines (scoring.py), so the
    # crop is the line holding the gap that stands out most.
    ink_gaps = [p for p in places.get("8", []) if p["role"] == "look"]
    if ink_gaps:
        line = next(
            l for l in accepted if l["evidence_id"] == ink_gaps[0]["region_id"]
        )
        out["8"] = evidence(
            [line],
            "ink-word-gap-deviation",
            "Word gap differs most from the page median.",
            "measurement",
        )
    else:
        out["8"] = evidence(
            accepted,
            "spacing-context",
            "No word gap stands out; fault not localized.",
            page=True,
        )
    for n, found in places.items():
        out[n]["places"] = found
    # Stroke order (2), smoothness (4) and the Dynamics (13 to 16) are
    # measured by the sensor pen, not from a photo (scoring._PEN_ONLY).
    for n in (2, 4, 13, 14, 15, 16):
        out[str(n)] = unavailable(
            "Requires sensor-pen data; no photo location can show this measurement."
        )
    return {str(n): out[str(n)] for n in range(1, 21)}


# --------------------------------------------------------------------------- #
# Layout signals + the "context-aware" document-type inference
# --------------------------------------------------------------------------- #
def _layout_features(arr: np.ndarray):
    h, w = arr.shape[:2]
    if h <= 1 or w <= 1:
        return {
            "line_density": 0.0,
            "block_density": 0.0,
            "layout_complexity": 0.0,
            "cc_count": 0,
        }

    if cv2 is None:
        # Fallback without OpenCV: use simple luminance threshold.
        gray = np.dot(arr[..., :3], [0.299, 0.587, 0.114]).astype(np.float32)
        thr = float(np.mean(gray) - 15.0)
        ink = (gray < thr).astype(np.uint8)
        row_frac = ink.mean(axis=1)
        line_density = float(
            np.mean(row_frac > max(0.01, np.percentile(row_frac, 70)))
        )
        block_density = float(np.mean(ink))
        return {
            "line_density": line_density,
            "block_density": block_density,
            "layout_complexity": float(
                min(1.0, (line_density * 0.65 + block_density * 1.4))
            ),
            "cc_count": int(max(1, line_density * h * 0.6)),
        }

    bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    thr = cv2.adaptiveThreshold(
        blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 9
    )

    row_frac = (thr > 0).mean(axis=1)
    line_density = float(
        np.mean(row_frac > max(0.01, np.percentile(row_frac, 70)))
    )
    block_density = float(np.mean(thr > 0))

    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(
        thr, connectivity=8
    )
    areas = (
        stats[1:, cv2.CC_STAT_AREA]
        if num_labels > 1
        else np.array([], dtype=np.int32)
    )
    valid = areas[(areas >= 12) & (areas <= max(18, int(h * w * 0.04)))]
    cc_count = int(valid.size)

    complexity = float(
        min(
            1.0,
            (0.45 * line_density)
            + (1.15 * block_density)
            + (0.00045 * cc_count),
        )
    )

    return {
        "line_density": line_density,
        "block_density": block_density,
        "layout_complexity": complexity,
        "cc_count": cc_count,
    }


# --------------------------------------------------------------------------- #
# Writing style: print / semi-cursive / cursive (descriptive, never scored)
# --------------------------------------------------------------------------- #
# Deliberately not a graded factor: no curriculum treats cursive as more
# "correct" than print (many schools teach print-first and rarely touch
# cursive), so this is shown as context only, the same way document_type is,
# never as a target a page can fall short of. See docs/04-algorithms-plain-guide.md.
_STYLE_MIN_LETTERS = 12  # below this much Latin-letter evidence, say nothing
_STYLE_CURSIVE_MAX = 0.45
_STYLE_PRINT_MIN = 0.75


def _line_ink_components(arr, box):
    """Connected ink blobs inside one detected line's box, left to right,
    as (x, y, w, h) boxes in full-image coordinates. A word where every
    letter is joined by connecting strokes collapses toward one blob per
    word; a word in disconnected print stays close to one blob per letter
    (or a little over, from a dotted i or crossed t). No merging dilation
    is applied here, unlike fallback_line_regions: that function MERGES
    letters into line blobs on purpose, which would destroy the very
    connectivity signal this one depends on. Returns None when the crop
    is too small to say anything reliable (see the height guard below),
    rather than a wrong guess."""
    if cv2 is None:
        return None
    bounds = clamp_box(*box, arr.shape[1], arr.shape[0])
    if bounds is None:
        return None
    x0, y0, x1, y1 = bounds
    crop = arr[y0:y1, x0:x1]
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    h, w = gray.shape[:2]
    # Below this, individual letter strokes are only a few pixels wide, so
    # any fixed-size threshold window merges neighbouring print letters
    # into one blob and reads as falsely "joined".
    if h < 16 or w < 6:
        return None
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    # Threshold window scales with the line's own height instead of a
    # fixed pixel count, so this behaves the same whether the source photo
    # was scaled to 800px or 2200px wide, or the line is short or tall.
    block = max(9, int(round(h * 0.6)) | 1)
    ink = cv2.adaptiveThreshold(
        blur,
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        block,
        9,
    )
    n_labels, _, stats, _ = cv2.connectedComponentsWithStats(
        ink, connectivity=8
    )
    min_area = max(2.0, (h * w) * 0.0006)
    ox, oy = float(x0), float(y0)
    comps = []
    for i in range(1, n_labels):
        if float(stats[i, cv2.CC_STAT_AREA]) < min_area:
            continue
        comps.append(
            (
                ox + float(stats[i, cv2.CC_STAT_LEFT]),
                oy + float(stats[i, cv2.CC_STAT_TOP]),
                float(stats[i, cv2.CC_STAT_WIDTH]),
                float(stats[i, cv2.CC_STAT_HEIGHT]),
            )
        )
    comps.sort(key=lambda c: c[0])
    return comps


# A line box reaches into its neighbours: the tails of the line above
# and the loops of the line below cross its top and bottom. Word gaps
# count only the blobs whose middle lies between OWN_TOP and OWN_BOTTOM
# of the box's height; a tail from the next line counted as a word made
# the gaps of one line in a closely written page look uneven.
OWN_TOP = 0.20
OWN_BOTTOM = 0.85
# On a climbing or sinking line the box grows past the writing: at 4
# degrees the words at its ends stand outside those shares and the next
# line's words inside them. From SLOPED_BOX times the outline's height the
# blobs are placed in the outline where they stand (vahini-web#486).
# Below it the box stays: a level line's outline may tip by a degree or
# two of its own. The outline sits closer to the letters than the box, so
# a hanging j or x, a blob at least LETTER_TALL of its height, may reach
# further out than a speck, which is the top of a letter below.
SLOPED_BOX = 1.6
LETTER_TALL = 0.4
OUTLINE_LETTER = (0.10, 0.95)
OUTLINE_SPECK = (0.15, 0.85)


def _own_ink_components(arr, line):
    """The ink blobs of the line itself, without the tails and loops of
    its neighbours: those whose middle lies inside the line's band."""
    box = line.get("box") or [0, 0, 0, 0]
    comps = _line_ink_components(arr, box)
    if not comps:
        return comps
    x, y, w, h = [float(v) for v in box[:4]]
    top, bottom = line_band(line, x + w / 2.0)
    if h < SLOPED_BOX * (bottom - top):
        return [
            c
            for c in comps
            if y + OWN_TOP * h <= c[1] + c[3] / 2.0 <= y + OWN_BOTTOM * h
        ]
    own = []
    for c in comps:
        top, bottom = line_band(line, c[0] + c[2] / 2.0)
        height = max(1.0, bottom - top)
        tall = c[3] >= LETTER_TALL * height
        low, high = OUTLINE_LETTER if tall else OUTLINE_SPECK
        if low <= (c[1] + c[3] / 2.0 - top) / height <= high:
            own.append(c)
    return own


def line_starts(arr, lines):
    """The lines that start a written row, for the left margin: not a
    line with another line wholly to its left on its row
    (detector.line_starts), and not one with ink to its left on its row,
    where the reader read nothing (only "day" was read on one UJI row,
    and its left edge scored Margin Discipline 0)."""
    starts = detector.line_starts(lines)
    if len(starts) < 2:
        return starts
    margin = min(float(l["box"][0]) for l in starts)
    out = []
    for l in starts:
        x, y, _w, h = [float(v) for v in l["box"][:4]]
        before = [
            margin,
            y + OWN_TOP * h,
            x - margin,
            (OWN_BOTTOM - OWN_TOP) * h,
        ]
        comps = _line_ink_components(arr, before) if x - margin > h else None
        ink = sum(c[2] for c in comps or [])
        if ink < h:
            out.append(l)
    return out or starts


# On a line where the ink shows fewer gaps than the text has word breaks
# (a tail reaching under the next word, two words joined), the gaps left are
# a mix of word gaps and pen lifts. Kept are those this wide, in small
# letters: on the joined reference pages the word gaps of such lines were
# 0.5 to 1.8 and the pen lifts mostly under 0.3, and wider than 3 were
# places where the ink of a word was lost (#388).
PARTIAL_GAP = (0.5, 3.0)


def line_word_gaps(arr, line, unit=None):
    """Word-to-word gaps in one OCR line, in pixels, measured from ink.

    PP-OCR returns one box per line, so gaps between OCR boxes do not
    exist on most pages. Ink blobs are merged where they overlap
    horizontally (a dotted i, a crossed t), and the widest
    (recognised word count - 1) gaps are taken as the word breaks, the
    same split find_ambiguous_word_gaps uses. Returns None when the
    line cannot be measured. unit: as in line_word_breaks."""
    text = str(line.get("text", "") or "")
    n_words = len([w for w in re.split(r"\s+", text.strip()) if w])
    if n_words < 2:
        return None
    comps = _own_ink_components(arr, line)
    if not comps or len(comps) < 2:
        return None
    breaks = line_word_breaks(arr, line, n_words, comps, unit)
    return [gap for gap, _left, _right in breaks] if breaks else None


def line_word_breaks(arr, line, n_words=None, comps=None, unit=None):
    """The word breaks line_word_gaps measures, with their place: a list of
    (gap, x_left, x_right) in processed-image pixels, widest first (ties
    left to right). x_left is where the ink of one word ends and x_right
    where the next begins. None when the line cannot be measured.

    When every letter stands apart (as many ink spans as the text has
    letters and digits), the text says where each word ends, as in
    letter_geometry.measure_line, so a word gap narrower than the gaps
    between letters is still found (#142). Otherwise the widest gaps are
    the word breaks.

    unit: the height of the line's small letters (letter_geometry.gap_units).
    With it, a line with fewer gaps than word breaks keeps the gaps as wide
    as a word gap (PARTIAL_GAP) instead of losing them all (#388)."""
    words = [w for w in re.split(r"\s+", str(line.get("text", "") or "")) if w]
    if n_words is None:
        n_words = len(words)
        if n_words < 2:
            return None
    if comps is None:
        comps = _own_ink_components(arr, line)
    if not comps or len(comps) < 2:
        return None
    spans = []
    for x, _y, w, _h in comps:
        if spans and x <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], x + w)
        else:
            spans.append([x, x + w])
    gaps = [
        (spans[i + 1][0] - spans[i][1], spans[i][1], spans[i + 1][0])
        for i in range(len(spans) - 1)
    ]
    if len(gaps) < n_words - 1:
        low, high = [share * (unit or 0.0) for share in PARTIAL_GAP]
        kept = [g for g in gaps if unit and low <= g[0] <= high]
        return sorted(kept, key=lambda g: (-g[0], g[1])) or None
    counts = [sum(1 for c in w if c.isalnum()) for w in words]
    if len(words) == n_words and all(counts) and sum(counts) == len(spans):
        ends = np.cumsum(counts)[:-1] - 1
        gaps = [gaps[int(i)] for i in ends]
    return sorted(gaps, key=lambda g: (-g[0], g[1]))[: n_words - 1]


def _line_ink_component_count(arr, box):
    comps = _line_ink_components(arr, box)
    return None if comps is None else len(comps)


def infer_writing_style(arr, lines):
    """Print, semi-cursive or cursive, from how many separate ink blobs
    each line's letters actually form, not from asking an OCR/VLM to
    guess. Requires enough Latin-letter text to have real evidence (see
    docs/16-roadmap.md: letterform-based signals in this codebase assume
    Latin script); returns confidence=0.0/style=None rather than a guess
    when there isn't enough."""
    total_letters = 0
    total_components = 0
    for l in lines:
        text = str(l.get("text", "") or "")
        n_letters = len(_LETTER_RE.findall(text))
        if n_letters < 3:
            continue
        box = l.get("box") or [0, 0, 0, 0]
        n_comp = _line_ink_component_count(arr, box)
        if n_comp is None:
            continue
        total_letters += n_letters
        total_components += n_comp

    if total_letters < _STYLE_MIN_LETTERS:
        return {
            "style": None,
            "confidence": 0.0,
            "joined_ratio": None,
            "basis_letters": total_letters,
        }

    ratio = float(total_components) / float(total_letters)
    if ratio <= _STYLE_CURSIVE_MAX:
        style = "cursive"
    elif ratio >= _STYLE_PRINT_MIN:
        style = "print"
    else:
        style = "semi_cursive"

    # More letters sampled and a ratio further from either boundary both
    # raise confidence; this is a starting calibration, not a claim of
    # measured accuracy, see docs/16-roadmap.md.
    evidence_conf = min(1.0, total_letters / 60.0)
    boundary_dist = min(
        abs(ratio - _STYLE_CURSIVE_MAX), abs(ratio - _STYLE_PRINT_MIN)
    )
    clarity_conf = min(1.0, boundary_dist / 0.15)
    confidence = round(0.35 + 0.65 * min(evidence_conf, clarity_conf), 2)

    return {
        "style": style,
        "confidence": confidence,
        "joined_ratio": round(ratio, 3),
        "basis_letters": total_letters,
    }


# --------------------------------------------------------------------------- #
# Ambiguous word spacing: a fixable mistake, never a style judgement
# --------------------------------------------------------------------------- #
# Both failure modes a handwriting coach watches for reduce to the same
# measurable event once ink is reduced to connected ink blobs: a gap INSIDE
# one word that grew close to the size of a real word-to-word gap. In
# disconnected (print) writing that is a letter-to-letter gap stretched too
# wide; in joined (cursive) writing it is an unplanned pen lift splitting
# one word's single blob into two. Either way the word risks reading as two
# separate words. This is a concrete, fixable mistake, unlike writing style
# itself, so it is reported as a finding (like a grammar check), not folded
# into a factor score and not judging print vs cursive.
_AMBIGUOUS_GAP_FRACTION = 0.55


def find_ambiguous_word_gaps(arr, lines, max_findings=3, page=None):
    """Flags specific words whose internal spacing looks like it could be
    misread as two words. Needs at least 3 genuine word-to-word gaps
    somewhere on the page to know what a real word gap looks like here;
    returns no findings rather than guessing when there isn't enough.
    page: the photo (arr) without its printed lines, to measure on."""
    page = arr if page is None else page
    per_line = []
    all_word_gap_sizes = []
    for l in lines:
        text = str(l.get("text", "") or "")
        words = [w for w in re.split(r"\s+", text.strip()) if w]
        box = l.get("box") or [0, 0, 0, 0]
        comps = _line_ink_components(page, box)
        if not comps or len(comps) < 2:
            continue
        gaps = [
            comps[i + 1][0] - (comps[i][0] + comps[i][2])
            for i in range(len(comps) - 1)
        ]
        # A line with only ONE recognised word (or none) has no word-break
        # of its own to exclude: every gap in it is a same-word candidate,
        # exactly the "manage" case this whole check exists for. It just
        # can't ALSO contribute a reference word-gap size, since it has no
        # genuine word boundary to measure.
        n_word_breaks = min(max(0, len(words) - 1), len(gaps))
        if n_word_breaks > 0:
            order = sorted(
                range(len(gaps)), key=gaps.__getitem__, reverse=True
            )
            word_break_idx = set(order[:n_word_breaks])
            all_word_gap_sizes.extend(gaps[i] for i in word_break_idx)
        else:
            word_break_idx = set()
        intra_idx = [i for i in range(len(gaps)) if i not in word_break_idx]
        if intra_idx:
            per_line.append(
                {"comps": comps, "gaps": gaps, "intra_idx": intra_idx}
            )

    if len(all_word_gap_sizes) < 3:
        return []

    ref = float(np.median(all_word_gap_sizes))
    if ref <= 1.0:
        return []

    candidates = []
    for entry in per_line:
        comps, gaps = entry["comps"], entry["gaps"]
        for i in entry["intra_idx"]:
            g = gaps[i]
            if g < _AMBIGUOUS_GAP_FRACTION * ref:
                continue
            x0, x1 = comps[i][0], comps[i + 1][0] + comps[i + 1][2]
            y0 = min(comps[i][1], comps[i + 1][1])
            y1 = max(
                comps[i][1] + comps[i][3], comps[i + 1][1] + comps[i + 1][3]
            )
            pad = max(4.0, (y1 - y0) * 0.15)
            candidates.append(
                {
                    "gap_ratio": round(g / ref, 2),
                    "box": [
                        x0 - pad,
                        y0 - pad,
                        (x1 - x0) + 2 * pad,
                        (y1 - y0) + 2 * pad,
                    ],
                }
            )

    candidates.sort(key=lambda c: c["gap_ratio"], reverse=True)
    findings = []
    for c in candidates[:max_findings]:
        crop = _crop_rgb(arr, c["box"])
        if crop is None or crop.size == 0:
            continue
        findings.append(
            {
                "gap_ratio": c["gap_ratio"],
                "crop_url": _to_data_url(crop, quality=88),
            }
        )
    return findings


def _infer_doc_context(lines, layout):
    n_lines = len(lines)
    texts = [
        str(l.get("text", "")).strip()
        for l in lines
        if str(l.get("text", "")).strip()
    ]
    full = " ".join(texts)
    avg_len = (sum(len(t) for t in texts) / len(texts)) if texts else 0.0
    digits_ratio = 0.0
    if full:
        digits_ratio = len(re.findall(r"\d", full)) / max(1, len(full))

    has_salutation = bool(
        re.search(r"\b(dear|respected|sir|madam)\b", full, re.IGNORECASE)
    )
    has_signoff = bool(
        re.search(r"\b(thanks|regards|sincerely|yours)\b", full, re.IGNORECASE)
    )
    has_form_fields = bool(
        re.search(
            r"\b(name|date|address|phone|dob|id)\b\s*[:\-]",
            full,
            re.IGNORECASE,
        )
    )

    doc_type = "personal_note"
    conf = 0.62
    purpose = "free writing"
    audience = "general"

    if has_form_fields or digits_ratio > 0.24:
        doc_type = "application_form"
        conf = 0.78
        purpose = "structured data entry"
        audience = "institution"
    elif has_salutation or has_signoff:
        doc_type = "formal_letter"
        conf = 0.76
        purpose = "written communication"
        audience = "specific recipient"
    elif (
        n_lines >= 10
        and avg_len > 16
        and layout.get("layout_complexity", 0.0) > 0.42
    ):
        doc_type = "academic_paper"
        conf = 0.68
        purpose = "long-form explanation"
        audience = "reviewer/reader"
    elif n_lines <= 2 and avg_len < 14:
        doc_type = "signature"
        conf = 0.64
        purpose = "identity mark"
        audience = "verification"

    urgency = []
    if "!" in full:
        urgency.append("exclamation marks")
    if re.search(r"\b(urgent|asap|immediately)\b", full, re.IGNORECASE):
        urgency.append("urgent vocabulary")

    formality = 0.55
    if has_salutation or has_signoff:
        formality += 0.2
    if re.search(r"\bpls\b|\bthx\b|\bu\b", full, re.IGNORECASE):
        formality -= 0.18
    formality = float(max(0.0, min(1.0, formality)))

    coherence = 0.35
    if n_lines >= 3:
        coherence += 0.25
    if avg_len >= 18:
        coherence += 0.20
    coherence = float(max(0.0, min(1.0, coherence)))

    return {
        "document_type": {"type": doc_type, "confidence": conf},
        "purpose": purpose,
        "intended_audience": audience,
        "emotional_tone": "neutral",
        "formality_level": formality,
        "urgency_indicators": urgency,
        "content_coherence": coherence,
        "sections": [
            {"name": "header", "present": bool(n_lines >= 1)},
            {"name": "body", "present": bool(n_lines >= 2)},
            {"name": "closing", "present": has_signoff},
        ],
    }


def vl_analyze(
    arr: np.ndarray, lines, include_evidence=True, read_letters=None
):
    layout = _layout_features(arr)
    if not include_evidence:
        return {
            "layout": layout,
            "document_context": {},
            "regions": [],
            "factor_regions": {},
            "measurements": {},
            "ambiguous_word_gaps": [],
        }
    # The marks point at what the scores measured: the page without its
    # printed lines (scoring.build_analysis). The crops show the photo.
    page = page_rules.without(arr)
    context = _infer_doc_context(lines, layout)
    context["writing_style"] = infer_writing_style(page, lines)
    regions = _build_region_previews(arr, lines)
    factor_regions = _factor_region_map(arr, regions, lines, page)
    from vision import marked_places  # pylint: disable=import-outside-toplevel

    measurements = marked_places.page_measurements(
        page,
        _accepted_lines(arr, regions, lines),
        read_letters=read_letters,
        paper=page_rules.page_run(arr),
    )
    return {
        "measurements": measurements,
        "document_context": context,
        "layout": layout,
        "regions": regions,
        "factor_regions": factor_regions,
        "ambiguous_word_gaps": find_ambiguous_word_gaps(arr, lines, page=page),
    }

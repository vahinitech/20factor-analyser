# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""Cut the report fonts into small web files.

The check page loaded whole TrueType files (about 800 KB) for a few hundred
letters, which held back a phone's first view. Each English face is split
into two WOFF2 files, with every letter, weight and feature kept:

    <face>-latin.woff2   the characters an English page uses
    <face>-rest.woff2    everything else the face holds

styles/report-fonts.css names both with a unicode-range, so a browser
fetches the second only when a page has one of its characters. The
TrueType originals stay beside them, unchanged, as the source.

    python frontend/cut_report_fonts.py            cut the files again
    python frontend/cut_report_fonts.py --check    fail if one is stale

Cutting needs fontTools and brotli (pip install fonttools brotli); the
check needs neither.
"""

import glob
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "assets", "fonts")
SOURCES = os.path.join(FONTS, "sources.json")
CSS = os.path.join(HERE, "styles", "report-fonts.css")
REGION = re.compile(
    r"(/\* cut-faces:begin[^*]*\*/\n)[\s\S]*?(/\* cut-faces:end)"
)
# original file: (family, weights)
FACES = {
    "Spectral-Regular": ("Spectral", "400"),
    "Spectral-SemiBold": ("Spectral", "600 800"),
    "HankenGrotesk": ("'Hanken Grotesk'", "100 900"),
    "Caveat": ("Caveat", "400 700"),
    "EduSABeginner": ("'Edu SA Beginner'", "400 700"),
}
# Basic Latin, Latin-1 and the punctuation, arrows and signs English text
# uses.
LATIN = (
    (0x0000, 0x00FF),
    (0x0131, 0x0131),
    (0x0152, 0x0153),
    (0x02BB, 0x02BC),
    (0x02C6, 0x02C6),
    (0x02DA, 0x02DA),
    (0x02DC, 0x02DC),
    (0x2000, 0x206F),
    (0x20AC, 0x20AC),
    (0x2122, 0x2122),
    (0x2190, 0x2193),
    (0x2212, 0x2212),
    (0x2215, 0x2215),
)


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _sources():
    with open(SOURCES, encoding="utf-8") as f:
        return json.load(f)


def is_latin(code):
    return any(low <= code <= high for low, high in LATIN)


def ranges(codes):
    """[65, 66, 67, 97] -> 'U+41-43,U+61'."""
    out = []
    for code in sorted(codes):
        if out and code == out[-1][1] + 1:
            out[-1][1] = code
        else:
            out.append([code, code])
    return ",".join(
        f"U+{low:X}" if low == high else f"U+{low:X}-{high:X}"
        for low, high in out
    )


def _face_css(stem, part, codes):
    family, weights = FACES[stem]
    return (
        f"@font-face {{font-family:{family};"
        f"src:url('../assets/fonts/{stem}-{part}.woff2') format('woff2');"
        f"font-weight:{weights};font-display:swap;"
        f"unicode-range:{ranges(codes)};}}\n"
    )


def cut():
    # pylint: disable=import-outside-toplevel
    from fontTools import subset
    from fontTools.ttLib import TTFont

    by_file = {e["file"]: e for e in _sources()}
    css = ""
    for stem in FACES:
        src = os.path.join(FONTS, stem + ".ttf")
        held = set(TTFont(src).getBestCmap())
        parts = {
            "latin": {c for c in held if is_latin(c)},
            "rest": {c for c in held if not is_latin(c)},
        }
        for part, codes in parts.items():
            if not codes:
                continue
            opts = subset.Options()
            opts.flavor = "woff2"
            opts.layout_features = ["*"]
            opts.name_IDs = ["*"]
            opts.notdef_outline = True
            font = TTFont(src, recalcTimestamp=False)
            sub = subset.Subsetter(opts)
            sub.populate(unicodes=codes)
            sub.subset(font)
            font.flavor = "woff2"
            name = f"{stem}-{part}.woff2"
            out = os.path.join(FONTS, name)
            font.save(out)
            by_file[name] = {
                "file": name,
                "source": by_file[stem + ".ttf"]["source"],
                "sha256": _sha(out),
                "source_sha256": _sha(src),
                "license": "OFL-1.1",
                "note": f"Cut from {stem}.ttf by frontend/cut_report_fonts.py.",
            }
            css += _face_css(stem, part, codes)
    with open(SOURCES, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(list(by_file.values()), indent=2) + "\n")
    with open(CSS, encoding="utf-8") as f:
        text = f.read()
    with open(CSS, "w", encoding="utf-8", newline="\n") as f:
        f.write(REGION.sub(lambda m: m.group(1) + css + m.group(2), text))


def problems():
    """What is stale: a cut file that is missing, changed, or cut from an
    original that has since changed, or one the stylesheet does not name."""
    out = []
    listed = {e["file"]: e for e in _sources()}
    with open(CSS, encoding="utf-8") as f:
        css = f.read()
    for stem in FACES:
        original = _sha(os.path.join(FONTS, stem + ".ttf"))
        if f"{stem}.ttf" in css:
            out.append(f"report-fonts.css loads the whole {stem}.ttf")
        if f"{stem}-latin.woff2" not in listed:
            out.append(f"{stem}-latin.woff2 is not listed in sources.json")
        for part in ("latin", "rest"):
            name = f"{stem}-{part}.woff2"
            path = os.path.join(FONTS, name)
            if name not in listed:
                continue
            if not os.path.exists(path):
                out.append(f"{name} is missing")
            elif listed[name]["sha256"] != _sha(path):
                out.append(f"{name} does not match sources.json")
            if listed[name].get("source_sha256") != original:
                out.append(f"{name} was cut from an older {stem}.ttf")
            if name not in css:
                out.append(f"report-fonts.css does not load {name}")
    for page in sorted(glob.glob(os.path.join(HERE, "*.html"))):
        with open(page, encoding="utf-8") as f:
            text = f.read()
        if "styles/report.css" in text and (
            "styles/report-fonts.css" not in text
        ):
            out.append(
                f"{os.path.basename(page)} links report.css without "
                "report-fonts.css"
            )
    return out


if __name__ == "__main__":
    if "--check" in sys.argv:
        found = problems()
        if found:
            raise SystemExit("; ".join(found))
        print("report fonts ok")
    else:
        cut()

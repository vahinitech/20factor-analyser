# SPDX-License-Identifier: AGPL-3.0-only
# (c) 2026 Vahini Technologies.
"""The check modules' words on the check page, from the registry.

Search engines do not run our JavaScript, so each check in
backend/checks/checks.json writes its heading, text and questions into
analyser.html between the check-modules markers (docs/12-report-rules.md,
"Search text for each module"; #348). The page's FAQPage block is then
rebuilt from the questions a visitor sees, so the two cannot differ.

    python frontend/gen_check_modules.py            rewrite the page
    python frontend/gen_check_modules.py --check    fail if it is stale
    python frontend/gen_check_modules.py --art <playwriteustrad.ttf>
                                                    draw the examples again

The joined examples are outlines of the word "pencil" in Playwrite US
Trad (OFL, the looped style's face), so the page loads no font for them.
Drawing needs fontTools and uharfbuzz; nothing else here does.
"""

import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TABLE = os.path.join(ROOT, "backend", "checks", "checks.json")
PAGE = os.path.join(HERE, "analyser.html")
ART = os.path.join(HERE, "assets", "checks")
REGION = re.compile(
    r"(<!-- check-modules:begin[^>]*-->)[\s\S]*?(<!-- check-modules:end -->)"
)
QUESTION = re.compile(
    r"<details(?: open)?><summary>([\s\S]*?)</summary>"
    r"\s*<p>([\s\S]*?)</p></details>"
)
FAQ = re.compile(
    r'\{"@context": "https://schema\.org", "@type": "FAQPage"[^\n]*'
)
WORD = "pencil"
# Where the partly joined example breaks: after these many letters.
BREAKS = (2, 4)


def checks():
    with open(TABLE, encoding="utf-8") as f:
        return json.load(f)["checks"]


def _art(name):
    with open(os.path.join(ART, name), encoding="utf-8") as f:
        return f.read().strip()


def _example(e):
    drawn = (
        _art(e["art"])
        if e["art"]
        else f'<span class="cm-print" aria-hidden="true">{WORD}</span>'
    )
    return (
        f'\n        <li><div class="cm-word">{drawn}</div>'
        f'<b>{html.escape(e["title"])}</b>'
        f'<span>{html.escape(e["text"])}</span></li>'
    )


def _question(q):
    return (
        f'\n          <details><summary>{html.escape(q["q"])}</summary>'
        f'\n            <p>{q["a"]}</p></details>'
    )


def module_html(c):
    """One check's section."""
    links = " · ".join(
        f'<a href="{html.escape(k["href"])}">{html.escape(k["text"])}</a>'
        for k in c["links"]
    )
    cid = c["id"]
    return (
        f'\n  <section class="v-card check-guide check-module" '
        f'id="check-{cid}" aria-labelledby="cm-{cid}">'
        f'\n    <div class="v-eyebrow">{html.escape(c["eyebrow"])}</div>'
        f'\n    <h2 id="cm-{cid}">{html.escape(c["heading"])}</h2>'
        '\n    <div class="cm-cols">'
        "\n      <div>"
        f'\n      <p>{html.escape(c["intro"])}</p>'
        f'\n      <h3>{html.escape(c["examples_label"])}</h3>'
        '\n      <ul class="cm-examples">'
        + "".join(_example(e) for e in c["examples"])
        + "\n      </ul>"
        f'\n      <p class="cm-limit">{html.escape(c["limit"])}</p>'
        "\n      </div>"
        '\n      <div class="cg-faq">'
        + "".join(_question(q) for q in c["questions"])
        + "\n      </div>"
        "\n    </div>"
        f'\n    <p class="cm-go"><a class="btn btn-primary" '
        f'href="#{c["opens"]}">{html.escape(c["button"])}</a>'
        f"<span>{links}</span></p>"
        "\n  </section>\n  "
    )


def _plain(s):
    """Text as a reader sees it: no tags, each entity decoded once."""
    before = None
    while before != s:
        before, s = s, re.sub(r"<[^<>]*>", "", s)
    return html.unescape(s).strip()


def _faq(page):
    """The FAQPage block, from the questions the page shows."""
    found = [
        {
            "@type": "Question",
            "name": _plain(q),
            "acceptedAnswer": {"@type": "Answer", "text": _plain(a)},
        }
        for q, a in QUESTION.findall(page)
    ]
    return json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": found,
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")


def page_with_modules(page):
    for marker, name in ((REGION, "check-modules region"), (FAQ, "FAQPage")):
        if len(marker.findall(page)) != 1:
            raise SystemExit(f"analyser.html needs one {name}")
    region = "".join(module_html(c) for c in checks())
    page = REGION.sub(lambda m: m.group(1) + region + m.group(2), page)
    block = _faq(page)
    return FAQ.sub(lambda _m: block, page)


def draw(font_path):
    """The joined and partly joined words, as outlines."""
    # pylint: disable=import-outside-toplevel,import-error
    import uharfbuzz as hb
    from fontTools.misc.transform import Transform
    from fontTools.pens.boundsPen import BoundsPen
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.ttLib import TTFont

    face = hb.Face(hb.Blob.from_file_path(font_path))
    font = hb.Font(face)
    font.set_variations({"wght": 400})
    from fontTools.varLib import instancer

    glyphs = instancer.instantiateVariableFont(
        TTFont(font_path), {"wght": 400}
    ).getGlyphSet()
    names = TTFont(font_path).getGlyphOrder()

    def shape(text, x):
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()
        hb.shape(font, buf)
        out = []
        for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
            out.append((names[info.codepoint], x + pos.x_offset, pos.y_offset))
            x += pos.x_advance
        return out, x

    def save(name, parts, label):
        placed, x, gaps = [], 0, []
        for part in parts:
            if placed:
                gaps.append(x + GAP / 2)
                x += GAP
            run, x = shape(part, x)
            placed += run
        box = BoundsPen(glyphs)
        pen = SVGPathPen(glyphs, ntos=lambda v: str(round(v)))
        for glyph, gx, gy in placed:
            glyphs[glyph].draw(
                TransformPen(box, Transform(1, 0, 0, 1, gx, gy))
            )
            glyphs[glyph].draw(
                TransformPen(pen, Transform(1, 0, 0, -1, gx, -gy))
            )
        x0, y0, x1, y1 = (round(v) for v in box.bounds)
        marks = "".join(
            f'<path class="cm-gap" d="M{round(g)} {-y1}V{-y0}"/>' for g in gaps
        )
        if not gaps:
            marks = f'<path class="cm-join" d="M{x0} {-y0 + 90}H{x1}"/>'
        view = f"{x0 - 40} {-y1 - 40} {x1 - x0 + 80} {y1 - y0 + 180}"
        body = (
            f'<svg viewBox="{view}" role="img" aria-label="{label}">'
            f'<path class="cm-ink" d="{pen.getCommands()}"/>{marks}</svg>\n'
        )
        with open(
            os.path.join(ART, name), "w", encoding="utf-8", newline="\n"
        ) as f:
            f.write(body)

    GAP = 260  # pylint: disable=invalid-name
    ends = (0,) + BREAKS + (len(WORD),)
    os.makedirs(ART, exist_ok=True)
    save(
        "cursive-joined.svg",
        [WORD],
        f"The word {WORD} with every letter joined",
    )
    save(
        "cursive-mixed.svg",
        [WORD[a:b] for a, b in zip(ends, ends[1:])],
        f"The word {WORD} joined in places, with a mark at each break",
    )


def main(argv):
    if "--art" in argv:
        draw(argv[argv.index("--art") + 1])
    with open(PAGE, encoding="utf-8") as f:
        page = f.read()
    want = page_with_modules(page)
    if "--check" in argv:
        if page != want:
            raise SystemExit(
                "analyser.html is stale: run python "
                "frontend/gen_check_modules.py"
            )
        print("check modules ok")
        return
    with open(PAGE, "w", encoding="utf-8", newline="\n") as f:
        f.write(want)


if __name__ == "__main__":
    main(sys.argv[1:])

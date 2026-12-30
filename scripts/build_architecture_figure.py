"""Builds assets/mizan-architecture.svg and .png: the one-page visual case study of Mizan (1080 x 1350, 4:5).

    python scripts/build_architecture_figure.py            # SVG, then PNG (2160 x 2700) through a local Chrome or Edge
    python scripts/build_architecture_figure.py --svg-only

What is measured here, on every build: the glyph outlines and character widths of Figure 1 (from the regulation PDF itself) and the
number of changes each preprocessing step makes in the eight PDFs. What is quoted: index sizes and intervals, from
docs/BLIND_RESULTS_ANALYSIS.md and README.md; the build stops if a quoted number is no longer there.

Text is shaped with HarfBuzz and written as outlines, so Arabic joins correctly and the page looks the same everywhere (GitHub blocks
web fonts inside SVG images). Needs: data/raw/ (scripts/fetch_corpus.py), fonttools, uharfbuzz, and the OFL fonts Amiri and
IBM Plex Sans Arabic in video/composition/assets/fonts/ (or --fonts DIR).
"""
from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
import uharfbuzz as hb  # noqa: E402
from fontTools.cffLib import CFFFontSet  # noqa: E402
from fontTools.pens.svgPathPen import SVGPathPen  # noqa: E402
from fontTools.pens.transformPen import TransformPen  # noqa: E402
from fontTools.ttLib import TTFont  # noqa: E402

from src import ingestion, preprocessing as pp  # noqa: E402

W, H = 1080, 1350
PAPER, BAND, HAIR = "#f4f2ed", "#e9e5db", "#c9c3b6"          # project tokens: src/ui_style.py, light theme
INK, INK2, INK3, GREEN = "#1d1c1a", "#4d4a43", "#6a655c", "#0d6a63"
L, M, R = 60, 300, 1020                                       # left margin, main column, right margin
MZ = 560                                                      # x of the Mizan-lite track (the Standard track is at M)

CANDIDATES, TOP_K = 20, 4                                     # the evaluated configuration: README section 6
SPECIMEN = ("Hospitality-Facilities-Regulations-Ar-V012.pdf", 31, "ثالثة")  # file, page, the word as extracted


# ---------------------------------------------------------------------------------------------------------------- measurements
def corpus_counts() -> dict:
    """Changes made by each Mizan-lite step over the eight PDFs, in execution order (each step sees the text the previous one left)."""
    manifest = json.loads((ROOT / "data/corpus_manifest.json").read_text(encoding="utf-8"))
    files = manifest if isinstance(manifest, list) else manifest.get("files") or manifest["documents"]
    c = dict(docs=len(files), pages=0, lam=0, invisible=0, nfkc=0, kashida=0, forms=0)
    for f in files:
        pages, _, fixes = ingestion.load_pdf(ROOT / "data/raw" / f["file"])
        c["pages"] += len(pages)
        c["lam"] += fixes
        for p in pages:
            t = p.text_repaired or p.text
            c["invisible"] += sum(ord(x) in pp._INVISIBLE for x in t)
            t = t.translate(pp._INVISIBLE)
            c["nfkc"] += sum(unicodedata.normalize("NFKC", x) != x for x in t)
            t = pp._nfkc(t)
            c["kashida"] += t.count(pp._TATWEEL)
            c["forms"] += sum(ord(x) in pp._PERSIAN_FORMS or (ord(x) in pp._DIGITS and not x.isascii()) for x in t)
    return c


def specimen() -> dict:
    """The word as printed (outlines from the PDF's own font) and as extracted (characters with their widths in points)."""
    name, page_no, word = SPECIMEN
    pdf = pymupdf.open(ROOT / "data/raw" / name)
    page = pdf[page_no - 1]
    chars = next(line[m.start():m.end()] for b in page.get_text("rawdict")["blocks"] if b["type"] == 0
                 for line in [[c for ln in b["lines"] for s in ln["spans"] for c in s["chars"]]]
                 for m in [re.search(word, "".join(c["c"] for c in line))] if m)
    extracted = [(c["c"], c["bbox"][2] - c["bbox"][0]) for c in chars]
    repaired = "".join(ingestion.repair_chars(chars)[0])
    x0, x1 = chars[-1]["bbox"][0], chars[0]["bbox"][2]
    trace = [(t, ch) for t in page.get_texttrace() for ch in t["chars"]
             if x0 - .01 <= ch[2][0] < x1 - .01 and abs(ch[2][1] - chars[0]["origin"][1]) < .5 and ch[1] > 0]
    size, font_name = trace[0][0]["size"], trace[0][0]["font"]
    xref = next(f[0] for f in page.get_fonts() if f[3].endswith(font_name))
    cff = CFFFontSet()
    cff.decompile(io.BytesIO(pdf.extract_font(xref)[3]), None)
    font = cff[0]
    glyphs = []
    for _, ch in trace:
        if chr(ch[0]) == " ":
            continue
        pen = SVGPathPen(None, ntos=lambda v: f"{v:.0f}")
        font.CharStrings[font.charset[ch[1]]].draw(pen)
        glyphs.append(((ch[2][0] - x0) / size * 1000, pen.getCommands(), font.charset[ch[1]]))
    return dict(extracted=extracted, repaired=repaired, glyphs=glyphs, units=(x1 - x0) / size * 1000, per_pt=1000 / size)


# ---------------------------------------------------------------------------------------------------------------- type
class Type:
    def __init__(self, folder: Path):
        self.f, self.defs = {}, {}
        for key, name in dict(serif="Amiri-Regular", serifb="Amiri-Bold", sans="IBMPlexSansArabic-Regular",
                              med="IBMPlexSansArabic-Medium", semi="IBMPlexSansArabic-SemiBold").items():
            path = folder / f"{name}.ttf"
            if not path.exists():
                raise SystemExit(f"Font missing: {path}. Amiri and IBM Plex Sans Arabic are free (OFL); pass their folder with --fonts.")
            tt = TTFont(path)
            self.f[key] = (hb.Font(hb.Face(path.read_bytes())), tt.getGlyphSet(), tt.getGlyphOrder(), tt["head"].unitsPerEm, tt.getBestCmap())

    def shape(self, text: str, key: str):
        font, _, _, upm, cmap = self.f[key]
        missing = [c for c in text if ord(c) not in cmap]
        if missing:
            raise SystemExit(f"{key} has no glyph for {missing} in {text!r}")
        buf = hb.Buffer()
        buf.add_str(text)
        buf.guess_segment_properties()                       # one script per run: Arabic runs are shaped right to left
        hb.shape(font, buf, {"kern": True, "liga": True})
        return buf.glyph_infos, buf.glyph_positions, upm

    def width(self, text: str, key: str, size: float) -> float:
        _, pos, upm = self.shape(text, key)
        return sum(p.x_advance for p in pos) * size / upm

    def run(self, x, y, text, key, size, color, anchor="start") -> str:
        infos, pos, upm = self.shape(text, key)
        _, glyphs, order, _, _ = self.f[key]
        w = sum(p.x_advance for p in pos) * size / upm
        x -= {"start": 0, "middle": w / 2, "end": w}[anchor]
        s, cx, uses = size / upm, 0, []
        for i, p in zip(infos, pos):
            gid = f"{key}{i.codepoint}"
            if gid not in self.defs:
                pen = SVGPathPen(glyphs, ntos=lambda v: f"{v:.0f}")
                glyphs[order[i.codepoint]].draw(TransformPen(pen, (1000 / upm, 0, 0, 1000 / upm, 0, 0)))
                self.defs[gid] = pen.getCommands()
            if self.defs[gid]:
                gx, gy = (cx + p.x_offset) * 1000 / upm, p.y_offset * 1000 / upm
                uses.append(f'<use href="#{gid}" x="{gx:.0f}"' + (f' y="{gy:.0f}"' if gy else "") + "/>")
            cx += p.x_advance
        k = s * upm / 1000
        return f'<g fill="{color}" transform="translate({x:.2f} {y:.2f}) scale({k:.5f} {-k:.5f})">{"".join(uses)}</g>'


class Page:
    def __init__(self, type_: Type):
        self.t, self.out, self.words = type_, [], []

    def text(self, x, y, s, key="sans", size=16, color=INK, anchor="start"):
        self.words.append(s)
        self.out.append(self.t.run(x, y, s, key, size, color, anchor))
        return self.t.width(s, key, size)

    def rich(self, x, y, runs, size=16):
        """Consecutive runs [(text, font, colour)] on one baseline, left to right."""
        for s, key, color in runs:
            x += self.text(x, y, s, key, size, color)
        return x

    def para(self, x, y, s, width, key="sans", size=16, color=INK2, lead=1.4):
        line = ""
        for word in s.split():
            trial = f"{line} {word}".strip()
            if line and self.t.width(trial, key, size) > width:
                self.text(x, y, line, key, size, color)
                y, line = y + size * lead, word
            else:
                line = trial
        self.text(x, y, line, key, size, color)
        return y + size * lead

    def line(self, x1, y1, x2, y2, color=HAIR, w=1.0, extra=""):
        self.out.append(f'<path d="M{x1:.2f} {y1:.2f}L{x2:.2f} {y2:.2f}" stroke="{color}" stroke-width="{w}" fill="none"{extra}/>')

    def rect(self, x, y, w, h, fill="none", stroke="none", sw=1.0):
        self.out.append(f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def path(self, d, fill="none", stroke="none", sw=1.0, extra=""):
        self.out.append(f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{extra}/>')

    def arrow(self, x1, y, x2, color, w=1.2):
        d = 4 if x2 > x1 else -4
        self.line(x1, y, x2, y, color, w)
        self.path(f"M{x2 - d} {y - 3.5}L{x2} {y}L{x2 - d} {y + 3.5}", stroke=color, sw=w)


# ---------------------------------------------------------------------------------------------------------------- the page
def heading(p: Page, y, number, title_lines):
    p.text(L, y, f"Figure {number}", "med", 15, INK3)
    for i, s in enumerate(title_lines):
        p.text(L, y + 30 + i * 27, s, "serifb", 24, INK)
    return y + 30 + len(title_lines) * 27


def masthead(p: Page):
    p.out.append(f'<g transform="translate({L} 43) scale(1.12)" fill="none" stroke="{GREEN}" stroke-width="1.7" stroke-linecap="round" '
                 'stroke-linejoin="round"><path d="M12 3v18M7 21h10M4 7h16"/><path d="m4 7-3 7a4 3 0 0 0 6 0Z"/>'
                 '<path d="m20 7-3 7a4 3 0 0 0 6 0Z"/><circle cx="12" cy="5" r="1.4"/></g>')          # the app's own mark, src/ui.py
    x = L + 38
    x += p.text(x, 64, "Mizan", "semi", 19, INK) + 10
    p.text(x, 64, "ميزان", "serifb", 23, GREEN)
    p.text(M, 64, "A case study in Arabic document retrieval", "sans", 16, INK2)
    p.text(R, 64, "github.com/Falghamdi1/Mizan", "sans", 16, INK2, "end")
    p.line(L, 84, R, 84, INK, 1.2)
    p.text(L - 2, 150, "The page says three.", "serif", 60, INK)
    p.text(L - 2, 212, "The text layer says third.", "serif", 60, INK)
    p.para(724, 122, "Saudi tourism regulations read correctly on the page but extract as damaged Arabic. Mizan runs one retrieval "
                     "system on both versions of the text to measure what the repair is worth.", 298, size=16.5, lead=1.42)


def figure_1(p: Page, sp: dict):
    top, base, strip, sh = 278, 452, 492, 50
    y = heading(p, top, 1, ["One glyph,", "two letters,", "wrong order"])
    y = p.para(L, y + 6, "The printed lam-alef is a single glyph. Extraction splits it in two and puts the alef first, with no width. "
                         "A real alef has width, so zero is the signal to repair.", 206, size=16, lead=1.42)
    p.para(L, y + 6, "Hospitality Facilities Regulations, page 31", 206, size=15, color=INK3, lead=1.35)
    k = 470 / sp["units"]                                     # px per font unit; the word, the rules and the boxes share this scale
    ppt, right = k * sp["per_pt"], M + sp["units"] * k
    ligature = [g for g in sp["glyphs"] if g[2] in ("uniFEFB", "uniFEFC")]
    if len(ligature) != 1:
        raise SystemExit("Figure 1 expects exactly one lam-alef glyph in the specimen.")
    for gx, d, name in [g for g in sp["glyphs"] if g not in ligature] + ligature:      # the ligature last, over the joining stroke
        p.path(d, GREEN if name == ligature[0][2] else INK, extra=f' transform="translate({M + gx * k:.2f} {base}) scale({k:.5f} {-k:.5f})"')
    x, edges, zero = right, [right], None
    for ch, w in sp["extracted"]:                             # reading order: right to left
        wpx = w * ppt
        if w < 0.01:
            zero = x
        else:
            p.rect(x - wpx, strip, wpx, sh, stroke=INK, sw=1.1)
            p.text(x - wpx / 2, strip + 34, ch, "sans", 27, INK, "middle")
            p.text(x - wpx / 2, strip + sh + 21, f"{w:.2f}", "sans", 15, INK3, "middle")
        x -= wpx
        edges.append(x)
    for e in sorted(set(round(v, 2) for v in edges)):
        p.line(e, base + 8, e, strip - 5, INK3, 0.9, ' stroke-dasharray="1.5 3"')
    p.line(zero, strip - 5, zero, strip + sh + 47, GREEN, 3)
    p.text(zero + 10, strip + sh + 46, "alef, 0.00", "semi", 16, GREEN)
    p.text(M, strip + sh + 46, "Extracted characters and their widths in points", "sans", 15, INK3)
    c = 812
    for yy, label, word, gloss, col in ((base - 80, "Printed", sp["repaired"], "three", INK),
                                        (base + 16, "Extracted", "".join(ch for ch, _ in sp["extracted"]), "third", INK),
                                        (base + 112, "Repaired", sp["repaired"], "three", GREEN)):
        p.line(c, yy - 24, R, yy - 24, HAIR)
        p.text(c, yy, label, "sans", 16, INK2)
        p.text(c, yy + 25, gloss, "serif", 24, col)
        p.text(R, yy + 18, word, "serif", 40, col, "end")


def band(p: Page, y, parts, h=28):
    """A stage both tracks share: the tracks run into it and come out of it."""
    p.rect(M - 12, y, R - M + 12, h, BAND)
    for i, (label, detail) in enumerate(parts):
        x = M + 4 if i == 0 else MZ + 36                      # second stage of a band: one tab stop
        end = p.rich(x, y + h / 2 + 5.6, [(label, "semi", INK), ("  " + detail, "sans", INK2)], 16)
        if end > (MZ + 28 if i == 0 and len(parts) > 1 else R):
            raise SystemExit(f"Band text too long: {detail}")
    return y + h


def tracks(p: Page, y1, y2):
    p.line(M, y1, M, y2, INK, 1.6)
    p.line(MZ, y1, MZ, y2, GREEN, 3)


def figure_2(p: Page, c: dict):
    top = 642
    y = heading(p, top, 2, ["The same system,", "run twice"])
    y = p.para(L, y + 6, "Shaded stages are shared. The green track differs only in how its text is cleaned. Counts are changes made across the eight PDFs.", 206, size=16, lead=1.42)
    y = band(p, top - 18, [("Extract", f"text page by page, {c['docs']} regulations, {c['pages']} pages")])
    start = y
    p.text(M + 16, y + 30, "Standard", "semi", 18, INK)
    p.text(MZ + 18, y + 30, "Mizan-lite", "semi", 18, GREEN)
    rows = [("Repair reversed lam-alef", ("ثالثة", "ثلاثة"), c["lam"]), ("Drop invisible marks", None, c["invisible"]),
            ("Unify character forms (NFKC)", None, c["nfkc"]), ("Remove kashida", ("الســياحي", "السياحي"), c["kashida"]),
            ("Unify look-alike letters, digits", None, c["forms"]), ("Collapse whitespace", None, None)]
    y += 57
    for label, ex, n in rows:
        p.text(MZ + 18, y, label, "sans", 16, INK if n is None or n > 1000 else INK2)
        if ex:
            p.text(946, y, ex[0], "serif", 21, INK, "end")
            wb = p.t.width(ex[0], "serif", 21)
            p.arrow(946 - wb - 7, y - 5, 946 - wb - 25, GREEN)
            p.text(946 - wb - 32, y, ex[1], "serif", 21, GREEN, "end")
        if n is not None:
            p.text(R, y, f"{n:,}", "semi" if n > 1000 else "sans", 16, INK if n > 1000 else INK2, "end")
        y += 25
    p.text(M + 16, y - 25, "Collapse whitespace", "sans", 16, INK)
    y -= 11
    tracks(p, start, y)
    y = start = band(p, y, [("Chunk", "600 characters, within a page"), ("Embed", "Qwen3-Embedding-0.6B")])
    # index sizes, bars to one scale
    per = 208 / 72706
    for x, chunks, tokens, col in ((M + 16, 358, 72706, INK), (MZ + 18, 323, 49619, GREEN)):
        p.rect(x, y + 14, tokens * per, 7, col)
        p.text(x, y + 41, f"{chunks} chunks, {tokens:,} tokens", "sans", 16, INK2)
    y += 54
    # the question joins (the lam-alef repair needs glyph geometry, so it exists for documents only)
    p.text(L, y + 17, "A question arrives", "semi", 16, INK)
    p.arrow(L + 146, y + 12, M - 5, INK)
    p.text(M + 16, y + 17, "whitespace collapsed", "sans", 16, INK2)
    p.text(MZ + 18, y + 17, "same steps, except the lam-alef repair", "sans", 16, INK2)
    y += 34

    def dots(y, n, filled):
        for x, col in ((M + 20, INK), (MZ + 22, GREEN)):
            for i in range(n):
                p.out.append(f'<circle cx="{x + i * 10.2:.1f}" cy="{y}" r="3" fill="{col if filled else "none"}" stroke="{col}" stroke-width="1.1"/>')

    dots(y + 5, CANDIDATES, False)
    p.text(L, y + 10, f"{CANDIDATES} nearest chunks, by cosine", "sans", 16, INK2)
    y += 22
    tracks(p, start, y)
    y = start = band(p, y, [("Rerank", "Qwen3-Reranker-0.6B reads each chunk with the question")])
    dots(y + 14, TOP_K, True)
    p.text(MZ + 76, y + 19.5, f"best {TOP_K} kept", "sans", 16, INK2)
    p.text(M + 74, y + 19.5, f"best {TOP_K} kept", "sans", 16, INK2)
    y += 28
    tracks(p, start, y)
    y = start = band(p, y, [("Filter", "instruction-like passages"), ("Answer", "Qwen3-4B-Instruct, cites [file, page]")])
    p.text(M + 16, y + 20, "answer or refusal", "sans", 16, INK2)
    p.text(MZ + 18, y + 20, "answer or refusal", "sans", 16, INK2)
    y += 29
    tracks(p, start, y)
    band(p, y, [("Check", "every citation against the passages the model was shown")])


RESULTS = [  # label, n, difference, low, high, exactly as written in docs/BLIND_RESULTS_ANALYSIS.md sections 1 and 2
    ("Right passage in top 4", None),
    ("PDFs, no titles", 69, "+0.116", "+0.029", "+0.217"),
    ("PDFs, titles embedded", 69, "+0.043", "−0.043", "+0.145"),
    ("Clean web text", 140, "+0.007", "+0.000", "+0.021"),
    ("Answers correct, titles embedded", None),
    ("PDFs", 69, "+0.014", "−0.101", "+0.130"),
    ("Clean web text", 140, "+0.029", "−0.007", "+0.071"),
]


def finding(p: Page):
    top = 1146
    p.line(L, top, R, top, INK, 1.2)
    p.text(L, top + 28, "Research question", "med", 15, INK3)
    y = p.para(L, top + 57, "Does repairing Arabic text before indexing improve retrieval and answers, or only change the cost?", 420, "serif", 25, INK, 1.12)
    p.para(L, y + 6, "On PDFs the index shrank 32% and retrieval improved, not clearly with titles embedded. Answers did not clearly improve.", 470, size=16, lead=1.4)
    x0, scale = 830, 440                                      # px per unit of difference; zero is at x0
    y = top + 28
    p.line(x0, y + 7, x0, y + 21 * 6 + 3, INK3, 0.9)
    p.text(x0, y + 21 * 6 + 17, "0", "sans", 13.5, INK3, "middle")
    p.text(MZ, y + 21 * 6 + 21, "Filled: interval excludes zero", "sans", 14, INK3)
    p.text(R, y + 21 * 6 + 21, "one blind run", "sans", 14, INK3, "end")
    p.text(R, y, "Mizan-lite minus Standard, 95% interval", "sans", 15, INK3, "end")
    for r in RESULTS:
        if r[1] is None:
            p.text(MZ, y, r[0], "semi", 15.5, INK)
        else:
            label, n, d, lo, hi = r
            d_, lo_, hi_ = (float(v.replace("−", "-")) for v in (d, lo, hi))
            x = MZ + p.text(MZ, y, label, "sans", 15.5, INK2)
            p.text(x + 7, y, f"{n} questions" if r is RESULTS[1] else f"{n}", "sans", 14, INK3)
            p.line(x0 + lo_ * scale, y - 5, x0 + hi_ * scale, y - 5, GREEN, 2)
            clear = lo_ > 0
            p.out.append(f'<circle cx="{x0 + d_ * scale:.1f}" cy="{y - 5}" r="4.2" fill="{GREEN if clear else PAPER}" stroke="{GREEN}" stroke-width="1.8"/>')
            p.text(R, y, d, "semi" if clear else "sans", 15.5, INK if clear else INK2, "end")
        y += 21


def build(fonts: Path) -> str:
    source = (ROOT / "docs/BLIND_RESULTS_ANALYSIS.md").read_text(encoding="utf-8")
    for r in RESULTS:
        if r[1] and f"{r[2]} [{r[3]}, {r[4]}]" not in source:
            raise SystemExit(f"Not in docs/BLIND_RESULTS_ANALYSIS.md any more: {r}")
    if "72,706 → 49,619" not in source or "358 Standard / 323 Mizan-lite chunks" not in (ROOT / "README.md").read_text(encoding="utf-8"):
        raise SystemExit("The index sizes in Figure 2 no longer match docs/BLIND_RESULTS_ANALYSIS.md or README.md.")
    p = Page(Type(fonts))
    masthead(p)
    figure_1(p, specimen())
    figure_2(p, corpus_counts())
    finding(p)
    defs = "".join(f'<path id="{k}" d="{d}"/>' for k, d in p.t.defs.items() if d)
    desc = ("Figure 1: the word for three, printed with one lam-alef glyph, is extracted with a zero-width alef before the lam and reads third. "
            "Figure 2: the same retrieval pipeline run on Standard and on Mizan-lite text. Below: the research question and blind-test differences.")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">'
            f'<title id="t">Mizan: a case study in Arabic document retrieval</title><desc id="d">{escape(desc)}</desc>'
            f'<defs>{defs}</defs><rect width="{W}" height="{H}" fill="{PAPER}"/>{chr(10).join(p.out)}</svg>')


def png(svg: Path, out: Path, scale: int = 2) -> None:
    exe = next((e for e in (shutil.which("chrome"), shutil.which("google-chrome"), shutil.which("chromium"),
                            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe") if e and Path(e).exists()), None)
    if not exe:
        raise SystemExit("No Chrome or Edge found for the PNG; the SVG is written.")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        html = Path(tmp) / "p.html"
        html.write_text(f'<body style="margin:0"><img src="{svg.resolve().as_uri()}" style="display:block;width:{W}px;height:{H}px">', encoding="utf-8")
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--allow-file-access-from-files", f"--user-data-dir={tmp}/u",
                        f"--force-device-scale-factor={scale}", f"--window-size={W},{H}", f"--screenshot={out.resolve()}", html.as_uri()],
                       check=True, capture_output=True, timeout=90)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fonts", type=Path, default=ROOT / "video/composition/assets/fonts")
    ap.add_argument("--svg-only", action="store_true")
    a = ap.parse_args()
    target = ROOT / "assets/mizan-architecture.svg"
    target.parent.mkdir(exist_ok=True)
    target.write_text(build(a.fonts), encoding="utf-8", newline="\n")
    print(f"{target.relative_to(ROOT)}  {target.stat().st_size / 1024:.0f} KB")
    if not a.svg_only:
        png(target, target.with_suffix(".png"))
        print(f"{target.with_suffix('.png').relative_to(ROOT)}  {target.with_suffix('.png').stat().st_size / 1024:.0f} KB")

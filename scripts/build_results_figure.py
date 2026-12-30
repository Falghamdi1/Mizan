"""Builds assets/mizan-results.svg and .png: what the experiments found, on one page (1080 x 1350, 4:5).

    python scripts/build_results_figure.py            # SVG, then PNG (2160 x 2700)
    python scripts/build_results_figure.py --svg-only

No result is typed by hand. Every count is recomputed from the per-question records of the runs, the graders' merged report and the executed
fine-tuning notebook, all under results/ (git-ignored; the team keeps them). The build prints each number with its file and stores the same
list in the SVG's <metadata>. It stops if a filled ("clear") row no longer has an interval above zero.

Typesetting is shared with scripts/build_architecture_figure.py (outlined text, same fonts).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from build_architecture_figure import GREEN, H, INK, INK2, INK3, PAPER, W, Page, Type, png  # noqa: E402
from src.stats import paired_bootstrap  # noqa: E402

L, R = 60, 1020
SHADE = "#cfc9bb"                                             # questions both versions answered: present, not the news
LITE = "mizan-lite+repair_lam_alef"
FINAL = ROOT / "results/final_blind"
RUNS = {  # key: (file, embedding model, reranker used, titles in chunks, answerable questions)
    "main": (FINAL / "eval-20261012-162146.json", "Qwen/Qwen3-Embedding-0.6B", True, False, 69),
    "small": (FINAL / "eval-20261012-162443.json", "intfloat/multilingual-e5-small", False, False, 69),
    "large": (FINAL / "eval-20261012-162724.json", "Qwen/Qwen3-Embedding-4B", True, False, 69),
    "titles": (FINAL / "answers_blind_pdf.json", "Qwen/Qwen3-Embedding-0.6B", True, True, 69),
    "earlier": (ROOT / "results/colab_run4/lite-Qwen3-Embedding-0.6B-pdf.json", "Qwen/Qwen3-Embedding-0.6B", True, False, 77),
    "web": (FINAL / "eval-20261012-162404.json", "Qwen/Qwen3-Embedding-0.6B", True, False, 140),
}


# ---------------------------------------------------------------------------------------------------------------- evidence
def evidence() -> tuple[dict, list[str]]:
    ev, trace = {}, []
    for key, (path, model, rerank, titles, n) in RUNS.items():
        d = json.loads(path.read_text(encoding="utf-8"))
        s = d["settings"]
        if (s["embedding_model"], bool(s["reranker"]), bool(s.get("chunk_title")), s["top_k"]) != (model, rerank, titles, 4):
            raise SystemExit(f"{path.name}: settings are not the ones this figure names")
        std, lite = ({q["id"]: q["hit"] for q in d["pipelines"][p]["per_question"] if q["answerable"]} for p in ("baseline", LITE))
        if len(std) != n or std.keys() != lite.keys():
            raise SystemExit(f"{path.name}: expected {n} paired answerable questions")
        c = Counter((std[i], lite[i]) for i in std)
        mean, lo, hi, _ = paired_bootstrap(std, lite)
        ev[key] = dict(n=n, both=c[1, 1], found=c[0, 1], lost=c[1, 0], neither=c[0, 0], std=sum(std.values()), lite=sum(lite.values()),
                       diff=mean, lo=lo, hi=hi, tokens=[d["pipelines"][p]["index"]["tokens"] for p in ("baseline", LITE)])
        e = ev[key]
        trace.append(f"{key}: both {e['both']}, only repaired {e['found']}, only extracted {e['lost']}, neither {e['neither']}, n {n}, "
                     f"difference {mean:+.3f} [{lo:+.3f}, {hi:+.3f}], index tokens {e['tokens']} <- {path.relative_to(ROOT).as_posix()}")
    for corpus, n in (("pdf", 69), ("web", 140)):
        path = FINAL / f"grading_{corpus}/human_grading_report.md"
        text = path.read_text(encoding="utf-8")
        rates = [float(re.search(rf"\| `{re.escape(p)}` \| {n} \| ([\d.]+) \|", text).group(1)) for p in ("baseline", LITE)]
        lo = float(re.search(r"accuracy_answerable: \S+ \[(\S+),", text).group(1))
        ev[f"graded_{corpus}"] = dict(n=n, counts=[round(r * n) for r in rates], lo=lo)
        trace.append(f"answers graded correct, {corpus}: {ev[f'graded_{corpus}']['counts']} of {n} (rates {rates}) <- {path.relative_to(ROOT).as_posix()}")
    path = FINAL / "Mizan_Final_Colab_P5_executed_20261013.ipynb"
    text = "".join("".join(o.get("text", [])) for c in json.loads(path.read_text(encoding="utf-8"))["cells"] for o in c.get("outputs", []))
    n, a, b, lo = re.search(r"all documents \(P5\) \| (\d+) \| ([\d.]+) \| ([\d.]+) \| \S+ \[(\S+),", text).groups()
    ev["tuning"] = dict(n=int(n), counts=[round(float(a) * int(n)), round(float(b) * int(n))], lo=float(lo))
    trace.append(f"fine-tuning, right passage in top 4: {ev['tuning']['counts']} of {n} (rates {a}, {b}) <- {path.relative_to(ROOT).as_posix()}")
    for k in ("graded_pdf", "graded_web", "tuning"):
        if ev[k]["lo"] > 0:
            raise SystemExit(f"{k} now has an interval above zero; the figure calls it unclear")
    return ev, trace


# ---------------------------------------------------------------------------------------------------------------- the page
def masthead(p: Page, m: dict):
    x = L + p.text(L, 62, "Mizan", "semi", 23, INK) + 11
    p.text(x, 62, "ميزان", "serifb", 27, GREEN)
    p.text(R, 62, "Blind test results, October 2026", "sans", 22, INK2, "end")
    p.line(L, 82, R, 82, INK, 1.2)
    words = {10: "Ten", 2: "two"}
    p.text(L - 4, 183, f"{words[m['found']]} found, {words[m['lost']]} lost.", "serif", 108, INK)
    p.para(L, 232, "Each square is one question on Saudi tourism rules, searched in the raw PDF text and again "
                   "after repairing the Arabic. Did the right passage reach the top four?", 960, size=24, lead=1.38)


def squares(p: Page, m: dict):
    """All 69 questions, filled column by column; the order inside a group carries no meaning."""
    cell, step, top = 34, 42, 344
    kinds = ["both"] * m["both"] + ["lost"] * m["lost"] + ["found"] * m["found"] + ["neither"] * m["neither"]
    for i, kind in enumerate(kinds):
        x, y = L + i // 3 * step, top + i % 3 * step
        if kind == "neither":
            p.rect(x + .8, y + .8, cell - 1.6, cell - 1.6, stroke="#9b9486", sw=1.6)
        else:
            p.rect(x, y, cell, cell, {"both": SHADE, "lost": INK, "found": GREEN}[kind])
    col = lambda k: L + kinds.index(k) // 3 * step  # noqa: E731
    p.text(R - 2, top - 16, f"{m['lost']} found only before repair", "med", 22, INK, "end")
    x = col("lost") + cell / 2
    w = p.t.width(f"{m['lost']} found only before repair", "med", 22)
    p.path(f"M{R - 2 - w - 10:.1f} {top - 23}H{x:.1f}V{top - 4}", stroke=INK, sw=1.4)
    base = top + 3 * step + 40
    for k, a, b, color in (("both", "found", "both times", INK2), ("found", "found only", "after repair", GREEN), ("neither", "missed", "both times", INK2)):
        x = col(k) + (step if k == "found" and kinds.index("found") % 3 else 0)
        p.text(x, base + 6, str(m[k]), "semi", 50, color)
        p.text(x, base + 36, a, "sans", 22, color)
        p.text(x, base + 62, b, "sans", 22, color)
    x = 262
    p.text(x, base + 6, f"From {m['std']} to {m['lite']} of {m['n']} questions", "semi", 27, INK)
    p.text(x, base + 36, f"Share found up {m['diff']:.3f}, 95% interval", "sans", 22, INK2)
    p.text(x, base + 62, f"{m['lo']:+.3f} to {m['hi']:+.3f}", "sans", 22, INK2)


def disagreements(p: Page, ev: dict):
    top, x0, step, r = 616, 606, 19, 6.6
    p.line(L, top, R, top, INK, 1.2)
    p.text(L, top + 44, "The gain did not hold in every test", "serifb", 34, INK)
    p.text(x0 - 16, top + 80, "lost", "med", 21, INK, "end")
    p.text(x0 + 16, top + 80, "found", "med", 21, GREEN)
    p.text(L, top + 80, "Search model and text", "sans", 21, INK3)
    y = top + 116
    p.line(x0, y - 24, x0, y + 5 * 37 + 6, INK3, 1)
    for key, label in (("main", "Qwen3 0.6B, reranked"), ("small", "e5-small, not reranked"), ("large", "Qwen3 4B, reranked"),
                             ("titles", "0.6B, titles in each chunk"), ("earlier", "0.6B, development questions"),
                             ("web", "0.6B, clean web pages")):
        e = ev[key]
        clear = e["lo"] > 0 and round(e["lo"], 3) > 0
        if clear != (key in ("main", "small", "large")):
            raise SystemExit(f"{key}: the clear / unclear reading changed")
        x = L + p.text(L, y, label, "semi" if key == "main" else "sans", 22, INK)
        p.text(x + 9, y, f"{e['n']}", "sans", 19, INK3)
        for side, count, color in ((-1, e["lost"], INK), (1, e["found"], GREEN)):
            for i in range(count):
                cx = x0 + side * (18 + i * step)
                p.out.append(f'<circle cx="{cx:.1f}" cy="{y - 7}" r="{r}" fill="{color if clear else PAPER}" stroke="{color}" stroke-width="1.8"/>')
            p.text(x0 + side * (18 + count * step - (4 if count else 6)), y, str(count), "semi", 22, color, "end" if side < 0 else "start")
        if not clear:
            p.text(R, y, "no clear gain", "sans", 21, INK2, "end")
        y += 37


def others(p: Page, ev: dict):
    top = 952
    p.line(L, top, R, top, INK, 1.2)
    t = ev["main"]["tokens"]
    cols = (L, 392, 724)
    cut = 1 - t[1] / t[0]
    if not 0.30 < cut < 0.34:
        raise SystemExit("The index saving is no longer about a third")
    p.text(cols[0], top + 40, "Index a third smaller", "semi", 25, INK)
    for i, (n, color) in enumerate(zip(t, (INK, GREEN))):
        p.rect(cols[0], top + 58 + i * 31, 170 * n / t[0], 20, color)
        p.text(cols[0] + 180, top + 76 + i * 31, f"{n:,}", "med", 21, color)
    p.text(cols[0], top + 144, "tokens, PDFs only", "sans", 21, INK2)

    def pairs(x, title, rows, foot, after=GREEN):
        p.text(x, top + 40, title, "semi", 25, INK)
        for i, (label, (a, b), n) in enumerate(rows):
            y = top + 76 + i * 31
            xx = x + (p.text(x, y, label, "sans", 21, INK2) + 9 if label else 0)
            xx += p.text(xx, y, str(a), "med", 21, INK) + 8
            p.arrow(xx, y - 7, xx + 24, INK3, 1.5)
            xx += 32
            xx += p.text(xx, y, str(b), "med", 21, after) + 7
            p.text(xx, y, f"of {n}", "sans", 21, INK2)
        for i, s in enumerate(foot):
            p.text(x, top + 144 - 31 * (len(foot) - 1 - i), s, "sans", 21, INK2)

    pairs(cols[1], "Answers: no clear gain", [("PDFs", ev["graded_pdf"]["counts"], 69), ("Web", ev["graded_web"]["counts"], 140)],
          ["judged correct, titles on"])
    pairs(cols[2], "Fine-tuning: no clear gain", [("PDFs", ev["tuning"]["counts"], ev["tuning"]["n"])],
          ["right passage in top 4,", "before and after tuning"], after=INK)   # both arms use repaired text, so no green


def status(p: Page):
    top = 1122
    p.line(L, top, R, top, INK, 1.2)
    for x, title, lines in ((L, "Completed", ("Blind search test", "Human grading", "Fine-tuning test")),
                            (392, "Run, left undecided", ("Newer prompt versions:", "compared, but never", "graded by people")),
                            (724, "Not tested", ("Keyword search", "Scanned pages", "Other answer models"))):
        p.text(x, top + 40, title, "semi", 25, INK)
        for i, s in enumerate(lines):
            p.text(x, top + 72 + i * 29, s, "sans", 21, INK2)
    p.line(L, 1278, R, 1278)
    p.text(L, 1310, "One blind run. The team wrote the questions and graded the answers.", "sans", 19, INK2)
    p.text(R, 1310, "github.com/Falghamdi1/Mizan", "sans", 19, INK2, "end")


def build(fonts: Path) -> str:
    ev, trace = evidence()
    print("\n".join(trace))
    p = Page(Type(fonts))
    masthead(p, ev["main"])
    squares(p, ev["main"])
    disagreements(p, ev)
    others(p, ev)
    status(p)
    m = ev["main"]
    desc = (f"On {m['n']} blind questions about damaged Arabic PDFs, repairing the text found the right passage for {m['found']} more questions and lost "
            f"{m['lost']}. The gain is not clear with titles in each chunk, on an earlier question set, or on clean web pages. The PDF index is a third "
            "smaller. Graded answers and fine-tuning show no clear gain.")
    defs = "".join(f'<path id="{k}" d="{d}"/>' for k, d in p.t.defs.items() if d)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">'
            f'<title id="t">Mizan: blind test results</title><desc id="d">{escape(desc)}</desc><metadata>{escape(chr(10).join(trace))}</metadata>'
            f'<defs>{defs}</defs><rect width="{W}" height="{H}" fill="{PAPER}"/>{chr(10).join(p.out)}</svg>')


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--fonts", type=Path, default=ROOT / "video/composition/assets/fonts")
    ap.add_argument("--svg-only", action="store_true")
    a = ap.parse_args()
    target = ROOT / "assets/mizan-results.svg"
    target.write_text(build(a.fonts), encoding="utf-8", newline="\n")
    print(f"{target.relative_to(ROOT)}  {target.stat().st_size / 1024:.0f} KB")
    if not a.svg_only:
        png(target, target.with_suffix(".png"))
        print(f"{target.with_suffix('.png').relative_to(ROOT)}  {target.with_suffix('.png').stat().st_size / 1024:.0f} KB")

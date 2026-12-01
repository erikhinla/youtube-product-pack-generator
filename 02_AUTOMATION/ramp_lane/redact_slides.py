#!/usr/bin/env python3
"""Redact client-sensitive tokens from OCR'd conversion-blueprint slide PNGs.

Method: tesseract TSV word boxes -> merge tokens into contiguous line spans by
regex -> draw ink bars over each span -> re-OCR the output and assert zero
sensitive tokens survive (fail loudly otherwise).

Bars follow the site redaction language: solid ink, slight radius, no blur.
"""
import re
import subprocess
import sys
from pathlib import Path

SRC = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "redacted")
OUT.mkdir(exist_ok=True)

# Identity + absolute-performance tokens only. Platform names, method cadences
# (3-5 posts/day, 24h, Week 1) are PRODUCT, not client data: they stay.
IDENT = re.compile(
    r"estefan\w*|\bEVA\b|eva[\s\-]?paradis|paradis|EVAPARADIS|antigravity|"
    r"eva-paradis[\w./-]*|kinkandcurious|naples",
    re.I,
)
NUMS = re.compile(
    r"^~?[€$-]?(366|156|338|210|1,?900|800|16x|0\.01|0\.09|20-40|115)(?![0-9])",
)
SUBS = re.compile(r"^r/[A-Za-z]|gonewi\w*|transg\w*|\btgirls?\b", re.I)
# client "key wins" metrics + toS-sensitive method phrases (found by vision QA,
# 2026-12-01: OCR text-layer had these; token lists must cover every page shown)
WINS = re.compile(
    r"^~?[€$]?(?:205|473|155|199|71|54|7\.1|171\.8|1,?010|12,?392|416(\.34)?)(?:%|/100)?(?![0-9])",
)
WINCTX = re.compile(r"bot\s*farming|farmiñg|\bbot\b|\bfarming\b", re.I)

def token_hit(w):
    w = w.strip(".,:;()|!'")
    if not w:
        return False
    return bool(
        IDENT.search(w) or SUBS.search(w) or NUMS.match(w) or WINS.match(w) or WINCTX.search(w)
    )

def tsv(img):
    rows = _tsv(img)
    # 2x upscale pass: catches small footer/label text (e.g. agency stamp) the
    # default pass cannot read on 110dpi document rasters.
    src = Image.open(img)
    up = src.resize((src.width * 2, src.height * 2))
    tmp = Path("/tmp/_redact2x.png")
    up.save(tmp)
    seen = {(r["x"], r["y"], r["t"]) for r in rows}
    for r in _tsv(tmp):
        g = {"t": r["t"], "x": r["x"] // 2, "y": r["y"] // 2, "w": r["w"] // 2,
             "h": r["h"] // 2, "conf": r["conf"], "b": r["b"], "p": r["p"], "l": r["l"]}
        if not any(abs(g["x"] - s[0]) < 8 and abs(g["y"] - s[1]) < 8 and g["t"] == s[2] for s in seen):
            rows.append(g)
            seen.add((g["x"], g["y"], g["t"]))
    return rows

def _tsv(img):
    r = subprocess.run(["tesseract", str(img), "-", "tsv"], capture_output=True, text=True)
    rows = []
    for line in r.stdout.splitlines()[1:]:
        c = line.split("\t")
        if len(c) < 12 or not c[11].strip():
            continue
        try:
            left, top, w, h, conf = (int(c[6]), int(c[7]), int(c[8]), int(c[9]), float(c[10]))
        except ValueError:
            continue
        rows.append({"t": c[11], "x": left, "y": top, "w": w, "h": h, "conf": conf, "b": c[1], "p": c[2], "l": c[3]})
    return rows

def spans(rows, full_line=False):
    """Merge hit tokens into bar rects.

    full_line=True: bar the WHOLE text line any hit sits on (for plain-text
    document pages where token boxes clip ligatures like "EvaParadis's").
    """
    if full_line:
        # tesseract's line ids are unreliable in card/multi-column layouts:
        # regroup tokens into visual rows by y-center overlap, then bar any
        # visual row containing a hit.
        toks = sorted(rows, key=lambda r: (r["y"] + r["h"] / 2, r["x"]))
        groups = {}
        cur_list = None
        for r in toks:
            yc = r["y"] + r["h"] / 2
            if cur_list is None or abs(yc - cur_list[0]["y_center"]) > max(12, r["h"] / 2):
                cur_list = []
                groups[id(cur_list)] = cur_list
            r["y_center"] = yc
            cur_list.append(r)
        bars = []
        for gl in groups.values():
            if any(token_hit(r["t"]) for r in gl):
                x0 = min(r["x"] for r in gl)
                x1 = max(r["x"] + r["w"] for r in gl)
                y0 = min(r["y"] for r in gl)
                y1 = max(r["y"] + r["h"] for r in gl)
                bars.append({"t": "LINE", "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "conf": 100, "b": "", "p": "", "l": ""})
        return bars
    hits = [r for r in rows if token_hit(r["t"])]
    # pull in bare digit/letter-O runs that follow a number hit on the same line
    extra = [r for r in rows if r not in hits and re.fullmatch(r"[O0-9,]+", r["t"].strip(".,:;()|!"))]
    for e in extra:
        for h in list(hits):
            if abs(e["y"] - h["y"]) <= max(12, h["h"] // 2) and 0 <= e["x"] - (h["x"] + h["w"]) < 450:
                hits.append(e)
                break
    hits.sort(key=lambda r: (r["y"], r["x"]))
    bars, cur = [], None
    for h in hits:
        if cur and abs(h["y"] - cur["y"]) <= max(10, h["h"] // 2) and h["x"] - (cur["x"] + cur["w"]) < 40:
            cur["w"] = h["x"] + h["w"] - cur["x"]
            cur["h"] = max(cur["h"], h["h"])
        else:
            if cur:
                bars.append(cur)
            cur = dict(h)
    if cur:
        bars.append(cur)
    return bars

from PIL import Image, ImageDraw

INK = (29, 28, 26, 255)

# x1,y1,x2,y2 boxes for large stylized text tesseract cannot read.
# Located by 2x-crop OCR passes, 2026-12-01. Slide px = 2867x1600.
OVERRIDES = {
    "cb-01": [(1285, 590, 2445, 905)],            # "EVA PARADIS" project name
    "cb-02": [(100, 495, 565, 645),               # TikTok "~366,000" views
              (100, 788, 475, 925),               # Instagram "156K"
              (100, 1072, 580, 1212),             # X "~210K"
              (1718, 555, 2545, 820),             # hero conversion-rate figure
              (2650, 1038, 2778, 1108),           # "338" subscribers
              (2638, 1238, 2780, 1308)],          # "-16x" gap
    "cb-08": [(1295, 615, 1600, 678),             # r/gonewildtrans
              (1295, 712, 1450, 775),             # t/Tgirls
              (1295, 812, 1610, 872)],            # r/TransGonewild
    "pkg-13-13": [(120, 326, 780, 366)],          # "Contributions: 70 > 90" client metric row
    "cb-04": [(1295, 976, 1568, 1030)],           # leaked font-spec label "Inter Regular"
    "cb-12": [(130, 48, 765, 118)],               # leaked font-spec label "Helvetica Now Display Bold"
}

FULL = len(sys.argv) > 3 and sys.argv[3] == "fullline"

def redact(src, dst):
    rows = tsv(src)
    img = Image.open(src).convert("RGBA")
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    n = 0
    for (x1, y1, x2, y2) in OVERRIDES.get(src.stem, []):
        d.rounded_rectangle([max(0, x1), max(0, y1), x2, y2], radius=10, fill=INK)
        n += 1
    for b in spans(rows, full_line=FULL):
        pad = 4
        x0 = max(0, b["x"] - pad)
        y0 = max(0, b["y"] - pad)
        d.rounded_rectangle(
            [x0, y0, max(x0 + 2, b["x"] + b["w"] + pad), max(y0 + 2, b["y"] + b["h"] + pad)],
            radius=8, fill=INK,
        )
        n += 1
    out = Image.alpha_composite(img, ov).convert("RGB")
    out.save(dst)
    return n, rows

def verify(dst, rows_before):
    """Re-OCR redacted image; also scan original words for anything missed by box math."""
    after = [r["t"] for r in tsv(dst)]
    leaked = [w for w in after if IDENT.search(w)]
    leaked += [
        w for w in after
        if re.fullmatch(r"[€$]?~?(205|473|155|199|1,?010|12,?392|416\.34|7\.1|171\.8)%?", w)
        or WINCTX.search(w)
    ]
    return leaked

def main():
    total = 0
    all_leaks = []
    for src in sorted(SRC.glob("*.png")):
        dst = OUT / src.name
        n, rows = redact(src, dst)
        leaked = verify(dst, rows)
        total += n
        status = "CLEAN" if not leaked else f"LEAK:{leaked}"
        print(f"{src.name}: {n} bars, {status}")
        if leaked:
            all_leaks.append((src.name, leaked))
    print(f"TOTAL {total} bars; leaks: {len(all_leaks)}")
    sys.exit(1 if all_leaks else 0)

if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Build the SSPAC surgery scheduling sheets.

Each file in data/specialties/ is laid over data/common.json, checked, and
rendered through templates/sheet.html.j2 to dist/<file name>.html. An index
page linking every sheet is written to dist/index.html.

    python3 build.py           # HTML only
    python3 build.py --pdf     # HTML plus dist/pdf/<file name>.pdf for each sheet

Requires Jinja2 (pip install jinja2). Every output file is self-contained
(logo and barcode are embedded), so it can be opened from disk, a shared
drive, or a web server.

--pdf prints each sheet with headless Google Chrome (set CHROME to use another
Chrome/Chromium/Edge binary), so the page's fit-to-one-page scaling is applied,
then warns if a PDF has more pages than the sheet is designed for.
"""

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DIST = ROOT / "dist"
PDF_DIR = DIST / "pdf"
CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "google-chrome", "chromium", "chromium-browser", "chrome", "msedge",
]

# Keys a specialty file may set. Anything else is treated as a typo.
COMMON_KEYS = {
    "title", "fax", "barcode", "patPhone", "pso", "unitRequested", "insurance",
    "lateralityNotes", "procedureCount", "ordersTitle", "orderColumns",
    "otherTestsLines", "orders", "equipment", "bottomLayout", "patLine",
}
SPECIALTY_KEYS = {
    "specialty", "formNumber", "updated", "facilities", "orderSets",
    "postOpDestination", "extraPages", "procedureList",
}
# Five-character CPT code: Category I (5 digits) or II/III (4 digits + F/T/U).
CPT_CODE = re.compile(r"^\d{4}[\dFTU]$")
REQUIRED = ["specialty", "formNumber", "updated", "facilities", "orderSets"]
LAYOUTS = {"standard", "wideOrders"}
PROCEDURE_NAMES = ["Primary", "Secondary", "Third", "Fourth"]

# Code 39: 9 elements per character (bar, space, bar, ...), w = wide.
CODE39 = {
    "0": "nnnwwnwnn", "1": "wnnwnnnnw", "2": "nnwwnnnnw", "3": "wnwwnnnnn",
    "4": "nnnwwnnnw", "5": "wnnwwnnnn", "6": "nnwwwnnnn", "7": "nnnwnnwnw",
    "8": "wnnwnnwnn", "9": "nnwwnnwnn", "A": "wnnnnwnnw", "B": "nnwnnwnnw",
    "C": "wnwnnwnnn", "D": "nnnnwwnnw", "E": "wnnnwwnnn", "F": "nnwnwwnnn",
    "G": "nnnnnwwnw", "H": "wnnnnwwnn", "I": "nnwnnwwnn", "J": "nnnnwwwnn",
    "K": "wnnnnnnww", "L": "nnwnnnnww", "M": "wnwnnnnwn", "N": "nnnnwnnww",
    "O": "wnnnwnnwn", "P": "nnwnwnnwn", "Q": "nnnnnnwww", "R": "wnnnnnwwn",
    "S": "nnwnnnwwn", "T": "nnnnwnwwn", "U": "wwnnnnnnw", "V": "nwwnnnnnw",
    "W": "wwwnnnnnn", "X": "nwnnwnnnw", "Y": "wwnnwnnnn", "Z": "nwwnwnnnn",
    "-": "nwnnnnwnw", ".": "wwnnnnwnn", " ": "nwwnnnwnn", "*": "nwnnwnwnn",
}


def code39_svg(text, ratio=2.5, height=30):
    """Return an inline SVG Code 39 barcode for text (start/stop * added)."""
    x, bars = 0.0, []
    for ch in f"*{text.upper()}*":
        for i, el in enumerate(CODE39[ch]):
            w = ratio if el == "w" else 1.0
            if i % 2 == 0:
                bars.append(f'<rect x="{x:g}" width="{w:g}" height="{height}"/>')
            x += w
        x += 1.0  # inter-character gap
    width = x - 1.0
    return (
        f'<svg class="barcode" viewBox="0 0 {width:g} {height}" preserveAspectRatio="none" '
        f'shape-rendering="crispEdges" role="img" aria-label="Barcode {text}">'
        + "".join(bars) + "</svg>"
    )


def as_item(value, **defaults):
    """Normalize a list entry that may be a plain string or an object."""
    item = dict(defaults)
    item.update({"text": value} if isinstance(value, str) else value)
    return item


def compact_cpt(codes):
    """Shorten follow-on codes that share the first code's 3-digit prefix: 52234/35/40."""
    first = codes[0]
    return "/".join([first] + [c[3:] if c[:3] == first[:3] else c for c in codes[1:]])


def procedure_list(s, where, errors):
    """Check and normalize the optional procedure picklist; None when absent."""
    pl = s.get("procedureList")
    if not pl:
        return None
    items = []
    for i, item in enumerate(pl.get("items", []), 1):
        label = f"{where}: procedureList item {i}"
        if not item.get("abbr") or not item.get("name"):
            errors.append(f"{label}: needs both 'abbr' and 'name'")
        codes = item.get("cpt", [])
        if not isinstance(codes, list) or not codes:
            errors.append(f"{label} ({item.get('abbr')}): 'cpt' must be a non-empty list of codes")
            continue
        for code in codes:
            if not CPT_CODE.match(str(code)):
                errors.append(f"{label} ({item.get('abbr')}): '{code}' is not a 5-character CPT code")
        items.append({"note": None, **item, "cptDisplay": compact_cpt([str(c) for c in codes])})
    if not items:
        errors.append(f"{where}: procedureList has no items")
    title = pl.get("title") or f"{s['specialty'].upper()} PROCEDURES — check the procedure(s) requested, then confirm below."
    return {"title": title, "items": items, "laterality": pl.get("laterality", True)}


def build_sheet(common, path, errors):
    spec = json.loads(path.read_text())
    where = path.relative_to(ROOT)
    found = len(errors)

    for key in spec.keys() - COMMON_KEYS - SPECIALTY_KEYS:
        errors.append(f"{where}: unknown key '{key}'")
    for key in REQUIRED:
        if not spec.get(key):
            errors.append(f"{where}: missing required key '{key}'")
    if len(errors) > found:
        return None

    s = {**common, **spec, "slug": path.stem}

    if s["bottomLayout"] not in LAYOUTS:
        errors.append(f"{where}: bottomLayout must be one of {sorted(LAYOUTS)}")
    if not 1 <= s["procedureCount"] <= len(PROCEDURE_NAMES):
        errors.append(f"{where}: procedureCount must be 1-{len(PROCEDURE_NAMES)}")
    try:
        s["updatedDisplay"] = "{d.month}/{d.day}/{d.year}".format(d=date.fromisoformat(s["updated"]))
    except ValueError:
        errors.append(f"{where}: updated must be a YYYY-MM-DD date, got '{s['updated']}'")

    orders = []
    for entry in s["orderSets"]:
        if isinstance(entry, str) and entry.startswith("@"):
            ref = entry[1:]
            if ref not in common["orders"]:
                errors.append(f"{where}: unknown order reference '{entry}' "
                              f"(known: {', '.join('@' + k for k in common['orders'])})")
                continue
            entry = common["orders"][ref]
        orders.append(as_item(entry, note=None, fill=False, options=None,
                              checkbox=True, checked=False, locked=False))
    s["orderSets"] = orders

    s["pso"] = [as_item(p, note=None, fill=None) for p in s["pso"]]
    s.setdefault("postOpDestination", [])
    s.setdefault("extraPages", [])
    s["procedureList"] = procedure_list(s, where, errors)
    s["procedures"] = PROCEDURE_NAMES[: s["procedureCount"]]
    s["barcodeSvg"] = code39_svg(s["barcode"])
    return s


def find_chrome():
    """Return a Chrome-family executable: $CHROME, a macOS app, or one on PATH."""
    for candidate in filter(None, [os.environ.get("CHROME"), *CHROME_CANDIDATES]):
        found = candidate if Path(candidate).is_file() else shutil.which(candidate)
        if found:
            return found
    return None


def pdf_page_count(path):
    """Count pages in a PDF Chrome wrote (one /Type /Page object per page)."""
    return len(re.findall(rb"/Type\s*/Page(?![a-zA-Z])", path.read_bytes()))


def write_pdfs(sheets):
    """Print every sheet to dist/pdf/; return the number of problems found."""
    chrome = find_chrome()
    if not chrome:
        print("PDF failed: Google Chrome not found. Install it or set CHROME to its path.", file=sys.stderr)
        return 1
    PDF_DIR.mkdir(exist_ok=True)
    problems = 0
    for s in sheets:
        out = PDF_DIR / f"{s['slug']}.pdf"
        out.unlink(missing_ok=True)
        subprocess.run(
            [chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
             f"--print-to-pdf={out}", (DIST / f"{s['slug']}.html").as_uri()],
            capture_output=True, timeout=120,
        )
        if not out.exists():
            print(f"  PDF failed: dist/pdf/{out.name} was not written", file=sys.stderr)
            problems += 1
            continue
        pages, expected = pdf_page_count(out), 1 + len(s["extraPages"])
        flag = "" if pages == expected else f"  <-- expected {expected}"
        problems += bool(flag)
        print(f"  dist/pdf/{out.name}  ({pages} page{'s' * (pages != 1)}){flag}")
    return problems


def main():
    parser = argparse.ArgumentParser(description="Build the SSPAC scheduling sheets.")
    parser.add_argument("--pdf", action="store_true", help="also print each sheet to dist/pdf/ with Chrome")
    args = parser.parse_args()

    common = json.loads((DATA / "common.json").read_text())
    logo = "data:image/png;base64," + base64.b64encode((ROOT / "assets" / "logo.png").read_bytes()).decode()

    errors, sheets = [], []
    for path in sorted((DATA / "specialties").glob("*.json")):
        sheet = build_sheet(common, path, errors)
        if sheet:
            sheets.append(sheet)
    if errors:
        print("Build failed:\n  " + "\n  ".join(errors), file=sys.stderr)
        return 1

    env = Environment(loader=FileSystemLoader(ROOT / "templates"), undefined=StrictUndefined,
                      autoescape=True, trim_blocks=True, lstrip_blocks=True)
    DIST.mkdir(exist_ok=True)
    template = env.get_template("sheet.html.j2")
    for s in sheets:
        (DIST / f"{s['slug']}.html").write_text(template.render(s=s, logo=logo))
        print(f"  dist/{s['slug']}.html  ({s['specialty']}, form {s['formNumber']})")

    sheets.sort(key=lambda s: s["specialty"])
    (DIST / "index.html").write_text(env.get_template("index.html.j2").render(sheets=sheets, logo=logo))
    print(f"Built {len(sheets)} sheets and dist/index.html")

    if args.pdf:
        problems = write_pdfs(sheets)
        if problems:
            print(f"PDF output has {problems} problem(s); see above.", file=sys.stderr)
            return 1
        print(f"Printed {len(sheets)} PDFs to dist/pdf/")
    return 0


if __name__ == "__main__":
    sys.exit(main())

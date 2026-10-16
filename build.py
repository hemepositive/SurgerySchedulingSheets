#!/usr/bin/env python3
"""Build the SSPAC surgery scheduling sheets.

Each file in data/specialties/ is laid over data/common.json, checked, and
rendered through templates/sheet.html.j2 to dist/<file name>.html. An index
page linking every sheet is written to dist/index.html.

    python3 build.py

Requires Jinja2 (pip install jinja2). Every output file is self-contained
(logo and barcode are embedded), so it can be opened from disk, a shared
drive, or a web server.
"""

import base64
import json
import sys
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DIST = ROOT / "dist"

# Keys a specialty file may set. Anything else is treated as a typo.
COMMON_KEYS = {
    "title", "fax", "barcode", "patPhone", "pso", "unitRequested", "insurance",
    "lateralityNotes", "procedureCount", "ordersTitle", "orderColumns",
    "otherTestsLines", "orders", "equipment", "bottomLayout", "patLine",
}
SPECIALTY_KEYS = {
    "specialty", "formNumber", "updated", "facilities", "orderSets",
    "postOpDestination", "extraPages",
}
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
    s["procedures"] = PROCEDURE_NAMES[: s["procedureCount"]]
    s["barcodeSvg"] = code39_svg(s["barcode"])
    return s


def main():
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
    return 0


if __name__ == "__main__":
    sys.exit(main())

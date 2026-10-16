# SSPAC Surgery Scheduling Sheets

HTML versions of the Surgery Scheduling and Pre-Admission Center sheets in
`Original-Surgery-Scheduling-Sheets/`. One template renders every specialty;
each specialty's differences live in a small JSON file.

```sh
python3 build.py         # HTML only; needs Jinja2: pip install jinja2
python3 build.py --pdf   # HTML plus a PDF of every sheet in dist/pdf/
```

Output goes to `dist/` (one self-contained `.html` per specialty plus
`index.html`). The PDFs in `dist/pdf/` are what gets sent to users.

`--pdf` prints with headless Google Chrome (set `CHROME` to use a different
Chrome, Chromium or Edge executable): US Letter, no browser header/footer,
fit-to-one-page scaling applied. It warns, and exits with an error, if a PDF has
more pages than the sheet is designed for (1, plus any `extraPages`).

Printing by hand from Chrome's print dialog instead: Margins *Default*,
Scale *100%*, Headers and footers *off*, Background graphics *on*.

## Layout

| Path | Purpose |
|---|---|
| `data/common.json` | Defaults shared by every sheet |
| `data/specialties/*.json` | One file per specialty; the file name becomes the output name |
| `templates/sheet.html.j2` | The sheet template (HTML + print CSS) |
| `templates/index.html.j2` | The index page |
| `assets/logo.png` | Logo, taken from the original PDFs |
| `build.py` | Merges, checks, renders; also draws the Code 39 `PHYORD` barcode |

## Specialty file keys

Required: `specialty`, `formNumber`, `updated` (YYYY-MM-DD), `facilities`, `orderSets`.

Any key from `common.json` can be overridden. The ones that vary today:

| Key | Default | Notes |
|---|---|---|
| `pso` | 4 standard options | `[]` hides the PSO block. Items are text or `{ "text", "note", "fill" }` |
| `unitRequested` | `true` | Unit Requested line under the PSO block |
| `insurance` | `["Primary", "Secondary"]` | `[]` hides the insurance lines |
| `lateralityNotes` | 3 standard lines | |
| `procedureCount` | `2` | Up to 4 |
| `ordersTitle` | `Implement the Following` | |
| `orderColumns` | `1` | |
| `otherTestsLines` | `2` | `0` hides Other Tests |
| `equipment` | C-ARM, EEG, Prosthesis, SSEP, Jackson table, Nuclear Medicine | Replaces the whole list |
| `bottomLayout` | `standard` | `wideOrders` = Endoscopy layout |
| `patLine` | `true` | "Please call … for Pre-Admission Testing" line |
| `postOpDestination` | none | e.g. `["Phase 2", "Obs Unit", "Floor"]` |
| `extraPages` | none | Extra pages; `medicationOrders` is the only type (Ophthalmic page 2) |
| `procedureList` | none | Procedures picklist box shown above Permit/Primary Procedure; see below |

### Procedure list

```json
"procedureList": {
  "title": "optional; defaults to \"<SPECIALTY> PROCEDURES — check the procedure(s) requested, then confirm below.\"",
  "laterality": true,
  "items": [
    { "abbr": "TURBT", "name": "Transurethral Resection of Bladder Tumor", "cpt": ["52234", "52235", "52240"], "note": "optional" }
  ]
}
```

- `cpt` is a list of full 5-character codes. The sheet prints follow-on codes that
  share the first code's 3-digit prefix in short form: `52234/35/40`.
- `laterality: false` hides the "Laterality (checked procedure)" row.
- Items fill the two columns left to right, top to bottom.
- Every page prints on one sheet of paper. A page taller than the printable area
  (for example, one with a long procedure list) is scaled down just enough to fit;
  the toolbar shows the scale, e.g. "Prints at 90% to fit on one page".

### Order sets

Each entry is one of:

- a reference to a shared order in `common.json`: `"@anes"`, `"@surgeonOrders"`,
  `"@capsConsult"`, `"@noMultimodal"`
- plain text: `"GYN Periop Hospital Phased"`
- an object:
  - `checked` / `locked`: pre-marked X that can't be unchecked
  - `note`: text after the order name
  - `options`: `{ "type": "radio" | "checkbox", "items": [...] }` for a sub-choice
  - `fill: true`: adds a write-in line
  - `checkbox: false`: no checkbox

The build stops with a message on unknown keys, bad dates, or unknown `@` references.

---
name: realink-pdf
description: Generate offline pure-vector handwritten PDFs (notes, math derivations, lab reports, and PDF form overlays) using the user's own real handwriting exemplars with incremental missing-glyph supplement sheets and automated QA verification.
---

# RealInk PDF — Personal Handwriting Vector Engine Skill

Use this skill whenever the user wants to render Chinese/English notes, mathematical derivations, or structured lab reports onto ruled paper or existing PDF templates in their **own real handwriting**, using the local offline `realink` CLI.

## Core Principles

1. **100% Local & Private**: Personal handwriting photos and profiles live under `~/.realink-pdf/profiles/<name>` (never commit them into Git repositories).
2. **Real-Photo First, Incremental Supplement Loop**:
   - Always check real-photo Han character coverage reported by `realink render` / `realink overlay`.
   - Whenever unseen characters fall back to the stroke model, present the auto-generated fiducial supplement sheet (`*_supplement.pdf` + `*_supplement.sheet.json`) to the user so they can hand-write only the missing characters, snap a photo, and ingest them with `realink extract`.
   - Never fabricate or fake experimental data when filling lab report templates; leave unmeasured fields blank unless the user provides actual readings.
3. **Strict Evidence-Backed QA**:
   - Always pass `--verify --qa-dir <dir>` on render/overlay.
   - Visually inspect the generated 200 DPI QA PNG pages (`<qa-dir>/*.png`) to confirm zero text overflow, clean stacked fractions, natural spacing, and intact page layout before delivering the PDF and its SHA-256 checksum.

## Step-by-Step Workflow

### 1. Check Environment & Profile Status

```bash
realink profile status --profile default
```

- If `medians_file` is `null` and the user will render unseen Chinese characters, run once to cache MakeMeAHanzi stroke centerlines locally:
  ```bash
  realink init-assets
  ```

### 2. Ingest New Handwriting Photos (When User Provides a Completed Sheet)

If the user sends a photo of a completed fiducial supplement sheet:

```bash
realink extract \
  --photo /path/to/photo.jpg \
  --meta /path/to/sheet.sheet.json \
  --profile default \
  --qa-contact /path/to/qa/extracted_contact.png
```

Inspect `extracted_contact.png` to verify clean glyph cropping and check whether the personal stroke style model (`style-model.json`) was automatically refitted.

### 3. Prepare Structured Input Content

#### Mode A: Ruled / Grid / Blank Paper (`realink render`)
Write a clean UTF-8 Markdown file supporting:
- `# Title`, `## Section`, paragraphs, `- bullet` items, and Markdown `| col | col |` tables (rendered as hand-ruled vector tables).
- Inline LaTeX sugar or native RealInk math markup:
  - Stacked fractions: `\frac{L\lambda}{2b}` or `[[Lλ|2b]]`
  - Radicals: `\sqrt{x+1}`, `\sqrt{\frac{a}{b}}` or `√(x+1)`, `√[[[a|b]]]`
  - Summations, superscripts, subscripts, overbar: `\sum_{i=1}^{n}`, `x^{2}`, `x_{i}`, `\bar{X}`
  - Math symbols & Greek: `\pm`, `\times`, `\approx`, `\leq`, `\geq`, `\to`, `\infty`, `\lambda`, `\mu`, `\sigma`, `\Delta`, `\Phi`, `\rho`, `\varepsilon`, `\chi`, `\pi`, `\theta`

Run render + verification:

```bash
realink render notes.md -o output/notes_handwritten.pdf \
  --profile default \
  --paper lined-red \
  --backend auto \
  --supplement auto \
  --verify \
  --qa-dir qa/
```

#### Mode B: Existing PDF Template Overlay (`realink overlay`)
Create a JSON spec mapping text fields onto page coordinates `(x, y_top, width, size, line_height)`:

```json
{
  "template_pdf": "blank_template.pdf",
  "title": "Lab Report",
  "fields": [
    {
      "page": 1,
      "x": 96,
      "y_top": 185,
      "width": 410,
      "size": 12.0,
      "line_height": 23.5,
      "text": "由 $D = \\frac{L\\lambda}{2b}$ 得测量结果。"
    }
  ]
}
```

Run overlay + verification:

```bash
realink overlay spec.json -o output/report_handwritten.pdf \
  --profile default \
  --verify \
  --qa-dir qa/
```

### 4. Inspect QA & Report Back Clearly

Always report to the user:
1. Output PDF path, page count, vector backend (`potrace` or `builtin`), and **SHA-256** checksum from the QA report.
2. **Real-photo Han coverage** (`real_photo_han / total_unique_han` and percentage).
3. If `fallback_han > 0`, provide the path to `*_supplement.pdf` (and keep `*_supplement.sheet.json` next to it) so the user can hand-write those missing characters and re-render for 100% authentic handwriting.
4. Any visual issues spotted in the 200 DPI QA PNGs (fix layout before finalizing).

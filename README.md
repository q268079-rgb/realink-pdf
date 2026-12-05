# realink-pdf

[![CI](https://github.com/q268079-rgb/realink-pdf/actions/workflows/ci.yml/badge.svg)](https://github.com/q268079-rgb/realink-pdf/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/q268079-rgb/realink-pdf)](https://github.com/q268079-rgb/realink-pdf/releases/latest)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Offline personal handwriting vector PDF engine with incremental missing-glyph sheets, Chinese/math typesetting, and AI Agent Skill.**

[简体中文文档 (README.zh-CN.md)](README.zh-CN.md) · [Agent Skill (`SKILL.md`)](skills/realink-pdf/SKILL.md) · [Changelog](CHANGELOG.md) · [Third-Party Notices](THIRD_PARTY_NOTICES.md)

![realink-pdf Pure-Vector Demo & 400% Zoom](docs/assets/demo-vector-zoom.png)

---

## Why `realink-pdf`?

Most open-source handwriting tools fall into two buckets:
- **Font simulators** (`Handright`, `PDF_HandWrite`, etc.) perturb public `.ttf` fonts into **raster bitmaps** — they do not look like *your* handwriting, repeat identical glyphs, blur when printed, and struggle with stacked math formulas.
- **Photo-to-`.ttf` makers** (`handwriting-pdf`, `draw-your-font`, `handwrite`) work great for 26 English letters, but fail for Chinese — nobody wants to hand-write 3,500+ characters up front before printing page one.

`realink-pdf` bridges the gap with a **100% offline, CPU-only, MIT-licensed** workflow:

1. **Incremental Real-Handwriting Loop (No 3,500-Char Setup)**  
   Start immediately even with a handful of real samples. Unseen Chinese characters automatically fall back to a **17-feature personal pen-style ridge model** fitted onto **MakeMeAHanzi** stroke centerlines, and every render automatically exports a printable **Fiducial Supplement Sheet** containing *only the missing characters from that document*. Hand-write them, snap a phone photo, and run `realink extract` to permanently upgrade them to your real ink.
2. **4-Corner Fiducial Auto Perspective Extraction**  
   Every supplement sheet embeds 4 concentric finder squares plus a `.sheet.json` coordinate map. OpenCV automatically detects the markers, rectifies perspective skew and lighting gradients, crops each box, and ingests multiple exemplars per character into an isolated local profile (`~/.realink-pdf/profiles/<name>`).
3. **Pure Vector Cubic Bézier PDF + Searchable Layer (Zero Raster Images)**  
   Each ink mask is traced into closed cubic Bézier vector paths (via optional external `potrace` CLI or the built-in MIT OpenCV cubic Bézier tracer), remaining razor-sharp at 400%+ zoom and print DPI while embedding an invisible searchable UTF-8 text layer.
4. **Chinese Typography + STEM Math Primitives + PDF Template Overlay**  
   - `jieba` word-aware kerning (tighter intra-word, looser inter-word), SDF pen-width normalization, 6-mode organic glyph warping, and natural baseline wave wobble.
   - Native stacked fractions (`\frac{a}{b}` / `[[a|b]]`), radicals (`\sqrt{x}`), summations (`\sum_{i=1}^{n}`), superscripts/subscripts, Greek letters, hand-drawn Markdown tables, ruled/grid/blank A4 paper, and pure-vector **existing PDF template overlays**.
5. **Native AI Agent Skill**  
   Ships with [`skills/realink-pdf/SKILL.md`](skills/realink-pdf/SKILL.md) for **Antigravity, Codex, Claude Code, and Gemini CLI** — completely local and free, with zero cloud API uploads.

---

## Quick Start (3 Minutes)

### 1. Install

```bash
git clone https://github.com/q268079-rgb/realink-pdf.git
cd realink-pdf
pip install -e .
```

*(Optional)* Install `potrace` CLI for Potrace vectorization (`sudo apt install potrace` / `brew install potrace`). Without `potrace`, `realink-pdf` automatically uses its built-in MIT OpenCV cubic Bézier backend.

### 2. Cache Open-Source Stroke Centerlines (Once)

```bash
realink init-assets
```

This downloads MakeMeAHanzi `graphics.txt` (Arphic Public License) into `~/.realink-pdf/assets/`. Pass `--with-font` to also cache LXGW WenKai (OFL).

### 3. Run the Privacy-Safe Offline Demo

```bash
realink demo -o demo_out
```

Inspect `demo_out/demo_handwritten.pdf`, `demo_out/demo_supplement.pdf`, and `demo_out/qa/demo-1.png`.

### 4. Render Your Own Markdown + Math Notes

```bash
realink render examples/math-notes.md -o out/notes.pdf \
  --profile me \
  --paper lined-red \
  --verify \
  --qa-dir out/qa
```

### 5. Complete the Incremental Supplement Loop

When `render` reports unseen characters, print `out/notes_supplement.pdf`, write inside the gray boxes with your pen, take a phone photo keeping all 4 black corner squares visible, and run:

```bash
realink extract \
  --photo photo.jpg \
  --meta out/notes_supplement.sheet.json \
  --profile me \
  --qa-contact out/qa/extracted.png
```

Then re-run `realink render` — your real-photo coverage climbs immediately and your personal stroke model auto-refits once you have 6+ Han characters!

---

## PDF Template Overlay Mode

Stamp pure-vector handwriting onto an existing blank PDF form or lab template without rasterizing the template:

```bash
realink overlay examples/template-overlay.json -o out/filled_form.pdf \
  --profile me \
  --verify \
  --qa-dir out/qa
```

See [`examples/template-overlay.json`](examples/template-overlay.json) for the field coordinate schema.

---

## Using as an AI Agent Skill

Copy or symlink `skills/realink-pdf/` into your agent's skills directory (Antigravity, Codex, Claude Code, or Gemini CLI). The agent will automatically:
1. Check `realink profile status` and cache assets if needed;
2. Format structured Markdown/LaTeX or template overlay specs;
3. Render with `--verify --qa-dir` and visually inspect the 200 DPI QA PNGs;
4. Hand you `*_supplement.pdf` for any missing characters and ingest your photo via `realink extract`.

---

## CLI Reference

| Command | Description |
| --- | --- |
| `realink init-assets [--with-font]` | Download MakeMeAHanzi `graphics.txt` (+ optional LXGW WenKai font) to local cache |
| `realink profile status\|fit [--profile NAME]` | Inspect glyph coverage/stats or refit the personal pen-style ridge model |
| `realink sheet --chars "..." -o sheet.pdf` | Generate a printable A4 4-corner fiducial handwriting collection sheet + `.sheet.json` |
| `realink extract --photo IMG --meta JSON` | Auto perspective-rectify a photographed sheet, crop glyphs, and ingest into a profile |
| `realink render INPUT.md -o OUT.pdf` | Render Markdown + LaTeX/math + tables onto lined/grid/blank A4 pure-vector PDF |
| `realink overlay SPEC.json -o OUT.pdf` | Overlay pure-vector handwriting onto an existing PDF template |
| `realink verify OUT.pdf [--qa-dir DIR]` | Verify page size, zero-raster guarantee, vector path density, text layer, and SHA-256 |
| `realink demo -o DIR` | Run a self-contained synthetic demo with full QA verification |

---

## Privacy & Responsible Use

- **Local-First Privacy**: Personal handwriting profiles are stored outside the repository (`~/.realink-pdf/profiles/<name>`) and ignored by `.gitignore`. Never commit personal photos, proprietary fonts, or private assignments to a public repository.
- **Responsible Use**: `realink-pdf` is built for personal handwriting digitization, accessible note-taking, custom stationery/typography, and reproducible STEM note archiving. Users are solely responsible for complying with their institution's academic integrity policies and applicable rules.

## License

MIT License — see [`LICENSE`](LICENSE) and [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

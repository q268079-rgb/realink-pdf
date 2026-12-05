# Changelog

All notable changes to `realink-pdf` are documented in this file.

## [0.2.1] - 2026-12-05

### Fixed / 修复
- **Non-UTF-8 Console Compatibility (`cli.py`)**: Automatically fall back to ASCII-escaped JSON (`ensure_ascii=True`) when `stdout` uses a non-UTF-8 encoding (e.g., `cp1252` / `gbk` on Windows), with regression test coverage in `tests/test_cli.py` (`37/37 pytest` passing). / 修复在 Windows 等非 UTF-8 控制台编码下输出中文 JSON 时的 `UnicodeEncodeError`，自动回退为 ASCII 转义 JSON 并补齐回归测试。

### CI & Maintenance / 工程与自动化
- **Automated Tag Release Workflow (`.github/workflows/release.yml`)**: Automatically verifies tag/package version parity, runs `ruff` + `pytest` + CLI smoke check, builds `.whl` and `.tar.gz` distributions, and publishes GitHub Releases on `v*.*.*` tags.
- **Dependabot Configuration (`.github/dependabot.yml`)**: Added weekly automated dependency update checks for `pip` packages and GitHub Actions.
- **Documentation (`README.md`, `README.zh-CN.md`)**: Added CI status, latest Release, Python version, and MIT License badges.

## [0.2.0] - 2026-11-28

### Added
- **Unified Python Package & CLI (`realink`)**: `init-assets`, `profile`, `sheet`, `extract`, `render`, `verify`, and `demo` commands.
- **Fiducial-Marker Supplement Sheets (`sheet.py` & `extractor.py`)**: Prints A4 sheets with 4 high-contrast concentric corner finder squares and `.sheet.json` metadata, enabling automatic OpenCV perspective correction and cell extraction from phone photos with zero hardcoded coordinates.
- **MIT-Clean Dual Vectorization (`vectorize.py`)**: Supports optional external `potrace` CLI subprocess and a built-in OpenCV smooth cubic Bézier contour tracer (`RETR_CCOMP` with even-odd hole fill) for zero-raster PDFs on every OS.
- **Incremental Personal Glyph Profiles (`profile.py`)**: Isolated per-user profiles under `~/.realink-pdf/profiles/<name>`, multi-exemplar rotation, and automatic personal pen-style model fitting (`stroke_model.py`, 17-feature robust ridge regression on MakeMeAHanzi stroke medians).
- **Rich Chinese & Math Vector Typesetting (`markup.py`, `pen_primitives.py`, `renderer.py`)**:
  - Native markup (`[[num|den]]`, `√(expr)`, `√[[[expr]]]`, `^{sup}`, `_{sub}`, `∑_{sub}^{sup}`, `X̄`) plus LaTeX sugar (`\frac`, `\sqrt`, `\sum`, `\pm`, `\times`, `\leq`, `\geq`, `\to`, Greek letters).
  - `jieba` word-aware kerning, SDF pen-width normalization, 6-mode organic polynomial glyph warping, natural baseline wave wobble, and hand-drawn vector tables/arrows/circles.
  - Paper modes: A4 lined manuscript paper (`red` / `gray` / `blue`), grid paper, blank paper, and **PDF template overlay** mode.
- **Automated QA Verification (`qa.py`)**: Checks page size, zero raster image guarantee (in lined/grid/blank modes), vector path density, searchable text layer, 200 DPI PNG QA previews, glyph coverage summary, and SHA-256 receipts.
- **Native AI Agent Skill (`skills/realink-pdf/SKILL.md`)**: Ready-to-use workflow for Antigravity, Codex, Claude Code, and Gemini CLI.

# Third-Party Notices & Asset Licenses

`realink-pdf` itself is licensed under the **MIT License** (see `LICENSE`).
The repository does **not** bundle proprietary fonts, personal handwriting samples, or large third-party datasets.
When optional external tools or downloadable open-source assets are used at runtime, their respective licenses apply:

1. **MakeMeAHanzi (`graphics.txt` stroke medians)**
   - Source: https://github.com/skishore/makemeahanzi
   - License: Derived from Arphic Technology's UKai / UMing fonts under the **Arphic Public License** (with MakeMeAHanzi code under LGPL-3.0).
   - Usage in `realink-pdf`: Downloaded on demand into the user's local cache via `realink init-assets` (not vendored in this repository). Used solely to obtain canonical stroke centerlines (`medians`) for fallback rendering of unseen Han characters.

2. **Potrace (Optional External CLI Backend)**
   - Source: https://potrace.sourceforge.net/
   - License: **GNU General Public License v2+ (GPL-2.0-or-later)**.
   - Usage in `realink-pdf`: Invoked strictly as an optional external CLI subprocess (`potrace -s`) when present on `PATH`. `realink-pdf` does not link against `libpotrace` and includes a standalone MIT-licensed OpenCV smooth cubic Bézier contour vectorizer as a built-in backend.

3. **Open-Source Fonts (Searchable Text Layer & Printable Supplement Sheet Guide Characters)**
   - `realink-pdf` auto-detects installed open-source/system fonts or downloads **LXGW WenKai** (SIL Open Font License 1.1) / **Noto Serif CJK** (SIL OFL 1.1) / **DejaVu Serif** (Bitstream Vera / Arev permissive license) on demand into the local cache.
   - Proprietary fonts (such as Windows `simkai.ttf`) are never redistributed with this project.

4. **Python Runtime Dependencies**
   - `numpy` (BSD-3-Clause), `opencv-python-headless` (Apache-2.0), `Pillow` (MIT-CMU), `reportlab` (BSD-3-Clause), `PyMuPDF` (AGPL-3.0 / commercial — note: verify AGPL compatibility if deploying as a network SaaS service; local personal CLI usage is unaffected), `jieba` (MIT).

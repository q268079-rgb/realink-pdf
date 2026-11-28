"""Printable A4 Fiducial Supplement Sheet PDF generator (+ .sheet.json metadata)."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas as rl_canvas

from .config import ensure_pdf_fonts

PAGE_W, PAGE_H = A4  # 595.2756 x 841.8898 pt

# 4 concentric finder squares (outer black / white ring / inner black) in top-down PDF pt
MARKER_MARGIN = 36.0
MARKER_OUTER = 24.0
MARKER_WHITE = 16.0
MARKER_INNER = 9.0

FIDUCIAL_CENTERS_PT: list[tuple[float, float]] = [
    (MARKER_MARGIN, MARKER_MARGIN),                        # Top-Left
    (PAGE_W - MARKER_MARGIN, MARKER_MARGIN),               # Top-Right
    (PAGE_W - MARKER_MARGIN, PAGE_H - MARKER_MARGIN),      # Bottom-Right
    (MARKER_MARGIN, PAGE_H - MARKER_MARGIN),               # Bottom-Left
]


def _draw_fiducial(c: rl_canvas.Canvas, cx: float, cy_top: float) -> None:
    """Draw a high-contrast 3-level concentric finder square centered at top-down (cx, cy_top)."""
    cy = PAGE_H - cy_top
    for size, fill_gray in ((MARKER_OUTER, 0.0), (MARKER_WHITE, 1.0), (MARKER_INNER, 0.0)):
        half = size / 2.0
        c.setFillGray(fill_gray)
        c.rect(cx - half, cy - half, size, size, stroke=0, fill=1)


def generate_supplement_sheet(
    chars: Iterable[str],
    dest_pdf: str | Path,
    *,
    title: str = "RealInk Handwriting Supplement Sheet / 笔迹补写表",
    repeats: int = 2,
    cols: int = 4,
    rows_per_page: int = 12,
    cjk_font: str | Path | None = None,
) -> tuple[Path, Path]:
    """Generate a printable fiducial-marked A4 supplement sheet PDF and its `.sheet.json` sidecar.

    Returns `(pdf_path, metadata_json_path)`.
    """
    unique_chars: list[str] = []
    seen: set[str] = set()
    for ch in chars:
        if len(ch) == 1 and not ch.isspace() and ch not in seen:
            seen.add(ch)
            unique_chars.append(ch)
    if not unique_chars:
        raise ValueError("No characters supplied for supplement sheet")

    repeats = max(1, min(4, repeats))
    if cols < 1 or not 1 <= rows_per_page <= 12:
        raise ValueError("Use positive columns and 1–12 rows per page")
    dest_pdf = Path(dest_pdf).resolve()
    dest_pdf.parent.mkdir(parents=True, exist_ok=True)
    meta_path = dest_pdf.with_suffix(".sheet.json")

    cjk_name, latin_name = ensure_pdf_fonts(cjk_font)
    c = rl_canvas.Canvas(str(dest_pdf), pagesize=A4)
    c.setTitle(title)

    per_page = cols * rows_per_page
    chunks = [unique_chars[i : i + per_page] for i in range(0, len(unique_chars), per_page)]

    left = 54.0
    right = PAGE_W - 54.0
    usable_w = right - left
    col_w = usable_w / cols
    top_grid = 128.0
    row_h = 52.0
    box_size = min(36.0, (col_w - 30.0) / repeats - 5.0, (col_w - 30.0 - 6.0 * (repeats - 1)) / repeats)
    box_gap = 6.0
    if box_size < 8 or 26.0 + repeats * box_size + (repeats - 1) * box_gap > col_w:
        raise ValueError("Too many columns or repeats for the writing boxes")

    pages_meta: list[dict] = []

    for page_idx, chunk in enumerate(chunks, 1):
        # Corner fiducials
        for cx, cy_top in FIDUCIAL_CENTERS_PT:
            _draw_fiducial(c, cx, cy_top)

        # Header text (well inside fiducials)
        c.setFillColor(HexColor("#1e1e1e"))
        c.setFont(cjk_name, 14)
        c.drawString(64.0, PAGE_H - 42.0, f"{title}  ({page_idx}/{len(chunks)})")

        c.setFillColor(HexColor("#555555"))
        c.setFont(cjk_name, 9.2)
        c.drawString(
            64.0,
            PAGE_H - 64.0,
            f"共 {len(unique_chars)} 字 · 请用常用笔在每个浅灰方框内自然书写，保持四个黑色角标完整清晰后拍照提取。",
        )
        c.setFont(latin_name, 8.2)
        c.drawString(
            64.0,
            PAGE_H - 80.0,
            "Write naturally inside each light-gray box. Keep all 4 black corner markers visible when taking a photo.",
        )

        # Subtle divider
        c.setStrokeColor(HexColor("#d8d8d8"))
        c.setLineWidth(0.5)
        c.line(left, PAGE_H - 96.0, right, PAGE_H - 96.0)

        cells_meta: list[dict] = []
        for idx, ch in enumerate(chunk):
            r, k = divmod(idx, cols)
            cell_x = left + k * col_w
            cell_top = top_grid + r * row_h

            # Reference prompt character on the left
            c.setFillColor(HexColor("#222222"))
            font_use = cjk_name if ord(ch) >= 0x2E80 else latin_name
            c.setFont(font_use, 15)
            c.drawString(cell_x + 3.0, PAGE_H - (cell_top + box_size * 0.70), ch)

            # Writing boxes
            boxes_start = cell_x + 26.0
            for rep in range(repeats):
                bx0 = boxes_start + rep * (box_size + box_gap)
                by0_top = cell_top
                bx1 = bx0 + box_size
                by1_top = by0_top + box_size

                # Very light gray guide box + faint baseline guide (disappears during ink extraction)
                c.setStrokeColor(HexColor("#cfcfcf"))
                c.setLineWidth(0.45)
                c.rect(bx0, PAGE_H - by1_top, box_size, box_size, stroke=1, fill=0)

                c.setStrokeColor(HexColor("#e8e8e8"))
                c.setLineWidth(0.3)
                baseline_top = by0_top + box_size * 0.80
                c.line(bx0 + 3.0, PAGE_H - baseline_top, bx1 - 3.0, PAGE_H - baseline_top)

                cells_meta.append(
                    {
                        "char": ch,
                        "rep": rep,
                        "box_pt": [round(bx0, 2), round(by0_top, 2), round(bx1, 2), round(by1_top, 2)],
                    }
                )

        # Footer
        c.setFillColor(HexColor("#777777"))
        c.setFont(latin_name, 8.0)
        c.drawCentredString(
            PAGE_W / 2.0,
            26.0,
            f"realink-pdf fiducial sheet v1 · page {page_idx}/{len(chunks)}",
        )
        c.showPage()
        pages_meta.append({"page": page_idx, "cells": cells_meta})

    c.save()

    metadata = {
        "version": 1,
        "page_size_pt": [round(PAGE_W, 4), round(PAGE_H, 4)],
        "fiducial_centers_pt": [[round(x, 4), round(y, 4)] for x, y in FIDUCIAL_CENTERS_PT],
        "title": title,
        "repeats": repeats,
        "total_chars": len(unique_chars),
        "pages": pages_meta,
    }
    meta_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    return dest_pdf, meta_path

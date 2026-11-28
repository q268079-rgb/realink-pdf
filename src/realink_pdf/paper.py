"""Paper backgrounds (A4 lined/grid/blank) and pure-vector PDF template overlay merger."""

from __future__ import annotations

from pathlib import Path

from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4

try:
    import pymupdf
except ImportError:  # pragma: no cover
    import fitz as pymupdf  # type: ignore[no-redef]

PAGE_W, PAGE_H = A4  # 595.2756 x 841.8898 pt
LEFT = 58.0
RIGHT = PAGE_W - 58.0
START_X = LEFT + 6.0
END_X = RIGHT - 6.0
WRITING_WIDTH = END_X - START_X
TOP_Y = PAGE_H - 64.0
ROW_STEP = 29.5
ROW_COUNT = 24

PAPER_STYLES: dict[str, dict[str, str]] = {
    "lined-red": {"kind": "lined", "color": "#b05c58"},
    "lined-gray": {"kind": "lined", "color": "#8c929a"},
    "lined-blue": {"kind": "lined", "color": "#5d7fa3"},
    "grid": {"kind": "grid", "color": "#a8b4bf"},
    "blank": {"kind": "blank", "color": "#999999"},
}


def row_bottom_y(row_idx: int) -> float:
    """0-indexed row (0..ROW_COUNT-1) bottom rule y in ReportLab coordinates (y up)."""
    return TOP_Y - (row_idx + 1) * ROW_STEP


def draw_paper_background(canvas, style: str = "lined-red") -> HexColor:
    """Draw A4 paper rules onto `canvas` and return the accent color for subtle footers."""
    spec = PAPER_STYLES.get(style)
    if spec is None:
        raise ValueError(f"Unknown paper style {style!r}; valid: {', '.join(PAPER_STYLES)}")
    accent = HexColor(spec["color"])
    kind = spec["kind"]

    if kind == "lined":
        canvas.saveState()
        canvas.setStrokeColor(accent)
        canvas.setLineWidth(0.72)
        canvas.line(LEFT, TOP_Y, RIGHT, TOP_Y)
        canvas.setLineWidth(0.36)
        for r in range(1, ROW_COUNT + 1):
            y = TOP_Y - r * ROW_STEP
            canvas.line(LEFT, y, RIGHT, y)
        canvas.restoreState()
    elif kind == "grid":
        canvas.saveState()
        canvas.setStrokeColor(accent)
        bottom_y = TOP_Y - ROW_COUNT * ROW_STEP
        canvas.setLineWidth(0.60)
        canvas.rect(LEFT, bottom_y, RIGHT - LEFT, ROW_COUNT * ROW_STEP, stroke=1, fill=0)
        canvas.setLineWidth(0.28)
        for r in range(1, ROW_COUNT):
            y = TOP_Y - r * ROW_STEP
            canvas.line(LEFT, y, RIGHT, y)
        step_x = ROW_STEP * 0.75
        x = LEFT + step_x
        while x < RIGHT - 2.0:
            canvas.line(x, bottom_y, x, TOP_Y)
            x += step_x
        canvas.restoreState()

    return accent


def merge_overlay_onto_template(
    template_pdf: str | Path,
    overlay_pdf: str | Path,
    dest_pdf: str | Path,
) -> Path:
    """Stamp pure-vector overlay pages onto an existing PDF template without rasterization."""
    template_pdf = Path(template_pdf).resolve()
    overlay_pdf = Path(overlay_pdf).resolve()
    dest_pdf = Path(dest_pdf).resolve()
    dest_pdf.parent.mkdir(parents=True, exist_ok=True)

    if dest_pdf == template_pdf or dest_pdf == overlay_pdf:
        raise ValueError("Output PDF must differ from the template and overlay PDFs")

    with pymupdf.open(template_pdf) as base, pymupdf.open(overlay_pdf) as over:
        for i, overlay in enumerate(over):
            if i >= len(base):
                base.new_page(width=overlay.rect.width, height=overlay.rect.height)
            if not overlay.get_contents():
                continue
            page = base[i]
            rotation = page.rotation
            box = page.rect * page.derotation_matrix
            page.show_pdf_page(box, over, i, rotate=rotation)
        base.save(dest_pdf, deflate=True)
    return dest_pdf

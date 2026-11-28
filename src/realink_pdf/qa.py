"""Automated PDF QA verification: zero-raster guarantee, vector path density, text layer, SHA-256."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

try:
    import pymupdf
except ImportError:  # pragma: no cover
    import fitz as pymupdf  # type: ignore[no-redef]

from .assets import sha256_file


@dataclass
class PageCheck:
    page: int
    width_pt: float
    height_pt: float
    raster_images: int
    vector_drawings: int
    text_length: int
    qa_png: str | None = None


@dataclass
class QAReport:
    pdf_path: str
    sha256: str
    pages: int
    passed: bool
    errors: list[str] = field(default_factory=list)
    page_checks: list[PageCheck] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "pdf_path": self.pdf_path,
            "sha256": self.sha256,
            "pages": self.pages,
            "passed": self.passed,
            "errors": self.errors,
            "page_checks": [
                {
                    "page": p.page,
                    "width_pt": round(p.width_pt, 2),
                    "height_pt": round(p.height_pt, 2),
                    "raster_images": p.raster_images,
                    "vector_drawings": p.vector_drawings,
                    "text_length": p.text_length,
                    "qa_png": p.qa_png,
                }
                for p in self.page_checks
            ],
        }


def verify_pdf(
    pdf_path: str | Path,
    *,
    qa_dir: str | Path | None = None,
    prefix: str = "page",
    dpi: int = 200,
    allow_raster: bool = False,
    expect_a4: bool = True,
    min_drawings: int = 10,
    min_text_len: int = 1,
) -> QAReport:
    """Run structural, vector, and text-layer checks on a rendered PDF and export QA PNGs."""
    pdf_path = Path(pdf_path).resolve()
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    qa_out = Path(qa_dir).resolve() if qa_dir else None
    if qa_out:
        qa_out.mkdir(parents=True, exist_ok=True)

    errors: list[str] = []
    checks: list[PageCheck] = []

    with pymupdf.open(str(pdf_path)) as doc:
        n_pages = len(doc)
        if n_pages == 0:
            errors.append("PDF has 0 pages")
        for idx, page in enumerate(doc, 1):
            w, h = float(page.rect.width), float(page.rect.height)
            imgs = len(page.get_image_info())
            drawings = len(page.get_drawings())
            txt = page.get_text().strip()

            if expect_a4 and (abs(w - 595.28) > 1.5 or abs(h - 841.89) > 1.5):
                errors.append(f"Page {idx}: unexpected non-A4 dimensions ({w:.2f} x {h:.2f} pt)")
            if not allow_raster and imgs > 0:
                errors.append(f"Page {idx}: found {imgs} unexpected raster image(s)")
            if drawings < min_drawings:
                errors.append(f"Page {idx}: too few vector paths ({drawings} < {min_drawings})")
            if len(txt) < min_text_len:
                errors.append(f"Page {idx}: missing searchable text layer (len={len(txt)})")

            png_str = None
            if qa_out is not None:
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                out_png = qa_out / f"{prefix}-{idx}.png"
                pix.save(str(out_png))
                png_str = str(out_png)

            checks.append(
                PageCheck(
                    page=idx,
                    width_pt=w,
                    height_pt=h,
                    raster_images=imgs,
                    vector_drawings=drawings,
                    text_length=len(txt),
                    qa_png=png_str,
                )
            )

    return QAReport(
        pdf_path=str(pdf_path),
        sha256=sha256_file(pdf_path),
        pages=n_pages,
        passed=(len(errors) == 0),
        errors=errors,
        page_checks=checks,
    )

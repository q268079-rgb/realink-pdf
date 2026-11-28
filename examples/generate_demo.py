"""Generate privacy-safe README demo visual: full page + 400% pure-vector zoom comparison."""

from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

try:
    import pymupdf
except ImportError:
    import fitz as pymupdf  # type: ignore[no-redef]

from realink_pdf.config import find_medians_file
from realink_pdf.ink_ops import make_synthetic_glyph
from realink_pdf.profile import GlyphProfile
from realink_pdf.qa import verify_pdf
from realink_pdf.renderer import render_markdown_to_pdf


def build_demo_visual(
    out_png: Path,
    *,
    medians_path: str | Path | None = None,
    backend: str = "auto",
) -> Path:
    repo_root = Path(__file__).resolve().parent.parent
    md_path = repo_root / "examples" / "math-notes.md"
    md_text = md_path.read_text(encoding="utf-8")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        profile = GlyphProfile(tmp_dir / "demo_profile")
        # If MakeMeAHanzi medians are unavailable, seed synthetic glyphs; if available,
        # let the stroke model render clean authentic-looking Chinese strokes while seeding a few glyphs.
        med = find_medians_file(medians_path)
        if med is None:
            for ch in set(md_text):
                if "\u3400" <= ch <= "\u9fff":
                    profile.add_glyph(ch, make_synthetic_glyph(ch, size=96, seed=0), source="synthetic")

        pdf_path = tmp_dir / "demo.pdf"
        res = render_markdown_to_pdf(
            md_text,
            pdf_path,
            profile,
            paper_style="lined-red",
            backend=backend,
            medians_path=med,
            supplement_pdf=tmp_dir / "demo_supplement.pdf",
        )
        qa = verify_pdf(pdf_path)
        if not qa.passed:
            raise RuntimeError(f"Demo QA failed: {qa.errors}")

        with pymupdf.open(str(pdf_path)) as doc:
            page = doc[0]
            # Full page at 160 DPI
            pix_full = page.get_pixmap(dpi=160, alpha=False)
            full_img = Image.frombytes("RGB", (pix_full.width, pix_full.height), pix_full.samples)

            # High-DPI 400% vector zoom crop on the stacked fractions & Chinese heading region
            zoom_clip = pymupdf.Rect(58, 265, 435, 415)
            pix_zoom = page.get_pixmap(dpi=420, clip=zoom_clip, alpha=False)
            zoom_img = Image.frombytes("RGB", (pix_zoom.width, pix_zoom.height), pix_zoom.samples)

            # Supplement sheet thumbnail
            supp_img = None
            if res.supplement_pdf and res.supplement_pdf.is_file():
                with pymupdf.open(str(res.supplement_pdf)) as sdoc:
                    spix = sdoc[0].get_pixmap(dpi=110, alpha=False)
                    supp_img = Image.frombytes("RGB", (spix.width, spix.height), spix.samples)

    # Compose side-by-side showcase banner (1440 x 920)
    canvas_w, canvas_h = 1440, 920
    banner = Image.new("RGB", (canvas_w, canvas_h), (245, 246, 248))
    draw = ImageDraw.Draw(banner)
    font = ImageFont.load_default()

    # Left card: full A4 vector page
    target_h = 840
    scale_full = target_h / full_img.height
    full_resized = full_img.resize((round(full_img.width * scale_full), target_h), Image.Resampling.LANCZOS)
    lx, ly = 36, 48
    draw.rectangle([lx - 2, ly - 2, lx + full_resized.width + 2, ly + full_resized.height + 2], outline=(205, 210, 218), width=2)
    banner.paste(full_resized, (lx, ly))
    draw.text((lx, 20), f"1. Pure-Vector A4 Lined PDF (backend={res.backend}, 0 raster images)", fill=(35, 40, 48), font=font)

    # Highlight zoom region box on full page
    rx0 = lx + round((58 / 595.28) * full_resized.width)
    ry0 = ly + round((265 / 841.89) * full_resized.height)
    rx1 = lx + round((435 / 595.28) * full_resized.width)
    ry1 = ly + round((415 / 841.89) * full_resized.height)
    draw.rectangle([rx0, ry0, rx1, ry1], outline=(196, 56, 56), width=3)

    # Right top card: 400% vector zoom crispness
    right_x = lx + full_resized.width + 44
    right_w = canvas_w - right_x - 36
    zoom_h = 370
    zoom_scale = min(right_w / zoom_img.width, zoom_h / zoom_img.height)
    zoom_resized = zoom_img.resize(
        (round(zoom_img.width * zoom_scale), round(zoom_img.height * zoom_scale)),
        Image.Resampling.LANCZOS,
    )
    draw.text((right_x, 20), "2. 400% Vector Zoom (Cubic Bezier Paths + Stacked Math Fractions)", fill=(180, 40, 40), font=font)
    draw.rectangle(
        [right_x - 2, ly - 2, right_x + zoom_resized.width + 2, ly + zoom_resized.height + 2],
        outline=(196, 56, 56),
        width=2,
    )
    banner.paste(zoom_resized, (right_x, ly))

    # Right bottom card: auto-generated fiducial supplement sheet
    if supp_img is not None:
        sy = ly + zoom_resized.height + 52
        avail_h = canvas_h - sy - 32
        s_scale = min(right_w / supp_img.width, avail_h / supp_img.height)
        s_resized = supp_img.resize(
            (round(supp_img.width * s_scale), round(supp_img.height * s_scale)),
            Image.Resampling.LANCZOS,
        )
        draw.text((right_x, sy - 24), "3. Auto-Generated Fiducial Supplement Sheet (4-Corner Auto Perspective Extract)", fill=(35, 40, 48), font=font)
        draw.rectangle(
            [right_x - 2, sy - 2, right_x + s_resized.width + 2, sy + s_resized.height + 2],
            outline=(205, 210, 218),
            width=2,
        )
        banner.paste(s_resized, (right_x, sy))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    banner.save(out_png)
    return out_png


def main() -> int:
    parser = argparse.ArgumentParser(description="Build demo comparison visual for README")
    parser.add_argument("-o", "--output", default="docs/assets/demo-vector-zoom.png")
    parser.add_argument("--medians", default=None)
    parser.add_argument("--backend", default="auto", choices=["auto", "potrace", "builtin"])
    args = parser.parse_args()
    out = build_demo_visual(Path(args.output), medians_path=args.medians, backend=args.backend)
    print(f"Generated demo visual: {out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

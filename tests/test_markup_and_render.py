import json
from io import BytesIO

import pymupdf
import pytest
from PIL import Image
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from realink_pdf.markup import iter_inline_runs, normalize_math_markup, parse_markdown_document
from realink_pdf.profile import GlyphProfile
from realink_pdf.qa import verify_pdf
from realink_pdf.renderer import HandwritingEngine, render_markdown_to_pdf

MATH = r"\frac{1+\frac{2}{3}}{\sqrt{\frac{\lambda}{4}}} + \sum_{i=1}^{n} x_i^2 + \bar{X}"
MARKDOWN = r"""# Lab notes 甲

## Measures

Offlinevector glyphs 甲乙 and math $x_i^2$.
Formula $\frac{\frac{1}{2}}{\sqrt{\frac{\lambda}{4}}} + \sum_{i=1}^{n} x_i + \bar{X}$.

- Gradient $\sqrt{y^2 + \mu^2}$
1. Ordered item

| Reading | Value |
| :--- | ---: |
| $\frac{2}{3}$ | 42 |
| left \| right | |
"""


def test_nested_math_produces_structural_atoms(tmp_path):
    normalized = normalize_math_markup(MATH)
    parts = [(kind, parts) for kind, _, parts in iter_inline_runs(normalized) if kind != "plain"]
    assert parts == [
        ("frac", ("1+[[2|3]]", "√[[[[[λ|4]]]]]")),
        ("summation", ("i=1", "n")),
        ("sub", ("i",)),
        ("sup", ("2",)),
        ("overbar", ("X",)),
    ]
    assert normalize_math_markup(r"$\sqrt{\mu} \alpha+\beta+\gamma$") == "√μ α+β+γ"
    assert normalize_math_markup(r"\frac{1}") == r"\frac{1}"
    assert normalize_math_markup("sample_name") == "sample_name"
    engine = HandwritingEngine(GlyphProfile(tmp_path / "profile"), backend="builtin")
    atoms = engine.tokenize_inline(normalized, 12)
    assert sum(a[0] == "frac" for a in atoms) == 1
    numerator, denominator, top_y, bot_y, low, high = atoms[0][1]
    assert bot_y < 0 < top_y and low < bot_y < top_y < high
    assert numerator[-1][0] == "frac"
    assert denominator[0][0] == "radical"
    assert denominator[0][1][0][0][0] == "frac"
    assert any(atom[0] == "summation" for atom in atoms)
    assert engine.split_breakable_units(normalized)[0] == next(iter_inline_runs(normalized))[1]


def test_markdown_structure():
    blocks = [b for b in parse_markdown_document(MARKDOWN) if b.kind != "blank"]
    assert [b.kind for b in blocks] == ["title", "heading", "paragraph", "bullet", "bullet", "table"]
    assert blocks[4].text == "1. Ordered item"
    assert blocks[-1].rows == [["Reading", "Value"], ["[[2|3]]", "42"], ["left | right", ""]]


@pytest.mark.parametrize("paper_style", ["lined-red", "grid", "blank"])
@pytest.mark.parametrize("trace_backend", ["builtin", "potrace"])
def test_render_pdf_offline(tmp_path, paper_style, trace_backend):
    from realink_pdf.vectorize import has_potrace_cli

    if trace_backend == "potrace" and not has_potrace_cli():
        pytest.skip("optional potrace executable is unavailable")
    profile = GlyphProfile(tmp_path / "profile")
    profile.add_glyph("甲", Image.new("L", (40, 32), 255), source="synthetic")
    dest = tmp_path / "report.pdf"
    result = render_markdown_to_pdf(MARKDOWN, dest, profile, paper_style=paper_style, backend=trace_backend)
    assert result.pages == 1 and result.backend == trace_backend
    assert result.real_photo_han == ["甲"] and result.fallback_han == ["乙"]
    assert result.supplement_pdf.is_file()
    assert result.supplement_meta.name == "report_supplement.sheet.json"
    meta = json.loads(result.supplement_meta.read_text(encoding="utf-8"))
    assert {c["char"] for c in meta["pages"][0]["cells"]} == {"乙"}
    report = verify_pdf(dest, qa_dir=tmp_path / "qa")
    assert report.passed, report.errors
    assert report.page_checks[0].raster_images == 0
    assert report.page_checks[0].vector_drawings > 50

    with pymupdf.open(dest) as doc:
        page = doc[0]
        assert "Offlinevector" in page.get_text()
        assert "甲乙" in page.get_text().replace(" ", "")
        assert any(span["type"] == 3 for span in page.get_texttrace())
        assert all(page.rect.contains(path["rect"]) for path in page.get_drawings())


def test_table_paginates_without_dropping_rows(tmp_path):
    source = "| Sample | Data |\n| --- | --- |\n" + "\n".join(f"| Row{i} | {i} |" for i in range(52))
    dest = tmp_path / "long.pdf"
    result = render_markdown_to_pdf(source, dest, GlyphProfile(tmp_path / "profile"), backend="builtin")
    assert result.pages == 3
    assert verify_pdf(dest).passed
    with pymupdf.open(dest) as doc:
        all_text = " ".join(page.get_text() for page in doc)
        assert all(f"Row{i}" in all_text for i in range(52))
        assert sum("Sample" in page.get_text() for page in doc) == 3
        assert all(page.rect.contains(path["rect"]) for page in doc for path in page.get_drawings())


def test_verify_rejects_inline_raster(tmp_path):
    pdf = BytesIO()
    c = Canvas(pdf, pagesize=A4)
    image = Image.new("RGB", (4, 4), "red")
    c.drawInlineImage(image, 100, 100)
    c.drawImage(ImageReader(image), 200, 100)
    c.save()
    dest = tmp_path / "images.pdf"
    dest.write_bytes(pdf.getvalue())
    report = verify_pdf(dest, min_drawings=0, min_text_len=0)
    assert not report.passed
    assert report.page_checks[0].raster_images == 2

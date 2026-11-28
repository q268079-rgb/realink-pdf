import json

import pymupdf
import pytest

from realink_pdf.profile import GlyphProfile
from realink_pdf.qa import verify_pdf
from realink_pdf.renderer import render_template_overlay


def overlay_spec(tmp_path, text, rotation=0):
    template = tmp_path / "template.pdf"
    with pymupdf.open() as doc:
        first = doc.new_page(width=410, height=320)
        first.set_rotation(rotation)
        first.draw_rect(pymupdf.Rect(8, 10, 25, 27), color=(1, 0, 0), fill=(1, 0, 0))
        first.add_text_annot((34, 20), "Synthetic template annotation")
        doc.new_page(width=500, height=310)
        doc.set_metadata({"title": "Synthetic blank form"})
        doc.set_toc([[1, "Form", 1]])
        doc.save(template)
    spec = tmp_path / "overlay.json"
    spec.write_text(json.dumps({
        "template_pdf": template.name,
        "fields": [{"page": 1, "x": 48, "y_top": 140, "width": 145, "size": 12, "text": text}],
    }), encoding="utf-8")
    return template, spec


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_vector_overlay_preserves_template(tmp_path, rotation):
    template, spec = overlay_spec(tmp_path, "Overlay vector 甲\n" + "W" * 35, rotation)
    original = template.read_bytes()
    with pymupdf.open(template) as base:
        original_paths = base[0].get_drawings()
    dest = tmp_path / "merged.pdf"
    result = render_template_overlay(spec, dest, GlyphProfile(tmp_path / "profile"), backend="builtin")
    assert template.read_bytes() == original
    assert result.pages == 2 and result.supplement_meta.is_file()
    report = verify_pdf(dest, expect_a4=False, min_drawings=0, min_text_len=0)
    assert report.passed
    with pymupdf.open(dest) as doc:
        assert doc.metadata["title"] == "Synthetic blank form"
        assert doc.get_toc() == [[1, "Form", 1]]
        page = doc[0]
        assert page.rotation == rotation
        assert next(page.annots()).info["content"] == "Synthetic template annotation"
        assert "Overlay vector" in page.get_text()
        paths = page.get_drawings()
        assert paths[0]["fill"] == pytest.approx((1, 0, 0))
        assert len(paths) > 35
        overlay_paths = [path for path in paths if path["rect"] not in [p["rect"] for p in original_paths]]
        assert len(overlay_paths) > 35
        for path in overlay_paths:
            visual = path["rect"] * page.rotation_matrix
            assert 47 <= visual.x0 < visual.x1 <= 194
            assert 125 <= visual.y0 < visual.y1 < 180
        assert not doc[1].get_text() and not doc[1].get_drawings()


def test_overlay_rejects_template_output_and_invalid_page(tmp_path):
    template, spec = overlay_spec(tmp_path, "Draft")
    profile = GlyphProfile(tmp_path / "profile")
    with pytest.raises(ValueError, match="differ"):
        render_template_overlay(spec, template, profile, backend="builtin")
    with pytest.raises(ValueError, match="Supplement output"):
        render_template_overlay(spec, tmp_path / "out.pdf", profile, backend="builtin", supplement_pdf=template)
    data = json.loads(spec.read_text(encoding="utf-8"))
    data["fields"][0]["page"] = 3
    spec.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="outside"):
        render_template_overlay(spec, tmp_path / "bad.pdf", profile, backend="builtin")

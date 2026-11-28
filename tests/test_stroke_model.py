import json
from random import Random

import numpy as np
import pytest
from PIL import Image, ImageDraw

from realink_pdf.ink_ops import normalize_pen_width, organic_warp
from realink_pdf.profile import GlyphProfile
from realink_pdf.stroke_model import default_style_model, fit_style_model, load_medians, render_stroke_glyph

H = [[110, 520], [490, 550], [920, 560]]
V = [[570, 900], [550, 510], [530, 110]]
LEFT = [[540, 580], [370, 350], [160, 150]]
RIGHT = [[560, 580], [730, 310], [900, 180]]
BOX = [[200, 800], [830, 800], [830, 200], [200, 200], [200, 800]]
MEDIANS = {
    "一": [H],
    "十": [H, V],
    "大": [H, LEFT, RIGHT],
    "木": [H, V, LEFT, RIGHT],
    "口": [BOX],
    "日": [BOX, H],
    "中": [BOX, V],
    "田": [BOX, V, H],
    "人": [LEFT, RIGHT],
    "小": [V, LEFT, RIGHT],
}


def test_fit_and_render_ten_synthetic_characters(tmp_path):
    graphics = tmp_path / "graphics.txt"
    rows = [{"character": char, "medians": strokes} for char, strokes in MEDIANS.items()]
    graphics.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    assert load_medians(graphics, "一田未") == {char: MEDIANS[char] for char in "一田"}
    medians = load_medians(graphics, MEDIANS)
    assert medians == MEDIANS
    profile = GlyphProfile(tmp_path / "profile")
    default = profile.load_style_model()
    assert default == default_style_model()

    reference = default_style_model(pen_radius=3.2)
    reference["coefficients"][6][1] = -2.4
    for seed, (char, strokes) in enumerate(medians.items()):
        profile.add_glyph(char, render_stroke_glyph(reference, strokes, seed), source="synthetic")
    model, receipt = profile.refit_style_model(graphics)
    assert model["source"] == "fitted"
    assert np.asarray(model["coefficients"]).shape == (17, 3)
    assert np.isfinite(model["coefficients"]).all()
    assert receipt["sample_characters"] == receipt["sample_masks"] == 10
    assert receipt["holdout_characters"] == receipt["holdout_masks"] == 2
    assert receipt["matched_pen_points"] > 400
    assert 0.7 <= receipt["mean_matching_fraction"] <= 1.0
    assert 0.5 < receipt["holdout_fitted_dice"] <= 1.0
    assert 0 <= receipt["holdout_fitted_symmetric_distance_px"] < 6
    assert profile.stats()["style_model_receipt"] == receipt
    assert profile.load_style_model() == model

    line = render_stroke_glyph(model, medians["一"], seed=2)
    assert line.width / line.height > 6
    assert line.tobytes() == render_stroke_glyph(model, medians["一"], seed=2).tobytes()
    box = np.asarray(render_stroke_glyph(default, medians["口"]))
    assert box[box.shape[0] // 2, box.shape[1] // 2] == 0


@pytest.mark.parametrize("dims", [(1, 1), (137, 2)])
def test_tiny_and_thin_ink_survives_normalization(dims):
    mask = Image.new("L", dims)
    ImageDraw.Draw(mask).line((0, 0, dims[0] - 1, 0), fill=255)
    normalized = normalize_pen_width(mask, dims[0] / 10, dims[1] / 10, Random(2), thin=True)
    for variant in range(6):
        warped = organic_warp(normalized, variant, Random(3))
        assert warped.getbbox()
        if dims[0] > 1:
            assert warped.width / warped.height > 8


def test_empty_input_and_profile_numbering(tmp_path):
    blank = Image.new("L", (10, 10))
    with pytest.raises(ValueError, match="Empty glyph mask"):
        normalize_pen_width(blank, 1, 1, Random(2))
    with pytest.raises(ValueError, match="Empty glyph mask"):
        organic_warp(blank, 0, Random(2))
    with pytest.raises(ValueError, match="six usable"):
        fit_style_model(MEDIANS, {"一": [("blank", blank)]})
    with pytest.raises(ValueError, match="centerline"):
        render_stroke_glyph(default_style_model(), [[]])

    profile = GlyphProfile(tmp_path / "profile")
    with pytest.raises(ValueError, match="Empty glyph"):
        profile.add_glyph("一", blank)
    mask = Image.new("L", (2, 2), 255)
    with pytest.raises(ValueError, match="filename label"):
        profile.add_glyph("一", mask, source="../invalid")
    first = profile.add_glyph("一", mask, source="test")
    second = profile.add_glyph("一", mask, source="test")
    first.unlink()
    third = profile.add_glyph("一", mask, source="test")
    assert second.exists()
    assert third.name.startswith("003_")
    assert [label for label, _ in profile.get_exemplars("一")] == [third.stem, second.stem]

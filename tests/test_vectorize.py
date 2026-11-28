import shutil
from io import BytesIO

import numpy as np
import pymupdf
import pytest
from PIL import Image, ImageDraw
from reportlab.pdfgen.canvas import Canvas

from realink_pdf.vectorize import _parse_svg_paths, draw_mask, trace_mask_contours


@pytest.fixture(params=["builtin", "potrace"])
def backend(request):
    if request.param == "potrace" and not shutil.which("potrace"):
        pytest.skip("optional potrace executable is unavailable")
    return request.param


def render_mask(mask, backend):
    pdf = BytesIO()
    canvas = Canvas(pdf, pagesize=mask.size)
    draw_mask(canvas, mask, 0, 0, *mask.size, backend=backend)
    canvas.save()
    with pymupdf.open(stream=pdf.getvalue(), filetype="pdf") as doc:
        page = doc[0]
        assert not page.get_image_info()
        pix = page.get_pixmap(colorspace=pymupdf.csGRAY)
        return np.frombuffer(pix.samples, dtype=np.uint8).reshape(mask.height, mask.width) < 128


@pytest.mark.parametrize("holes", [1, 2])
def test_asymmetric_glyph_round_trip(backend, holes):
    mask = Image.new("L", (143, 113))
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((25, 10, 127, 102), 12, fill=255)
    draw.rounded_rectangle((41, 23, 112, 47 if holes == 2 else 87), 4, fill=0)
    if holes == 2:
        draw.rounded_rectangle((41, 61, 112, 87), 4, fill=0)
    draw.ellipse((4, 12, 13, 24), fill=255)

    expected = np.asarray(mask) > 0
    actual = render_mask(mask, backend)
    assert np.count_nonzero(actual & expected) / np.count_nonzero(actual | expected) > 0.93
    assert not actual[30, 70] and not actual[74, 70]
    assert actual[17, 8] and not actual[96, 8] and not actual[17, 134]
    assert any(op == "C" for contour in trace_mask_contours(mask.size, mask.tobytes(), backend) for op, _ in contour)


def test_blank_and_single_pixel(backend):
    blank = Image.new("L", (1, 1))
    assert not trace_mask_contours(blank.size, blank.tobytes(), backend)
    blank.putpixel((0, 0), 255)
    assert render_mask(blank, backend)[0, 0]
    wide = Image.new("L", (240, 25))
    wide.putpixel((63, 12), 255)
    assert render_mask(wide, backend)[12, 63]


def test_svg_commands_and_relative_moveto_after_close():
    svg = """<svg xmlns="http://www.w3.org/2000/svg"><g transform="translate(10,95) scale(.2,-.1)">
      <path d="M50 100 100 200 L130 250 l20 50 C160 310 170 320 180 330
               c10 10 20 20 30 30 Z m10 20 30 40 l10 20 z"/></g></svg>"""
    outer, inner = _parse_svg_paths(svg, 100, 100)
    assert [op for op, _ in outer] == ["M", "L", "L", "L", "C", "C"]
    assert outer[0][1] == pytest.approx((0.20, 0.15))
    assert outer[-1][1] == pytest.approx((0.48, 0.39, 0.50, 0.40, 0.52, 0.41))
    assert inner[0][1] == pytest.approx((0.22, 0.17))
    assert inner[-1][1] == pytest.approx((0.30, 0.23))


def test_svg_respects_transform_order_and_scope():
    svg = """<svg>
      <g transform="scale(2,-1) translate(3,-10)">
        <g transform="translate(5,4)"><path d="M1 2L5 3z"/></g>
        <path d="M1 2L5 3z"/>
      </g>
      <path d="M1 2L5 3z"/>
    </svg>"""
    nested, group, root = _parse_svg_paths(svg, 100, 100)
    assert nested[0][1] == pytest.approx((0.18, 0.96))
    assert group[0][1] == pytest.approx((0.08, 0.92))
    assert root[0][1] == pytest.approx((0.01, 0.98))

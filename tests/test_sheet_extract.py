import json

import cv2
import numpy as np
import pymupdf
import pytest
from PIL import Image

from realink_pdf.extractor import extract_sheet_photo
from realink_pdf.profile import GlyphProfile
from realink_pdf.sheet import generate_supplement_sheet


def make_sheet_photo(pdf, metadata, out, *, page=1, scene=0):
    meta = json.loads(metadata.read_text(encoding="utf-8"))
    with pymupdf.open(pdf) as doc:
        pm = doc[page - 1].get_pixmap(matrix=pymupdf.Matrix(2, 2), colorspace=pymupdf.csGRAY)
        gray = np.frombuffer(pm.samples, dtype=np.uint8).reshape(pm.height, pm.width).copy()

    cells = meta["pages"][page - 1]["cells"]
    written = {}
    for idx, cell in enumerate(cells):
        if idx % 3 not in (0, 1):
            continue
        x0, y0, x1, y1 = np.array(cell["box_pt"]) * 2
        vertices = [(0.20, 0.33), (0.49, 0.29), (0.78, 0.32)]
        if idx % 2:
            vertices += [(0.55, 0.58), (0.44, 0.74)]
        points = np.rint([(x0 + u * (x1 - x0), y0 + v * (y1 - y0)) for u, v in vertices]).astype(np.int32)
        cv2.polylines(gray, [points], False, 24 if idx % 2 else 65, 3, cv2.LINE_AA)
        written.setdefault(cell["char"], []).append(idx)

    h, w = gray.shape
    quads = [
        [(160, 35), (1200, 130), (1150, 1710), (50, 1550)],
        [(180, 215), (1145, 70), (1290, 1460), (40, 1700)],
        [(340, 260), (955, 340), (1090, 1420), (220, 1450)],
        [(215, 80), (1130, 210), (1275, 1700), (50, 1510)],
        [(470, 580), (865, 545), (925, 1195), (390, 1150)],
    ]
    homography = cv2.getPerspectiveTransform(
        np.float32([(0, 0), (w, 0), (w, h), (0, h)]), np.float32(quads[scene])
    )
    gray = cv2.warpPerspective(gray, homography, (1340, 1780), borderValue=103)
    y, x = np.indices(gray.shape, dtype=np.float32)
    diffuse = 0.46 + 0.48 * x / gray.shape[1] + 0.05 * np.sin(y / 300)
    shadow = 1 - (0.27 if scene != 3 else 0.46) / (1 + np.exp(np.clip((x - 650 + 0.27 * y) / 13, -50, 50)))
    lit = np.clip(gray * diffuse * shadow + 8, 0, 255).astype(np.uint8)
    photo = cv2.GaussianBlur(lit, (0, 0), 1.25 if scene == 2 else 0.9)
    Image.fromarray(photo).save(out, quality=87)
    truth = cv2.perspectiveTransform(np.float32([meta["fiducial_centers_pt"]]) * 2, homography)[0]
    return truth, written, len(cells)


@pytest.mark.parametrize("scene", range(5))
def test_extract_photographed_sheet(tmp_path, scene):
    chars = "甲乙丙丁戊己庚辛壬癸上下左右中大小多少口日日月"
    pdf, meta = generate_supplement_sheet(chars, tmp_path / "sheet.pdf", cols=4, rows_per_page=4)
    page = 2 if scene == 1 else 1
    photo = tmp_path / "phone.jpg"
    truth, written, total = make_sheet_photo(pdf, meta, photo, page=page, scene=scene)
    profile = GlyphProfile(tmp_path / "profile")
    contact = tmp_path / "qa" / "contact.png"
    result = extract_sheet_photo(photo, meta, profile, page=page, qa_contact_path=contact)

    np.testing.assert_allclose(result["detected_corners_px"], truth, atol=2.5)
    assert result["extracted_masks"] == sum(map(len, written.values()))
    assert result["skipped_empty"] == total - result["extracted_masks"]
    assert set(profile.list_chars()) == set(written)
    assert profile.stats()["ingest_count"] == 1
    for char, indices in written.items():
        masks = profile.get_exemplars(char)
        assert len(masks) == len(indices)
        for (_, mask), idx in zip(reversed(masks), indices):
            assert mask.width > 12
            assert (mask.width / mask.height > 2.8) == (idx % 2 == 0)
    with Image.open(contact) as image:
        assert image.width == 720 and image.height >= 72
        assert np.count_nonzero(np.asarray(image) < 130) > 100

"""Automatic fiducial-marker perspective correction and glyph extraction from sheet photos."""

from __future__ import annotations

import json
from itertools import combinations
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageOps

from .ink_ops import clean_cell_mask, extract_foreground
from .profile import GlyphProfile

CANONICAL_PX_PER_PT = 3.0  # 216 DPI canonical A4 warp (1786 x 2526 px)


def _order_corners(pts: np.ndarray) -> np.ndarray:
    """Order 4 (x, y) points consistently as [Top-Left, Top-Right, Bottom-Right, Bottom-Left]."""
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    # Order cyclically first so diagonal projections cannot select a point twice.
    offsets = pts - pts.mean(axis=0)
    cycle = pts[np.argsort(np.arctan2(offsets[:, 1], offsets[:, 0]))]
    return np.roll(cycle, -int(np.argmin(cycle.sum(axis=1))), axis=0)


def _projective_center(contour: np.ndarray, *, centroid_fallback: bool = False) -> np.ndarray | None:
    perimeter = cv2.arcLength(contour, True)
    quad = cv2.approxPolyDP(contour, perimeter * 0.045, True)
    if len(quad) != 4 or not cv2.isContourConvex(quad):
        if centroid_fallback:
            moments = cv2.moments(contour)
            if moments["m00"]:
                return np.array([moments["m10"], moments["m01"]], dtype=np.float32) / moments["m00"]
        return None
    corners = quad.reshape(4, 2).astype(np.float64)
    homogeneous = np.column_stack((corners, np.ones(4)))
    center = np.cross(np.cross(homogeneous[0], homogeneous[2]), np.cross(homogeneous[1], homogeneous[3]))
    return (center[:2] / center[2]).astype(np.float32)


def _fiducial_candidates(binary: np.ndarray) -> list[tuple[float, np.ndarray]]:
    h, w = binary.shape
    contours, hierarchy = cv2.findContours(binary, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None or len(contours) < 4:
        return []
    hier = hierarchy[0]

    page_area = float(h * w)
    candidates: list[tuple[float, np.ndarray]] = []

    for idx, cnt in enumerate(contours):
        child = int(hier[idx][2])
        if child == -1:
            continue
        grandchild = int(hier[child][2])
        if grandchild == -1:
            continue

        outer_area = cv2.contourArea(cnt)
        if outer_area < max(36, page_area * 0.000035) or outer_area > page_area * 0.03:
            continue

        # Check square-ish aspect ratio and solidity for outer & grandchild
        _, _, bw, bh = cv2.boundingRect(cnt)
        aspect = bw / max(1.0, float(bh))
        if not (0.44 <= aspect <= 2.25):
            continue

        mid_area = cv2.contourArea(contours[child])
        inner_area = cv2.contourArea(contours[grandchild])
        if mid_area <= 0 or inner_area <= 0:
            continue

        r_mid = mid_area / outer_area
        r_in = inner_area / outer_area
        # Theoretical ratios for 24:16:9 concentric squares are ~0.444 and ~0.141
        if not (0.20 <= r_mid <= 0.72 and 0.04 <= r_in <= 0.36):
            continue

        # Diagonal intersections stay centered under perspective projection.
        c_out = _projective_center(cnt)
        c_in = _projective_center(contours[grandchild], centroid_fallback=True)
        if c_out is None or c_in is None:
            continue
        dist = float(np.linalg.norm(c_out - c_in))
        if dist > max(bw, bh) * 0.25:
            continue

        # Score by closeness to ideal concentric area ratios & center alignment
        score = abs(r_mid - 0.444) + abs(r_in - 0.141) + dist / max(1.0, float(max(bw, bh)))
        candidates.append((score, 0.75 * c_out + 0.25 * c_in))
    return candidates


def detect_fiducial_centers(gray: np.ndarray) -> np.ndarray:
    """Detect concentric square markers and return their centers as [TL, TR, BR, BL]."""
    h, w = gray.shape
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    block = max(21, (min(h, w) // 25) | 1)
    min_sep = max(3.0, min(h, w) * 0.02)
    unique: list[np.ndarray] = []
    for window in dict.fromkeys((block, 21)):
        binary = cv2.adaptiveThreshold(
            blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, window, 10
        )
        candidates = sorted(_fiducial_candidates(binary), key=lambda item: item[0])
        for _, center in candidates:
            if all(float(np.linalg.norm(center - prev)) > min_sep for prev in unique):
                unique.append(center)
        if len(unique) >= 4:
            break

    if len(unique) < 4:
        raise RuntimeError(
            f"Detected only {len(unique)} fiducial markers (need 4). "
            "Ensure all 4 black corner squares are fully visible, sharp, and uncropped."
        )

    # If >4 candidates exist, pick the 4 closest to the 4 image corners (highest spread quad)

    top_pool = unique[:12]
    best_quad = None
    best_area = -1.0

    for quad in combinations(top_pool, 4):
        ordered = _order_corners(np.array(quad, dtype=np.float32))
        if not cv2.isContourConvex(ordered):
            continue
        area = cv2.contourArea(ordered)
        if area > best_area:
            best_area = area
            best_quad = ordered
    if best_quad is None:
        raise RuntimeError("Fiducials do not form a convex sheet quadrilateral")
    return best_quad


def warp_sheet_photo(
    photo_path: str | Path,
    metadata: dict,
    *,
    px_per_pt: float = CANONICAL_PX_PER_PT,
) -> tuple[np.ndarray, np.ndarray]:
    """Rectify a photographed fiducial sheet into canonical A4 pixel coordinates.

    Returns `(warped_gray, detected_corners_px)`.
    """
    with Image.open(photo_path) as raw:
        im = ImageOps.exif_transpose(raw).convert("L")
    gray = np.asarray(im, dtype=np.uint8)

    src_corners = detect_fiducial_centers(gray)
    page_w_pt, page_h_pt = metadata["page_size_pt"]
    dst_w = int(round(page_w_pt * px_per_pt))
    dst_h = int(round(page_h_pt * px_per_pt))

    dst_corners = np.array(metadata["fiducial_centers_pt"], dtype=np.float32) * px_per_pt
    homography = cv2.getPerspectiveTransform(src_corners, dst_corners)
    warped = cv2.warpPerspective(
        gray,
        homography,
        (dst_w, dst_h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_REPLICATE,
    )
    return warped, src_corners


def _save_contact_sheet(extracted: list[tuple[str, Image.Image]], dest_path: Path) -> None:
    """Render a compact QA contact sheet PNG showing all extracted glyphs."""
    if not extracted:
        return
    cols = 10
    cell = 72
    rows = (len(extracted) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell, rows * cell), (252, 252, 252))
    draw = ImageDraw.Draw(sheet)

    for idx, (_ch, mask) in enumerate(extracted):
        r, c = divmod(idx, cols)
        x0, y0 = c * cell, r * cell
        draw.rectangle([x0, y0, x0 + cell - 1, y0 + cell - 1], outline=(225, 225, 225))
        scale = min((cell - 16) / max(1, mask.width), (cell - 16) / max(1, mask.height))
        nw = max(1, round(mask.width * scale))
        nh = max(1, round(mask.height * scale))
        resized = mask.resize((nw, nh), Image.Resampling.LANCZOS)
        # Composite black ink on white cell
        ink = Image.new("RGB", (nw, nh), (20, 20, 20))
        px = x0 + (cell - nw) // 2
        py = y0 + (cell - nh) // 2
        sheet.paste(ink, (px, py), resized)

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest_path)


def extract_sheet_photo(
    photo_path: str | Path,
    meta_path: str | Path,
    profile: GlyphProfile,
    *,
    page: int = 1,
    source_tag: str = "sheet",
    inset_ratio: float = 0.08,
    qa_contact_path: str | Path | None = None,
    medians_path: str | Path | None = None,
) -> dict:
    """Rectify a photographed fiducial supplement sheet, extract non-empty cells, and ingest into `profile`."""
    if not 0 <= inset_ratio < 0.5:
        raise ValueError("inset_ratio must be in [0, 0.5)")
    meta = json.loads(Path(meta_path).read_text(encoding="utf-8"))
    pages = meta.get("pages", [])
    page_entry = next((p for p in pages if p["page"] == page), None)
    if page_entry is None:
        raise ValueError(f"Page {page} not found in {meta_path} (available: {[p['page'] for p in pages]})")

    warped_gray, corners = warp_sheet_photo(photo_path, meta, px_per_pt=CANONICAL_PX_PER_PT)
    fg = extract_foreground(warped_gray, remove_rulings=False)

    extracted_pairs: list[tuple[str, Image.Image]] = []
    skipped = 0
    unique_ingested: set[str] = set()

    for cell in page_entry["cells"]:
        ch = cell["char"]
        bx0, by0, bx1, by1 = [v * CANONICAL_PX_PER_PT for v in cell["box_pt"]]
        pad_x = (bx1 - bx0) * inset_ratio
        pad_y = (by1 - by0) * inset_ratio
        x0 = max(0, int(round(bx0 + pad_x)))
        y0 = max(0, int(round(by0 + pad_y)))
        x1 = min(fg.shape[1], int(round(bx1 - pad_x)))
        y1 = min(fg.shape[0], int(round(by1 - pad_y)))

        crop = fg[y0:y1, x0:x1]
        mask = clean_cell_mask(crop)
        if mask is None:
            skipped += 1
            continue
        profile.add_glyph(ch, mask, source=source_tag)
        extracted_pairs.append((ch, mask))
        unique_ingested.add(ch)

    profile.record_source(
        {
            "type": "fiducial_sheet",
            "photo": Path(photo_path).name,
            "page": page,
            "extracted_masks": len(extracted_pairs),
            "unique_chars": len(unique_ingested),
        }
    )

    if qa_contact_path is not None and extracted_pairs:
        _save_contact_sheet(extracted_pairs, Path(qa_contact_path))

    refit_receipt = None
    if medians_path is not None:
        han_count = sum(1 for c in profile.list_chars() if "\u3400" <= c <= "\u9fff")
        if han_count >= 6:
            try:
                _, refit_receipt = profile.refit_style_model(medians_path)
            except ValueError:
                refit_receipt = None

    return {
        "photo": str(Path(photo_path).resolve()),
        "page": page,
        "total_cells": len(page_entry["cells"]),
        "extracted_masks": len(extracted_pairs),
        "skipped_empty": skipped,
        "unique_chars": len(unique_ingested),
        "detected_corners_px": [[round(float(x), 1), round(float(y), 1)] for x, y in corners],
        "qa_contact_sheet": str(Path(qa_contact_path).resolve()) if qa_contact_path and extracted_pairs else None,
        "style_model_refit": refit_receipt is not None,
        "style_model_receipt": refit_receipt,
    }

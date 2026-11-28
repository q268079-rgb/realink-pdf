"""Ink extraction, ruling removal, pen-width SDF normalization, and organic micro-warping."""

from __future__ import annotations

from random import Random

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

PP = 10  # Internal pixel density per PDF point for pen-width normalization


def tight_crop(alpha: Image.Image | np.ndarray, cutoff: int = 45) -> Image.Image:
    """Crop an ink alpha mask tightly around foreground pixels >= cutoff."""
    arr = np.asarray(alpha, dtype=np.uint8)
    ys, xs = np.nonzero(arr >= cutoff)
    if len(ys) == 0:
        ys, xs = np.nonzero(arr > 0)
    if len(ys) == 0:
        raise ValueError("Empty glyph mask")
    return Image.fromarray(arr[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1].copy())


def thin_binary(binary: np.ndarray) -> np.ndarray:
    """Zhang-Suen thinning of a binary foreground array with an empty border."""
    image = binary.astype(bool).copy()
    for _ in range(26):
        deleted = False
        for first in (True, False):
            p2 = np.roll(image, 1, axis=0)
            p4 = np.roll(image, -1, axis=1)
            p6 = np.roll(image, -1, axis=0)
            p8 = np.roll(image, 1, axis=1)
            p3 = np.roll(p2, -1, axis=1)
            p5 = np.roll(p6, -1, axis=1)
            p7 = np.roll(p6, 1, axis=1)
            p9 = np.roll(p2, 1, axis=1)
            neighbors = (p2, p3, p4, p5, p6, p7, p8, p9)
            count = np.add.reduce(neighbors, dtype=np.uint8, axis=0)
            rise = np.add.reduce(
                [~left & right for left, right in zip(neighbors, neighbors[1:] + neighbors[:1])],
                dtype=np.uint8,
                axis=0,
            )
            if first:
                keep_corners = ~(p2 & p4 & p6) & ~(p4 & p6 & p8)
            else:
                keep_corners = ~(p2 & p4 & p8) & ~(p2 & p6 & p8)
            removable = image & (count >= 2) & (count <= 6) & (rise == 1) & keep_corners
            if removable.any():
                image[removable] = False
                deleted = True
        if not deleted:
            break
    return image


def extract_foreground(photo: Image.Image | np.ndarray, remove_rulings: bool = True) -> np.ndarray:
    """Extract clean foreground ink opacity (0..255, white ink on black) from a paper photo."""
    gray = np.asarray(photo.convert("L") if isinstance(photo, Image.Image) else photo, dtype=np.uint8)
    h, w = gray.shape
    kernel_size = max(15, min(41, (min(h, w) // 45) | 1))
    bg = cv2.morphologyEx(
        gray,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size)),
    )
    darkness = cv2.subtract(bg, gray)
    clean = darkness.astype(np.float32)

    if remove_rulings and w >= 180 and h >= 60:
        x = np.arange(w)
        edge = cv2.Canny(gray, 28, 80)
        segs = cv2.HoughLinesP(edge, 1, np.pi / 1800, 100, minLineLength=max(120, w // 5), maxLineGap=36)
        for x0, y0, x1, y1 in ([] if segs is None else np.reshape(segs, (-1, 4))):
            if x0 == x1 or abs((y1 - y0) / (x1 - x0)) > 0.15:
                continue
            pred = np.rint(y0 + (x - x0) * (y1 - y0) / (x1 - x0)).astype(int)
            if pred.min() < 8 or pred.max() >= h - 8:
                continue
            bands = np.arange(-6, 7)[:, None] + pred
            smooth = cv2.blur(darkness[bands, x].astype(np.float32), (85, 1))
            mid = np.argmax(smooth, axis=0)
            line = pred + mid - 6
            for delta in (-2, -1, 0, 1, 2):
                yy = np.clip(line + delta, 0, h - 1)
                rule = cv2.blur(darkness[yy, x].astype(np.float32)[None, :], (55, 1))[0]
                clean[yy, x] = np.minimum(clean[yy, x], np.maximum(0.0, (darkness[yy, x] - rule * 0.97) * 1.2))

    # Suppress paper grain and bleed-through; boost genuine pen strokes.
    noise_floor = max(18.0, float(np.percentile(clean, 80)) + 10.0)
    noise_floor = min(noise_floor, 38.0)
    return np.clip((clean - noise_floor) * 3.1, 0, 255).astype(np.uint8)


def clean_cell_mask(alpha: np.ndarray, *, min_area: int = 4) -> Image.Image | None:
    """Remove border noise and tiny isolated specks from a cropped writing cell."""
    a = alpha.copy()
    h, w = a.shape
    if h < 4 or w < 4:
        return None
    _, labels, stats, _ = cv2.connectedComponentsWithStats((a > 48).astype(np.uint8))
    if len(stats) <= 1:
        return None
    keep = np.zeros(len(stats), dtype=np.uint8)
    for i, (cx, cy, cw, ch, area) in enumerate(stats[1:], 1):
        if area < min_area:
            continue
        # Drop tiny flecks right on the crop border (residual box border ink)
        touches_border = cx <= 1 or cy <= 1 or (cx + cw) >= w - 1 or (cy + ch) >= h - 1
        if touches_border and (area < 18 or (cw >= 3.2 * ch and ch <= 3) or (ch >= 3.2 * cw and cw <= 3)):
            continue
        keep[i] = 1
    if not keep.any():
        return None
    a *= cv2.dilate(keep[labels], np.ones((3, 3), np.uint8))
    if int((a >= 50).sum()) < max(10, min_area * 2):
        return None
    return tight_crop(a, cutoff=40)


def normalize_pen_width(
    alpha: Image.Image,
    width_pt: float,
    height_pt: float,
    rng: Random,
    *,
    thin: bool = False,
) -> Image.Image:
    """Normalize pen stroke thickness in page units via signed distance fields."""
    w, h = max(6, round(width_pt * PP)), max(6, round(height_pt * PP))
    resized = np.asarray(alpha.resize((w, h), Image.Resampling.LANCZOS), dtype=np.uint8)
    padded = cv2.copyMakeBorder(resized, 5, 5, 5, 5, cv2.BORDER_CONSTANT, value=0)
    solid = (padded >= 112).astype(np.uint8)
    if not solid.any():
        solid = (padded >= 48).astype(np.uint8)
    if not solid.any():
        return tight_crop(padded, cutoff=1)

    if min(width_pt, height_pt) >= 4.0:
        solid = cv2.morphologyEx(
            solid,
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)),
        )
    spine = thin_binary(solid)
    inner = cv2.distanceTransform(solid, cv2.DIST_L2, 5)
    outer = cv2.distanceTransform(1 - solid, cv2.DIST_L2, 5)
    if not spine.any():
        return tight_crop(padded, cutoff=45)

    _, labels = cv2.distanceTransformWithLabels(
        (~spine).astype(np.uint8),
        cv2.DIST_L2,
        5,
        labelType=cv2.DIST_LABEL_PIXEL,
    )
    radii = inner[spine]
    target = rng.uniform(3.7, 4.25) if thin else rng.uniform(4.4, 5.05)
    offsets = np.zeros(int(labels.max()) + 1, dtype=np.float32)
    offsets[labels[spine]] = (
        np.clip((target - float(np.median(radii))) * 0.76, -2.6, 2.35)
        - np.clip((radii - target - 0.8) * 0.52, 0.0, 2.65)
    )
    smooth = cv2.GaussianBlur(offsets[labels], (0, 0), 1.0)
    signed = np.where(solid > 0, inner - 0.5, 0.5 - outer)
    adjusted = np.clip((signed + smooth + 0.64) * 219.0, 0, 255).astype(np.uint8)
    adjusted[spine] = np.maximum(adjusted[spine], 192)
    mixed = cv2.addWeighted(adjusted, 0.87, padded, 0.13, 0)
    return tight_crop(mixed, cutoff=45)


def organic_warp(alpha: Image.Image, variant: int, rng: Random) -> Image.Image:
    """Apply smooth 6-mode polynomial warps so repeated occurrences of a glyph look unique."""
    display = np.asarray(alpha, dtype=np.uint8)
    pad = 12
    padded = cv2.copyMakeBorder(display, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)
    y, x = np.indices(padded.shape, dtype=np.float32)
    midx = (padded.shape[1] - 1) / 2.0
    midy = (padded.shape[0] - 1) / 2.0
    u = (x - midx) / max(1.0, midx - pad)
    v = (y - midy) / max(1.0, midy - pad)
    lean, bow, spread = (
        (-0.043, 0.027, 0.011),
        (0.052, 0.030, -0.014),
        (-0.018, -0.042, 0.036),
        (0.022, -0.025, -0.042),
        (0.003, 0.012, 0.046),
        (0.033, 0.035, -0.018),
    )[variant % 6]
    x += (lean * v + bow * (v * v - 0.36) + spread * u * v) * alpha.width
    y += (rng.uniform(-0.028, 0.028) * u + rng.uniform(-0.027, 0.027) * (u * u - 0.40)) * alpha.height
    warped = cv2.remap(padded, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    return tight_crop(warped, cutoff=58)


def make_synthetic_glyph(char: str, *, size: int = 96, seed: int = 0) -> Image.Image:
    """Generate a synthetic handwritten-style alpha mask for privacy-safe demos & tests."""
    rng = Random(f"synth:{char}:{seed}")
    canvas = np.zeros((size, size), dtype=np.uint8)

    # Deterministic hand-drawn procedural strokes for common demo glyphs if no font is needed
    margin = size * 0.14
    span = size - 2 * margin
    code = ord(char)
    # Build 3-6 reproducible calligraphic-looking strokes seeded by Unicode codepoint
    n_strokes = 3 + (code % 4)
    for s in range(n_strokes):
        t0 = (s + 0.5) / n_strokes
        if s % 2 == 0:
            # Horizontal-ish stroke with gentle hand arc
            y_base = margin + span * (0.15 + 0.72 * t0)
            x0 = margin + span * rng.uniform(0.04, 0.20)
            x1 = margin + span * rng.uniform(0.76, 0.96)
            pts = []
            for k in range(12):
                u = k / 11.0
                px = x0 + (x1 - x0) * u
                py = y_base + span * rng.uniform(-0.05, 0.05) * np.sin(np.pi * u) - span * 0.04 * (u - 0.5)
                pts.append((px, py))
        else:
            # Vertical/diagonal stroke
            x_base = margin + span * (0.18 + 0.64 * (((code // (s + 1)) % 7) / 6.0))
            y0 = margin + span * rng.uniform(0.05, 0.22)
            y1 = margin + span * rng.uniform(0.78, 0.95)
            lean = span * rng.uniform(-0.14, 0.14)
            pts = []
            for k in range(12):
                u = k / 11.0
                px = x_base + lean * (u - 0.3)
                py = y0 + (y1 - y0) * u
                pts.append((px, py))
        for k in range(len(pts) - 1):
            r = max(2, round(size * (0.026 + 0.012 * np.sin(np.pi * k / max(1, len(pts) - 1)))))
            p1 = (int(round(pts[k][0])), int(round(pts[k][1])))
            p2 = (int(round(pts[k + 1][0])), int(round(pts[k + 1][1])))
            cv2.line(canvas, p1, p2, 255, thickness=r * 2, lineType=cv2.LINE_AA)

    img = Image.fromarray(canvas)
    bbox = img.getbbox()
    if bbox is None:
        d = ImageDraw.Draw(img)
        d.text((10, 10), char, fill=255, font=ImageFont.load_default())
        bbox = img.getbbox() or (0, 0, size, size)
    return img.crop(bbox)

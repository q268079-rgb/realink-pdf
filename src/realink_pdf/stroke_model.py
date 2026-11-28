"""Fit and render a compact personal pen-style model on MakeMeAHanzi stroke medians."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .ink_ops import thin_binary

SIZE = 112
SPAN = 86
CENTER = (SIZE - 1) / 2.0
FEATURES = 17


def default_style_model(pen_radius: float = 2.65) -> dict:
    """Return a clean neutral pen-style model used before a user fits personal photos."""
    coeffs = np.zeros((FEATURES, 3), dtype=np.float64)
    coeffs[0, 2] = pen_radius  # constant base stroke radius
    coeffs[11, 2] = -0.35      # subtle taper near stroke endpoints (t^2 term)
    coeffs[14, 2] = -0.22      # slightly finer pen on denser high-stroke characters
    coeffs[6, 1] = -0.55       # gentle natural upward tilt on horizontal strokes
    return {"version": 1, "source": "default", "coefficients": coeffs.tolist()}


def load_medians(path: str | Path, chars: Iterable[str]) -> dict[str, list]:
    """Stream MakeMeAHanzi graphics.txt and return stroke medians for requested chars."""
    wanted = set(chars)
    if not wanted:
        return {}
    result: dict[str, list] = {}
    with Path(path).open(encoding="utf-8") as file:
        for line in file:
            if not line.strip():
                continue
            entry = json.loads(line)
            char = entry.get("character")
            if char in wanted:
                medians = entry.get("medians")
                if medians:
                    result[char] = medians
                if len(result) == len(wanted):
                    break
    return result


def _resample(stroke: list) -> tuple[np.ndarray, np.ndarray, float]:
    points = np.asarray(stroke, dtype=np.float64)
    if len(points) <= 1:
        return points, np.zeros(len(points)), 0.0
    distances = np.linalg.norm(np.diff(points, axis=0), axis=1)
    cumulative = np.r_[0.0, np.cumsum(distances)]
    length = float(cumulative[-1])
    if length < 0.1:
        return points[:1], np.zeros(1), length
    ticks = np.linspace(0.0, length, max(2, int(length / 1.25) + 1))
    coordinates = np.column_stack([np.interp(ticks, cumulative, axis) for axis in points.T])
    return coordinates, ticks / length, length


def _centerlines(medians: list) -> list[tuple[np.ndarray, np.ndarray, float]]:
    source = [np.array(stroke, dtype=np.float64) * [1.0, -1.0] for stroke in medians if len(stroke)]
    if not source:
        raise ValueError("At least one stroke centerline is required")
    merged = np.concatenate(source, axis=0)
    low = merged.min(axis=0)
    high = merged.max(axis=0)
    scale = SPAN / max(350.0, float(max(high - low)))
    return [_resample((points - (high + low) / 2.0) * scale + CENTER) for points in source]


def _features(points: np.ndarray, along: np.ndarray, length: float, count: int) -> np.ndarray:
    n = len(points)
    directions = np.zeros_like(points)
    if n > 1:
        directions[1:-1] = points[2:] - points[:-2]
        directions[0] = points[1] - points[0]
        directions[-1] = points[-1] - points[-2]
        directions /= np.maximum(np.linalg.norm(directions, axis=1, keepdims=True), 0.1)
    x, y = ((points - CENTER) / (SPAN / 2.0)).T
    dx, dy = directions.T
    t = 2.0 * along - 1.0
    complexity = min(count, 20) / 12.0 - 0.75
    scale = min(length, 72.0) / 40.0 - 0.60
    return np.column_stack(
        (
            np.ones(n),
            x,
            y,
            x * y,
            x * x,
            y * y,
            dx,
            dy,
            dx * dy,
            np.abs(dx),
            t,
            t * t,
            dx * t,
            dy * t,
            np.full(n, complexity),
            np.full(n, scale),
            complexity * np.abs(dx),
        )
    )


def _photograph(mask: Image.Image) -> np.ndarray | None:
    opacity = np.asarray(mask.convert("L"), dtype=np.uint8)
    active = opacity >= 87
    if not active.any():
        return None
    y, x = np.nonzero(active)
    tight = opacity[y.min() : y.max() + 1, x.min() : x.max() + 1]
    if min(tight.shape) < 2:
        return None
    scale = SPAN / max(tight.shape)
    width = max(1, round(tight.shape[1] * scale))
    height = max(1, round(tight.shape[0] * scale))
    resized = cv2.resize(
        tight, (width, height), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR
    )
    resized = (resized >= 87).astype(np.uint8)
    canvas = np.zeros((SIZE, SIZE), dtype=np.uint8)
    row = (SIZE - height) // 2
    column = (SIZE - width) // 2
    canvas[row : row + height, column : column + width] = resized
    return canvas


def _nearest(skeleton: np.ndarray) -> tuple[np.ndarray | None, np.ndarray | None]:
    if not skeleton.any():
        return None, None
    distances, labels = cv2.distanceTransformWithLabels(
        (~skeleton).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
    )
    ys, xs = np.nonzero(skeleton)
    lookup = np.zeros((len(xs) + 1, 2), dtype=np.int16)
    lookup[labels[ys, xs]] = np.column_stack((xs, ys))
    return distances, lookup[labels]


def _training_pairs(medians: list, mask: Image.Image):
    binary = _photograph(mask)
    if binary is None or not binary.any():
        return None
    target = thin_binary(binary)
    distance, nearest = _nearest(target)
    if distance is None or nearest is None:
        return None
    radii = cv2.distanceTransform(binary, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    strokes = _centerlines(medians)
    features = []
    outputs = []
    weights = []
    total_points = 0
    kept_points = 0
    for points, along, length in strokes:
        px, py = np.clip(np.rint(points), 0, SIZE - 1).astype(np.int16).T
        delta = nearest[py, px].astype(np.float64) - points
        d = distance[py, px]
        valid = d <= 9.2
        total_points += len(points)
        kept_points += int(valid.sum())
        if not valid.any():
            continue
        tx, ty = nearest[py, px][valid].T
        radius = np.clip(radii[ty, tx] - 0.28, 0.9, 6.0)
        features.append(_features(points, along, length, len(strokes))[valid])
        outputs.append(np.column_stack((delta[valid], radius)))
        weights.append(np.exp(-0.5 * (d[valid] / 5.0) ** 2))
    if total_points == 0 or kept_points < 6 or kept_points / total_points < 0.37:
        return None
    w = np.concatenate(weights)
    return (
        np.concatenate(features),
        np.concatenate(outputs),
        w / w.sum(),
        binary,
        target,
        distance,
        kept_points / total_points,
    )


def _solve(rows: list) -> np.ndarray:
    features = np.concatenate([row[0] for row in rows])
    targets = np.concatenate([row[1] for row in rows])
    weights = np.concatenate([row[2] for row in rows])
    regularization = np.eye(FEATURES) * (0.018 * len(rows))
    regularization[0, 0] = 0.0005 * len(rows)
    robust = np.ones(len(features))
    scale = np.array([2.9, 2.9, 1.15])
    coefficient = np.zeros((FEATURES, 3), dtype=np.float64)
    for _ in range(5):
        weighted = features * (weights * robust)[:, None]
        coefficient = np.linalg.solve(weighted.T @ features + regularization, weighted.T @ targets)
        residual = (targets - features @ coefficient) / scale
        robust = np.minimum(1.0, 1.4 / np.maximum(np.linalg.norm(residual, axis=1), 0.05))
    return coefficient


def _draw(medians: list, coefficient: np.ndarray, *, seed: int | None = None, supersample: int = 1) -> np.ndarray:
    strokes = _centerlines(medians)
    random = np.random.default_rng(seed) if seed is not None else None
    canvas = np.zeros((SIZE * supersample, SIZE * supersample), dtype=np.uint8)
    for points, along, length in strokes:
        predictions = _features(points, along, length, len(strokes)) @ coefficient
        displacement = np.clip(predictions[:, :2], -5.1, 5.1)
        radii = np.clip(predictions[:, 2], 1.25, 5.0)
        moved = points + displacement
        if random is not None:
            phase = random.uniform(0.0, 2.0 * np.pi)
            drift = random.normal(0.0, 0.32, size=2)
            moved += drift + np.column_stack(
                (
                    0.42 * np.sin(np.pi * along) * np.sin(2.8 * along + phase),
                    0.36 * np.sin(np.pi * along) * np.cos(2.8 * along + phase),
                )
            )
            radii *= 1.0 + 0.075 * np.sin(4.1 * along + phase)
        raster_points = np.rint(moved * supersample).astype(int)
        raster_radii = np.maximum(1, np.rint(radii * supersample)).astype(int)
        for (x, y), radius in zip(raster_points, raster_radii):
            cv2.circle(
                canvas,
                (int(x), int(y)),
                int(radius),
                255,
                -1,
                cv2.LINE_AA if supersample > 1 else cv2.LINE_8,
            )
    return canvas


def _scores(medians: list, row: tuple, coefficient: np.ndarray) -> tuple[float, float]:
    predicted = _draw(medians, coefficient) >= 128
    reference = row[3].astype(bool)
    intersection = np.count_nonzero(predicted & reference)
    denominator = np.count_nonzero(predicted) + np.count_nonzero(reference)
    centerline = thin_binary(predicted)
    if not centerline.any() or denominator == 0:
        return (0.0, 99.0)
    forward = row[5][centerline].mean()
    distance, _ = _nearest(centerline)
    reverse = distance[row[4]].mean() if distance is not None else 99.0
    return (2.0 * intersection / denominator, (float(forward) + float(reverse)) * 0.5)


def fit_style_model(medians: dict[str, list], samples: dict[str, list[tuple[str, Image.Image]]]) -> tuple[dict, dict]:
    """Fit personal stroke displacement & pen radius model from real photographed Han glyphs."""
    by_character: dict[str, list] = defaultdict(list)
    for char, items in samples.items():
        if len(char) != 1 or not "\u3400" <= char <= "\u9fff" or char not in medians:
            continue
        for _label, mask in items:
            row = _training_pairs(medians[char], mask)
            if row is not None:
                by_character[char].append(row)
    chars = sorted(by_character)
    if len(chars) < 6:
        raise ValueError(f"Training needs at least six usable Chinese characters, got {len(chars)}")
    rng = np.random.default_rng(1271)
    holdout_size = min(20, max(1, round(len(chars) * 0.20)))
    held_out = {chars[index] for index in rng.permutation(len(chars))[:holdout_size]}
    training = [row for char in chars if char not in held_out for row in by_character[char]]
    validation = [(char, row) for char in chars if char in held_out for row in by_character[char]]
    evaluation_model = _solve(training)
    baseline = np.zeros_like(evaluation_model)
    baseline[0, 2] = float(np.median(np.concatenate([row[1][:, 2] for row in training])))
    baseline_scores = np.mean([_scores(medians[char], row, baseline) for char, row in validation], axis=0)
    fitted_scores = np.mean([_scores(medians[char], row, evaluation_model) for char, row in validation], axis=0)
    all_rows = [row for char in chars for row in by_character[char]]
    coefficients = _solve(all_rows)
    model = {"version": 1, "source": "fitted", "coefficients": coefficients.tolist()}
    receipt = {
        "method": "Robust ridge fit of local centerline displacement and pen radius from photographed glyph skeletons",
        "sample_characters": len(chars),
        "sample_masks": len(all_rows),
        "matched_pen_points": sum(len(row[0]) for row in all_rows),
        "mean_matching_fraction": round(float(np.mean([row[-1] for row in all_rows])), 4),
        "holdout_characters": holdout_size,
        "holdout_masks": len(validation),
        "holdout_baseline_dice": round(float(baseline_scores[0]), 4),
        "holdout_fitted_dice": round(float(fitted_scores[0]), 4),
        "holdout_baseline_symmetric_distance_px": round(float(baseline_scores[1]), 3),
        "holdout_fitted_symmetric_distance_px": round(float(fitted_scores[1]), 3),
    }
    return model, receipt


def render_stroke_glyph(model: dict, medians_for_one_char: list, seed: int = 0) -> Image.Image:
    """Draw a Han character with the fitted pen model and return a tightly cropped L mask."""
    coefficients = np.asarray(model["coefficients"], dtype=np.float64)
    opacity = _draw(medians_for_one_char, coefficients, seed=seed, supersample=3)
    image = Image.fromarray(opacity)
    bounds = image.getbbox()
    if bounds is None:
        raise ValueError("Rendered stroke mask is empty")
    return image.crop(bounds)

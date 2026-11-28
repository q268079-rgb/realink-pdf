"""MIT-clean dual vectorization: optional external `potrace` CLI or built-in OpenCV Bezier tracer.

Traces grayscale alpha ink masks into closed cubic Bezier PDF paths in normalized
[0, 1] x [0, 1] lower-left coordinates. Zero raster images are embedded in PDFs.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from collections.abc import Callable
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

PathSegment = tuple[str, tuple[float, ...]]
ContourPaths = tuple[tuple[PathSegment, ...], ...]

_SVG_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_SVG_TOKEN_RE = re.compile(rf"[A-Za-z]|{_SVG_NUMBER}")
_SVG_TRANSFORM_RE = re.compile(r"(\w+)\s*\(([^)]*)\)")


def has_potrace_cli() -> bool:
    """Return True if the optional external `potrace` executable is on PATH."""
    return shutil.which("potrace") is not None


def resolve_backend(backend: str = "auto") -> str:
    """Resolve 'auto', 'potrace', or 'builtin' into a concrete vectorizer name."""
    if backend == "auto":
        return "potrace" if has_potrace_cli() else "builtin"
    if backend == "potrace":
        if not has_potrace_cli():
            raise RuntimeError(
                "Requested backend='potrace', but the `potrace` CLI executable was not found on PATH. "
                "Install potrace or use backend='builtin' / 'auto'."
            )
        return "potrace"
    if backend == "builtin":
        return "builtin"
    raise ValueError(f"Unsupported vectorize backend: {backend!r} (expected 'auto', 'potrace', or 'builtin')")


def _prepare_binary_ink(size: tuple[int, int], pixels: bytes) -> tuple[np.ndarray, int, int]:
    """Upsample antialiased grayscale ink mask and threshold to crisp binary foreground."""
    if 0 in size:
        return np.zeros((size[1], size[0]), dtype=np.uint8), *size
    original = np.frombuffer(pixels, dtype=np.uint8).reshape(size[1], size[0])
    scale = max(1.0, min(4.0, 220.0 / max(1, max(size))))
    w = max(1, round(size[0] * scale))
    h = max(1, round(size[1] * scale))
    soft = cv2.resize(original, (w, h), interpolation=cv2.INTER_CUBIC)
    peak = float(soft.max())
    threshold = min(120.0, peak * 0.52)
    if threshold <= 0.0:
        return np.zeros((h, w), dtype=np.uint8), w, h
    ink = (soft >= threshold).astype(np.uint8)
    return ink, w, h


def _parse_svg_paths(svg_text: str, w: int, h: int) -> ContourPaths:
    """Parse Potrace SVG output into normalized lower-left [0, 1]x[0, 1] path tuples."""
    root = ET.fromstring(svg_text)
    contours: list[tuple[PathSegment, ...]] = []

    def visit(elem: ET.Element, transform: tuple[float, float, float, float]) -> None:
        tx, ty, sx, sy = transform
        for operation, params in _SVG_TRANSFORM_RE.findall(elem.get("transform", "")):
            values = [float(token) for token in re.findall(_SVG_NUMBER, params)]
            if not 1 <= len(values) <= 2 or operation not in ("translate", "scale"):
                raise ValueError(f"Unsupported Potrace SVG transform: {operation}({params})")
            x = values[0]
            if operation == "translate":
                y = values[1] if len(values) == 2 else 0.0
                tx, ty = tx + sx * x, ty + sy * y
            else:
                y = values[1] if len(values) == 2 else x
                sx, sy = sx * x, sy * y

        def to_norm(px: float, py: float) -> tuple[float, float]:
            return ((tx + px * sx) / w, 1.0 - (ty + py * sy) / h)

        if elem.tag.rsplit("}", 1)[-1] == "path":
            contours.extend(_parse_path_data(elem.get("d", ""), to_norm))
        for child in elem:
            visit(child, (tx, ty, sx, sy))

    visit(root, (0.0, 0.0, 1.0, 1.0))
    return tuple(contours)


def _parse_path_data(data: str, to_norm: Callable[[float, float], tuple[float, float]]) -> ContourPaths:
    tokens = _SVG_TOKEN_RE.findall(data)
    sizes = {"M": 2, "L": 2, "C": 6}
    contours: list[tuple[PathSegment, ...]] = []
    contour: list[PathSegment] = []
    current = start = (0.0, 0.0)
    cmd = ""
    index = 0
    while index < len(tokens):
        if tokens[index].isalpha():
            cmd = tokens[index]
            index += 1
        operation = cmd.upper()
        if operation in ("M", "Z") and len(contour) > 1:
            contours.append(tuple(contour))
        if operation in ("M", "Z"):
            contour = []
        if operation == "Z":
            current, cmd = start, ""
            continue
        count = sizes.get(operation)
        if count is None or index + count > len(tokens):
            raise ValueError(f"Unsupported or incomplete Potrace SVG command: {cmd!r}")
        coords = [float(value) for value in tokens[index : index + count]]
        index += count
        if cmd.islower():
            coords = [value + current[i % 2] for i, value in enumerate(coords)]
        current = (coords[-2], coords[-1])
        normalized = tuple(value for x, y in zip(coords[::2], coords[1::2]) for value in to_norm(x, y))
        contour.append((operation, normalized))
        if operation == "M":
            start = current
            cmd = "l" if cmd == "m" else "L"
    if len(contour) > 1:
        contours.append(tuple(contour))
    return tuple(contours)


def _trace_potrace_cli(ink: np.ndarray, w: int, h: int) -> ContourPaths:
    """Invoke external `potrace` CLI over stdin/stdout (clean subprocess boundary)."""
    # PBM P4 binary format: 1 = black (ink), 0 = white (background), row-padded to byte boundary.
    packed = np.packbits(ink, axis=1, bitorder="big")
    header = f"P4\n{w} {h}\n".encode("ascii")
    pbm_bytes = header + packed.tobytes()

    proc = subprocess.run(
        [
            "potrace",
            "-s",
            "-t",
            "0",
            "-a",
            "1.05",
            "-O",
            "0.27",
            "-u",
            "10",
            "-o",
            "-",
            "-",
        ],
        input=pbm_bytes,
        capture_output=True,
        check=False,
        timeout=15,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"potrace CLI failed (exit {proc.returncode}): {err}")
    return _parse_svg_paths(proc.stdout.decode("utf-8"), w, h)


def _fit_closed_bezier(pts: np.ndarray, w: int, h: int) -> tuple[PathSegment, ...]:
    """Convert a closed polygon into smooth cubic Bezier curves with sharp-corner preservation."""
    n = len(pts)
    if n < 3:
        return ()

    def norm(p: np.ndarray) -> tuple[float, float]:
        return (float(p[0]) / w, 1.0 - float(p[1]) / h)

    # Identify sharp corners (interior turning angle > ~72 degrees) so stroke tips stay crisp.
    sharp = [False] * n
    for i in range(n):
        v_prev = pts[i] - pts[(i - 1) % n]
        v_next = pts[(i + 1) % n] - pts[i]
        n1 = float(np.linalg.norm(v_prev))
        n2 = float(np.linalg.norm(v_next))
        if n1 < 1e-6 or n2 < 1e-6:
            sharp[i] = True
            continue
        cos_a = float(np.dot(v_prev, v_next)) / (n1 * n2)
        if cos_a < 0.30:  # > ~72 deg turn
            sharp[i] = True

    tension = 0.20
    segments: list[PathSegment] = [("M", norm(pts[0]))]
    for i in range(n):
        p0 = pts[(i - 1) % n]
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        p3 = pts[(i + 2) % n]
        if np.array_equal(p1, p2):
            continue
        if sharp[i] and sharp[(i + 1) % n]:
            segments.append(("L", norm(p2)))
            continue
        t1 = np.zeros(2) if sharp[i] else (p2 - p0) * tension
        t2 = np.zeros(2) if sharp[(i + 1) % n] else (p3 - p1) * tension
        # Clamp tangent handles to prevent overshoots on short segments.
        seg_len = float(np.linalg.norm(p2 - p1))
        max_handle = seg_len * 0.45
        for vec in (t1, t2):
            mag = float(np.linalg.norm(vec))
            if mag > max_handle and mag > 1e-6:
                vec *= max_handle / mag
        c1 = p1 + t1
        c2 = p2 - t2
        segments.append(("C", norm(c1) + norm(c2) + norm(p2)))
    return tuple(segments)


def _trace_builtin_bezier(ink: np.ndarray, w: int, h: int) -> ContourPaths:
    """MIT built-in vector tracer using OpenCV RETR_CCOMP contours + smooth cubic Beziers."""
    # Trace at subpixel resolution. OpenCV follows pixel centers, so a
    # native-resolution contour can erase thin strokes or enlarge counters.
    scale = 3
    expanded = cv2.resize(ink, (w * scale, h * scale), interpolation=cv2.INTER_NEAREST)
    padded = cv2.copyMakeBorder(expanded, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    contours, _ = cv2.findContours(padded, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)

    out: list[tuple[PathSegment, ...]] = []
    epsilon = max(0.5, min(1.3, max(w, h) * 0.006)) * scale
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        if bw == bh == scale and abs(cv2.contourArea(contour)) == (scale - 1) ** 2:
            x0, y0 = (x - 1) / scale, (y - 1) / scale
            x1, y1 = x0 + 1, y0 + 1
            out.append((("M", (x0 / w, 1 - y0 / h)), ("L", (x1 / w, 1 - y0 / h)),
                        ("L", (x1 / w, 1 - y1 / h)), ("L", (x0 / w, 1 - y1 / h))))
            continue
        approx = cv2.approxPolyDP(contour, epsilon=epsilon, closed=True)
        if len(approx) < 3:
            approx = cv2.approxPolyDP(contour, epsilon=0.35 * scale, closed=True)
        pts = (approx.reshape(-1, 2).astype(np.float64) - 0.5) / scale
        segments = _fit_closed_bezier(pts, w, h)
        if len(segments) > 1:
            out.append(segments)
    return tuple(out)


@lru_cache(maxsize=2048)
def trace_mask_contours(size: tuple[int, int], pixels: bytes, backend: str = "auto") -> ContourPaths:
    """Trace an 8-bit grayscale ink mask into normalized closed cubic Bezier paths."""
    chosen = resolve_backend(backend)
    ink, w, h = _prepare_binary_ink(size, pixels)
    if not ink.any():
        return ()
    if chosen == "potrace":
        return _trace_potrace_cli(ink, w, h)
    return _trace_builtin_bezier(ink, w, h)


def draw_mask(
    canvas,
    mask: Image.Image,
    x: float,
    y: float,
    w: float,
    h: float,
    shade: int = 32,
    backend: str = "auto",
) -> None:
    """Fill a tight PIL L mask (white ink) at PDF lower-left (x, y) using pure vector paths."""
    if w <= 0 or h <= 0:
        return
    if mask.mode != "L":
        mask = mask.getchannel("A") if "A" in mask.getbands() else mask.convert("L")
    outlines = trace_mask_contours(mask.size, mask.tobytes(), backend=backend)
    if not outlines:
        return
    canvas.saveState()
    try:
        canvas.translate(x, y)
        canvas.scale(w, h)
        canvas.setFillGray(max(0.0, min(1.0, shade / 255.0)))
        path = canvas.beginPath()
        emit = {"M": path.moveTo, "L": path.lineTo, "C": path.curveTo}
        for contour in outlines:
            for code, coords in contour:
                emit[code](*coords)
            path.close()
        # fillMode=0 uses PDF even-odd rule so inner counters (口/日/目) stay hollow.
        canvas.drawPath(path, stroke=0, fill=1, fillMode=0)
    finally:
        canvas.restoreState()

"""Core personal handwriting layout & pure-vector PDF renderer."""

from __future__ import annotations

import json
import logging
import re
import tempfile
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from math import sin
from pathlib import Path
from random import Random
from zlib import crc32

import jieba
import numpy as np
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas as rl_canvas

try:
    import pymupdf
except ImportError:  # pragma: no cover
    import fitz as pymupdf  # type: ignore[no-redef]

from .config import ensure_pdf_fonts, find_medians_file
from .ink_ops import make_synthetic_glyph, normalize_pen_width, organic_warp
from .markup import DocBlock, iter_inline_runs, normalize_math_markup, parse_markdown_document
from .paper import (
    END_X,
    PAGE_H,
    PAGE_W,
    ROW_COUNT,
    ROW_STEP,
    START_X,
    TOP_Y,
    WRITING_WIDTH,
    draw_paper_background,
    merge_overlay_onto_template,
    row_bottom_y,
)
from .pen_primitives import (
    draw_vector_glyph,
    fraction_bar,
    has_vector_glyph,
    pen_line,
    vector_glyph_metrics,
)
from .profile import GlyphProfile
from .sheet import generate_supplement_sheet
from .stroke_model import load_medians, render_stroke_glyph
from .vectorize import draw_mask, resolve_backend

jieba.setLogLevel(logging.ERROR)

_PLAIN_CHUNK_RE = re.compile(r"\d+(?:\.\d+)?|[\w̄]+|\s+|.")

NO_BREAK_BEFORE = set("，。、；：）}）】,.?!！？")
NO_BREAK_AFTER = set("（{(【《“")


def _is_han(ch: str) -> bool:
    return len(ch) == 1 and "\u3400" <= ch <= "\u9fff"


@dataclass
class RenderResult:
    pdf_path: Path
    pages: int
    backend: str
    total_unique_han: int
    real_photo_han: list[str]
    fallback_han: list[str]
    supplement_pdf: Path | None = None
    supplement_meta: Path | None = None
    font_fallbacks: list[str] = field(default_factory=list)


class HandwritingEngine:
    """Resolves characters to real personal exemplars, fitted stroke fallbacks, or vector pen marks."""

    def __init__(
        self,
        profile: GlyphProfile,
        *,
        medians_path: str | Path | None = None,
        backend: str = "auto",
        cjk_font: str | Path | None = None,
        seed: int = 20261128,
        domain_terms: list[str] | None = None,
    ) -> None:
        self.profile = profile
        self.backend = resolve_backend(backend)
        self.seed = seed
        self.medians_path = find_medians_file(medians_path)
        self.style_model = profile.load_style_model()
        self.cjk_font_name, self.latin_font_name = ensure_pdf_fonts(cjk_font)

        self.medians: dict[str, list] = {}
        self.seen: Counter[str] = Counter()
        self.used_han: set[str] = set()
        self.real_han_used: set[str] = set()
        self.fallback_han_used: set[str] = set()
        self.font_fallbacks: set[str] = set()
        self._han_cache: dict[tuple[str, int], tuple[tuple, float, float]] = {}

        if domain_terms:
            for term in domain_terms:
                if term.strip():
                    jieba.add_word(term.strip(), 40000)

    def preload_han(self, texts: list[str]) -> set[str]:
        """Preload MakeMeAHanzi stroke medians for all Han characters appearing in `texts`."""
        needed = {ch for txt in texts for ch in txt if _is_han(ch)}
        missing_medians = needed - set(self.medians.keys())
        if missing_medians and self.medians_path is not None:
            loaded = load_medians(self.medians_path, missing_medians)
            self.medians.update(loaded)
        return needed

    def resolve_han(self, char: str, variant: int) -> tuple[tuple, float, float]:
        """Return `((mask, shade), width_ratio, height_ratio)` for one Han character occurrence."""
        self.used_han.add(char)
        key = (char, variant % 12)
        if key in self._han_cache:
            return self._han_cache[key]

        rng = Random(self.seed + ord(char) * 6781 + variant * 1409)
        exemplars = self.profile.get_exemplars(char)

        if exemplars:
            self.real_han_used.add(char)
            _, raw_mask = exemplars[variant % len(exemplars)]
        else:
            self.fallback_han_used.add(char)
            if char in self.medians:
                raw_mask = render_stroke_glyph(self.style_model, self.medians[char], seed=ord(char) * 332 + variant)
            else:
                raw_mask = make_synthetic_glyph(char, size=96, seed=ord(char) + variant)

        stroke_count = len(self.medians.get(char, range(8)))
        factor = float(np.interp(stroke_count, [1, 3, 6, 9, 13, 20], [0.74, 0.83, 0.93, 1.0, 1.06, 1.11]))
        wcap, hcap = 1.01 * factor, 0.98 * factor
        if char == "一":
            w, h = 0.69 * rng.uniform(0.94, 1.04), 0.068 * rng.uniform(0.94, 1.05)
        else:
            scale = min(wcap / max(1, raw_mask.width), hcap / max(1, raw_mask.height))
            w = raw_mask.width * scale * rng.uniform(0.97, 1.035)
            h = raw_mask.height * scale * rng.uniform(0.98, 1.03)

        norm = normalize_pen_width(raw_mask, w * 18.6, h * 18.6, rng, thin=(char == "一"))
        warped = organic_warp(norm, variant, rng)
        result = ((warped, rng.randint(14, 24)), w, h)
        self._han_cache[key] = result
        return result

    def resolve_symbol(self, char: str, variant: int):
        """Resolve non-Han char via personal profile exemplar first, then built-in pure vector pen strokes."""
        if char == "-":
            char = "−"
        if char == " ":
            return None

        base = char
        scale, offset = 1.0, 0.0
        name = unicodedata.name(char, "") if len(char) == 1 else ""
        if "SUBSCRIPT" in name:
            base, scale, offset = unicodedata.normalize("NFKC", char), 0.65, -0.19
        elif "SUPERSCRIPT" in name:
            base, scale, offset = unicodedata.normalize("NFKC", char), 0.59, 0.48

        # 1. Real personal photo exemplar for letters/digits/symbols if present
        exemplars = self.profile.get_exemplars(base)
        if exemplars:
            _, mask = exemplars[variant % len(exemplars)]
            aspect = mask.width / max(1, mask.height)
            _, h_ref, bottom = vector_glyph_metrics(base)
            w_ref = min(h_ref * aspect, 0.92 if base.isupper() else 0.80)
            if base == "I":
                w_ref = max(w_ref, 0.28)
            return ("photo", (mask, 18), w_ref * scale, h_ref * scale, bottom * scale + offset)

        # 2. Pure vector pen-stroke primitive (operators, Greek, punctuation, digits, Latin)
        if has_vector_glyph(base):
            w_ref, h_ref, bottom = vector_glyph_metrics(base)
            return ("vector", base, w_ref * scale, h_ref * scale, bottom * scale + offset)

        return None

    def tokenize_inline(self, text: str, size: float) -> list[tuple]:
        """Tokenize rich Chinese + math text into measured pure-vector layout atoms."""
        atoms: list[tuple] = []

        def emit_plain(seg: str, sz: float) -> None:
            for c in seg:
                if c == " ":
                    atoms.append(("space", None, 0.0, 0.24 * sz))
                    continue
                self.seen[c] += 1
                idx = self.seen[c]
                sym = self.resolve_symbol(c, idx)
                if sym is None:
                    self.font_fallbacks.add(c)
                    atoms.append(("font", c, sz * 0.56, sz * 0.04))
                else:
                    kind, payload, wr, hr, br = sym
                    if kind == "photo":
                        gap = 0.09 if c in "。，、；：" else 0.065
                        atoms.append(("photo", (payload, hr * sz, br * sz), wr * sz, sz * gap))
                    else:
                        gap = 0.09 if c in "。，、；：+=−×≈≤≥→" else 0.06
                        atoms.append(("vector", (payload, hr * sz, br * sz, idx), wr * sz, sz * gap))

        for kind, run, children in iter_inline_runs(text):
            if kind == "summation":
                sub_atoms, sup_atoms = [self.tokenize_inline(part, size * 0.50) for part in children]
                sig_w = 0.64 * size
                w = max(sig_w, measure_atoms(sub_atoms), measure_atoms(sup_atoms))
                atoms.append(("summation", (sig_w, sub_atoms, sup_atoms), w, 0.14 * size))
            elif kind == "radical":
                inner_atoms = self.tokenize_inline(children[0], size)
                low, high = measure_ink_bounds(inner_atoms, size)
                stacked = run.startswith("√[[[")
                bottom = min(low, (-0.34 if stacked else -0.04) * size)
                roof = max(high + 0.10 * size, (1.16 if stacked else 0.90) * size)
                hook_w = (0.70 if stacked else 0.54) * size
                w = measure_atoms(inner_atoms) + hook_w + 0.02 * size
                atoms.append(("radical", (inner_atoms, bottom, roof, hook_w), w, 0.09 * size))
            elif kind == "frac":
                top_atoms, bot_atoms = [self.tokenize_inline(part, size * 0.62) for part in children]
                top_low, top_high = measure_ink_bounds(top_atoms, size * 0.62)
                bot_low, bot_high = measure_ink_bounds(bot_atoms, size * 0.62)
                top_y = max(0.48 * size, 0.43 * size - top_low)
                bot_y = min(-0.28 * size, 0.29 * size - bot_high)
                w = max(measure_atoms(top_atoms), measure_atoms(bot_atoms)) + 0.22 * size
                atoms.append(("frac", (top_atoms, bot_atoms, top_y, bot_y, bot_y + bot_low, top_y + top_high), w, 0.11 * size))
            elif kind == "overbar":
                x_atoms = self.tokenize_inline(children[0], size)
                atoms.append(("overbar", x_atoms, measure_atoms(x_atoms), 0.04 * size))
            elif kind in ("sup", "sub"):
                script_atoms = self.tokenize_inline(children[0], size * 0.62)
                atoms.append((kind, script_atoms, measure_atoms(script_atoms), 0.05 * size))
            elif kind == "han":
                for word in jieba.cut(run, HMM=False):
                    for j, c in enumerate(word):
                        self.seen[c] += 1
                        idx = self.seen[c]
                        im, wr, hr = self.resolve_han(c, idx)
                        gap = 0.085 + (0.075 if j == len(word) - 1 else 0.0) + 0.05 * max(0.0, 0.75 - wr)
                        atoms.append(("han", (im, hr * size), wr * size, size * gap))
            else:
                emit_plain(run, size)
        return atoms

    def draw_atoms_at(
        self,
        canvas,
        atoms: list[tuple],
        x: float,
        baseline_y: float,
        size: float,
        text_for_search: str = "",
    ) -> None:
        """Render atoms using pure vector ink + invisible searchable PDF text layer."""
        if not atoms:
            return
        total = measure_atoms(atoms)
        phase = (crc32(text_for_search.encode("utf-8")) % 801) * 0.01

        def paint(parts: list[tuple], px: float, py: float, local_sz: float, wobble: bool = True) -> None:
            start = px
            for i, (kind, val, w, after) in enumerate(parts):
                wave = (
                    (
                        0.042 * sin((px - start) / max(1.0, size) * 0.54 + phase)
                        + 0.018 * sin(i * 1.8 + phase)
                    )
                    * local_sz
                    if wobble
                    else 0.0
                )
                if kind == "han":
                    (mask, shade), h = val
                    draw_mask(
                        canvas,
                        mask,
                        px,
                        py + wave + (0.76 * local_sz - h) / 2.0 - 0.08 * local_sz,
                        w,
                        h,
                        shade,
                        backend=self.backend,
                    )
                elif kind == "photo":
                    (mask, shade), h, bottom = val
                    draw_mask(
                        canvas,
                        mask,
                        px,
                        py + wave * 0.45 + bottom,
                        w,
                        h,
                        shade,
                        backend=self.backend,
                    )
                elif kind == "vector":
                    ch, h, bottom, seed = val
                    draw_vector_glyph(canvas, ch, px, py + wave * 0.45 + bottom, w, h, seed)
                elif kind == "radical":
                    entries, bottom, roof, hook_w = val
                    hook_h = (roof - bottom) / 0.93
                    draw_vector_glyph(canvas, "√", px, py + bottom, hook_w, hook_h, i)
                    paint(entries, px + hook_w, py, local_sz, wobble=False)
                    fraction_bar(canvas, px + 0.92 * hook_w, py + roof, px + w, local_sz * 0.76, i)
                elif kind == "frac":
                    top_e, bot_e, top_y, bot_y, _, _ = val
                    for entries, off in ((top_e, top_y), (bot_e, bot_y)):
                        ew = measure_atoms(entries)
                        paint(entries, px + (w - ew) / 2.0, py + off, 0.62 * local_sz, wobble=False)
                    fraction_bar(
                        canvas,
                        px + 0.03 * local_sz,
                        py + 0.36 * local_sz,
                        px + w - 0.03 * local_sz,
                        local_sz * 0.92,
                        crc32(f"{text_for_search}:{px:.2f}".encode()),
                    )
                elif kind == "summation":
                    sig_w, sub_e, sup_e = val
                    sig_x = px + (w - sig_w) / 2.0
                    draw_vector_glyph(canvas, "Σ", sig_x, py - 0.02 * local_sz, sig_w, 0.78 * local_sz, i)
                    paint(sub_e, px + (w - measure_atoms(sub_e)) / 2.0, py - 0.38 * local_sz, 0.50 * local_sz, wobble=False)
                    paint(sup_e, px + (w - measure_atoms(sup_e)) / 2.0, py + 0.80 * local_sz, 0.50 * local_sz, wobble=False)
                elif kind == "overbar":
                    paint(val, px, py, local_sz, wobble=False)
                    fraction_bar(
                        canvas,
                        px + 0.04 * local_sz,
                        py + 0.88 * local_sz,
                        px + w - 0.04 * local_sz,
                        local_sz * 0.85,
                        i + 77,
                    )
                elif kind == "sup":
                    paint(val, px, py + 0.44 * local_sz, 0.62 * local_sz, wobble=False)
                elif kind == "sub":
                    paint(val, px, py - 0.19 * local_sz, 0.62 * local_sz, wobble=False)
                elif kind == "font":
                    canvas.saveState()
                    canvas.setFillGray(0.14)
                    face = self.cjk_font_name if ord(val) >= 0x2E80 else self.latin_font_name
                    canvas.setFont(face, local_sz * 0.85)
                    canvas.drawString(px, py, val)
                    canvas.restoreState()
                px += w + after

        paint(atoms, x, baseline_y, size, wobble=True)

        # Invisible searchable text layer (RenderMode 3)
        clean_search = re.sub(r"\[\[|\]\]|_\{|\^\{|\{|\}", "", text_for_search).replace("|", "/")
        if clean_search.strip() and total > 0:
            obj = canvas.beginText(x, baseline_y)
            fonts = [
                (self.cjk_font_name if ord(c) >= 0x2E80 else self.latin_font_name, c)
                for c in clean_search
            ]
            sw = sum(pdfmetrics.stringWidth(c, face, size) for face, c in fonts)
            if sw > 0:
                obj.setHorizScale(100.0 * total / sw)
            obj.setTextRenderMode(3)
            last = None
            for face, c in fonts:
                if face != last:
                    obj.setFont(face, size)
                    last = face
                obj.textOut(c)
            canvas.drawText(obj)

    def draw_hand_table(
        self,
        canvas,
        page_h: float,
        x0: float,
        top_y: float,
        col_widths: list[float],
        row_heights: list[float],
        rows_data: list[list[str]],
        font_size: float = 10.8,
    ) -> None:
        """Draw a hand-ruled vector table with centered handwritten cell contents."""
        total_w = sum(col_widths)
        total_h = sum(row_heights)
        y = top_y
        for r_i in range(len(row_heights) + 1):
            w_line = 0.85 if r_i in (0, 1, len(row_heights)) else 0.50
            pen_line(canvas, page_h, x0, page_h - y, x0 + total_w, page_h - y, w_line)
            if r_i < len(row_heights):
                y -= row_heights[r_i]
        x = x0
        for c_i in range(len(col_widths) + 1):
            w_line = 0.85 if c_i in (0, len(col_widths)) else 0.50
            pen_line(canvas, page_h, x, page_h - top_y, x, page_h - (top_y - total_h), w_line)
            if c_i < len(col_widths):
                x += col_widths[c_i]

        y = top_y
        for r_i, (rh, row_cells) in enumerate(zip(row_heights, rows_data)):
            x = x0
            for c_i, cw in enumerate(col_widths):
                cell_txt = row_cells[c_i] if c_i < len(row_cells) else ""
                if cell_txt:
                    sz = font_size if r_i == 0 else font_size * 0.95
                    atoms = self.tokenize_inline(cell_txt, sz)
                    tw = measure_atoms(atoms)
                    scale = min(1.0, (cw - min(8.0, cw / 2.0)) / tw) if tw > 0 else 1.0
                    low, high = measure_ink_bounds(atoms, sz)
                    scale = min(scale, (rh - min(4.0, rh / 2.0)) / max(1.0, high - low))
                    cx = x + (cw - tw * scale) / 2.0
                    cy = y - rh / 2.0 - (low + high) * scale / 2.0
                    canvas.saveState()
                    canvas.translate(cx, cy)
                    canvas.scale(scale, scale)
                    self.draw_atoms_at(canvas, atoms, 0.0, 0.0, sz, cell_txt)
                    canvas.restoreState()
                x += cw
            y -= rh

    def split_breakable_units(self, text: str) -> list[str]:
        units: list[str] = []
        for kind, run, _ in iter_inline_runs(text):
            if kind == "han":
                for word in jieba.cut(run, HMM=False):
                    units.extend(word if len(word) > 8 else [word])
            elif kind == "plain":
                units.extend(_PLAIN_CHUNK_RE.findall(run))
            elif kind in ("sup", "sub") and units and not units[-1].isspace():
                units[-1] += run
            else:
                units.append(run)

        merged: list[str] = []
        i = 0
        while i < len(units):
            u = units[i]
            if u in NO_BREAK_BEFORE and merged and not merged[-1].isspace():
                merged[-1] += u
                i += 1
            elif u in NO_BREAK_AFTER and i + 1 < len(units) and not units[i + 1].isspace():
                units[i + 1] = u + units[i + 1]
                i += 1
            else:
                merged.append(u)
                i += 1
        return merged

    def wrap_paragraph(
        self,
        text: str,
        size: float,
        max_width: float,
        first_indent: float = 0.0,
        cont_indent: float = 0.0,
    ) -> list[tuple[float, str, list[tuple], float]]:
        if not text:
            return [(0.0, "", [], 0.0)]
        units = self.split_breakable_units(text)
        lines: list[tuple[float, str, list[tuple], float]] = []
        cur_units: list[str] = []
        cur_str = ""
        cur_indent = first_indent

        for u in units:
            if not cur_units and u.isspace():
                continue
            cand = cur_str + u
            cand_w = measure_atoms(self.tokenize_inline(cand, size))
            if cur_units and cur_indent + cand_w > max_width:
                line_str = cur_str.rstrip()
                atoms = self.tokenize_inline(line_str, size)
                lines.append((cur_indent, line_str, atoms, measure_atoms(atoms)))
                cur_indent = cont_indent
                if u.isspace():
                    cur_units = []
                    cur_str = ""
                else:
                    cur_units = [u]
                    cur_str = u
            else:
                cur_units.append(u)
                cur_str = cand

        if cur_str.strip():
            line_str = cur_str.rstrip()
            atoms = self.tokenize_inline(line_str, size)
            lines.append((cur_indent, line_str, atoms, measure_atoms(atoms)))
        return lines


def measure_atoms(atoms: list[tuple]) -> float:
    return sum(a[2] + a[3] for a in atoms)


def measure_ink_bounds(atoms: list[tuple], size: float) -> tuple[float, float]:
    """Estimate vertical ink extents relative to a baseline for stacked math layout."""
    low, high = 0.0, 0.0
    for kind, val, _, _ in atoms:
        if kind == "han":
            _, height = val
            bottom = (0.76 * size - height) / 2.0 - 0.08 * size
            top = bottom + height
        elif kind == "vector" or kind == "photo":
            _, height, bottom, *_ = val
            top = bottom + height
        elif kind == "radical":
            _, bottom, top, _ = val
        elif kind == "frac":
            bottom, top = val[-2:]
        elif kind in ("sup", "sub"):
            offset = (0.44 if kind == "sup" else -0.19) * size
            bottom, top = measure_ink_bounds(val, 0.62 * size)
            bottom, top = bottom + offset, top + offset
        elif kind == "summation":
            _, lower, upper = val
            bottom = measure_ink_bounds(lower, 0.50 * size)[0] - 0.38 * size
            top = measure_ink_bounds(upper, 0.50 * size)[1] + 0.80 * size
        elif kind in ("overbar", "font"):
            bottom, top = -0.16 * size, 0.88 * size
        else:
            continue
        low, high = min(low, bottom), max(high, top)
    return low, high


@dataclass
class _LineItem:
    indent: float
    text: str
    atoms: list[tuple]
    width: float
    size: float
    centered: bool = False
    rows_needed: int = 1


@dataclass
class _TableItem:
    rows_data: list[list[str]]
    rows_needed: int



def _supplement_target(
    dest_pdf: Path, supplement_pdf: str | Path | None, *sources: Path
) -> Path | None:
    if supplement_pdf in (None, "none", ""):
        return None
    target = (
        dest_pdf.with_name(f"{dest_pdf.stem}_supplement.pdf")
        if supplement_pdf == "auto"
        else Path(supplement_pdf).resolve()
    )
    for candidate in (target, target.with_suffix(".sheet.json")):
        for protected in (dest_pdf, *sources):
            if candidate == protected or (
                candidate.exists() and protected.exists() and candidate.samefile(protected)
            ):
                raise ValueError("Supplement output must differ from the document and template inputs")
    return target

def render_markdown_to_pdf(
    markdown_text: str,
    dest_pdf: str | Path,
    profile: GlyphProfile,
    *,
    paper_style: str = "lined-red",
    body_size: float = 12.6,
    title_size: float = 16.4,
    backend: str = "auto",
    medians_path: str | Path | None = None,
    cjk_font: str | Path | None = None,
    supplement_pdf: str | Path | None = "auto",
    domain_terms: list[str] | None = None,
    title: str | None = None,
) -> RenderResult:
    """Render Markdown (+ Chinese + LaTeX/native math + tables) to a pure-vector handwritten PDF."""
    blocks: list[DocBlock] = parse_markdown_document(markdown_text)
    dest_pdf = Path(dest_pdf).resolve()
    target_supp = _supplement_target(dest_pdf, supplement_pdf)
    dest_pdf.parent.mkdir(parents=True, exist_ok=True)

    engine = HandwritingEngine(
        profile,
        medians_path=medians_path,
        backend=backend,
        cjk_font=cjk_font,
        domain_terms=domain_terms,
    )

    all_texts: list[str] = []
    for blk in blocks:
        if blk.text:
            all_texts.append(blk.text)
        if blk.rows:
            for row in blk.rows:
                all_texts.extend(row)
    engine.preload_han(all_texts)

    # Convert blocks into paginated flow items
    items: list[_LineItem | _TableItem] = []
    doc_title = title or "RealInk Document"
    for blk in blocks:
        if blk.kind == "title":
            doc_title = blk.text
            atoms = engine.tokenize_inline(blk.text, title_size)
            items.append(_LineItem(0.0, blk.text, atoms, measure_atoms(atoms), title_size, centered=True))
            items.append(_LineItem(0.0, "", [], 0.0, body_size))
        elif blk.kind == "heading":
            sz = body_size * (1.14 if blk.level == 2 else 1.06)
            for ind, s, at, w in engine.wrap_paragraph(blk.text, sz, WRITING_WIDTH):
                items.append(_LineItem(ind, s, at, w, sz))
        elif blk.kind == "paragraph":
            for ind, s, at, w in engine.wrap_paragraph(blk.text, body_size, WRITING_WIDTH, first_indent=24.0):
                items.append(_LineItem(ind, s, at, w, body_size))
        elif blk.kind == "bullet":
            for ind, s, at, w in engine.wrap_paragraph(blk.text, body_size, WRITING_WIDTH, first_indent=10.0, cont_indent=22.0):
                items.append(_LineItem(ind, s, at, w, body_size))
        elif blk.kind == "blank":
            items.append(_LineItem(0.0, "", [], 0.0, body_size))
        elif blk.kind == "table" and blk.rows:
            header, *body = blk.rows
            rows_per_chunk = ROW_COUNT - 2
            for offset in range(0, max(1, len(body)), rows_per_chunk):
                rows = [header, *body[offset : offset + rows_per_chunk]]
                items.append(_TableItem(rows, len(rows) + 1))

    # Paginate items across A4 rows
    pages: list[list[tuple[int, _LineItem | _TableItem]]] = [[]]
    cur_row = 0
    for item in items:
        rn = item.rows_needed
        if cur_row == 0 and isinstance(item, _LineItem) and not item.text:
            continue
        if cur_row + rn > ROW_COUNT:
            pages.append([])
            cur_row = 0
            if isinstance(item, _LineItem) and not item.text:
                continue
        pages[-1].append((cur_row, item))
        cur_row += rn
    while len(pages) > 1 and not pages[-1]:
        pages.pop()

    c = rl_canvas.Canvas(str(dest_pdf), pagesize=A4, pageCompression=1)
    c.setTitle(doc_title)
    rng = Random(engine.seed)
    total_pages = len(pages)

    for page_idx, placed in enumerate(pages, 1):
        accent = draw_paper_background(c, style=paper_style)
        for row_idx, item in placed:
            if isinstance(item, _LineItem):
                if not item.text:
                    continue
                if item.centered:
                    x = START_X + max(0.0, (WRITING_WIDTH - item.width) / 2.0)
                    base_y = row_bottom_y(row_idx) + 8.0
                else:
                    x = START_X + item.indent
                    base_y = row_bottom_y(row_idx) + 8.4 + rng.uniform(-0.3, 0.3)
                scale = min(1.0, (END_X - x) / item.width) if item.width > 0 else 1.0
                row_bottom = row_bottom_y(row_idx)
                low, high = measure_ink_bounds(item.atoms, item.size)
                scale = min(scale, (ROW_STEP - 3.0) / max(1.0, high - low))
                base_y = max(row_bottom + 1.5 - low * scale, base_y)
                base_y = min(row_bottom + ROW_STEP - 1.5 - high * scale, base_y)
                if scale < 1.0:
                    c.saveState()
                    c.translate(x, base_y)
                    c.scale(scale, scale)
                    engine.draw_atoms_at(c, item.atoms, 0.0, 0.0, item.size, item.text)
                    c.restoreState()
                else:
                    engine.draw_atoms_at(c, item.atoms, x, base_y, item.size, item.text)
            elif isinstance(item, _TableItem):
                top_y = TOP_Y - row_idx * ROW_STEP - 6.0
                n_cols = max(len(r) for r in item.rows_data)
                col_w = WRITING_WIDTH / max(1, n_cols)
                col_widths = [col_w] * n_cols
                avail_h = item.rows_needed * ROW_STEP - 12.0
                rh = min(24.0, avail_h / max(1, len(item.rows_data)))
                row_heights = [rh] * len(item.rows_data)
                engine.draw_hand_table(c, PAGE_H, START_X, top_y, col_widths, row_heights, item.rows_data)

        c.setFont(engine.latin_font_name, 9.5)
        c.setFillColor(accent)
        c.drawCentredString(PAGE_W / 2.0, TOP_Y - ROW_COUNT * ROW_STEP - 22.0, f"{page_idx} / {total_pages}")
        c.showPage()
    c.save()

    # Optional automatic fiducial supplement sheet for unseen Han characters
    supp_pdf_out: Path | None = None
    supp_meta_out: Path | None = None
    fallback_sorted = sorted(engine.fallback_han_used)
    if fallback_sorted and target_supp is not None:
        supp_pdf_out, supp_meta_out = generate_supplement_sheet(
            fallback_sorted,
            target_supp,
            title=f"{doc_title} · 笔迹补写表",
            cjk_font=cjk_font,
        )

    return RenderResult(
        pdf_path=dest_pdf,
        pages=total_pages,
        backend=engine.backend,
        total_unique_han=len(engine.used_han),
        real_photo_han=sorted(engine.real_han_used),
        fallback_han=fallback_sorted,
        supplement_pdf=supp_pdf_out,
        supplement_meta=supp_meta_out,
        font_fallbacks=sorted(engine.font_fallbacks),
    )


def render_template_overlay(
    spec_path: str | Path,
    dest_pdf: str | Path,
    profile: GlyphProfile,
    *,
    backend: str = "auto",
    medians_path: str | Path | None = None,
    cjk_font: str | Path | None = None,
    supplement_pdf: str | Path | None = "auto",
) -> RenderResult:
    """Overlay pure-vector handwritten fields onto an existing PDF template from a JSON spec.

    Spec JSON schema:
    ```json
    {
      "template_pdf": "path/to/form.pdf",
      "title": "Lab Report",
      "fields": [
        {"page": 1, "x": 120, "y_top": 220, "width": 360, "size": 12.0, "line_height": 24.0, "text": "..."}
      ]
    }
    ```
    """
    spec_file = Path(spec_path).resolve()
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    template_ref = Path(spec["template_pdf"])
    if not template_ref.is_absolute():
        template_ref = (spec_file.parent / template_ref).resolve()
    if not template_ref.is_file():
        raise FileNotFoundError(f"Template PDF not found: {template_ref}")

    dest_pdf = Path(dest_pdf).resolve()
    if dest_pdf == template_ref or (dest_pdf.exists() and dest_pdf.samefile(template_ref)):
        raise ValueError("Output PDF must differ from the template PDF")
    target_supp = _supplement_target(dest_pdf, supplement_pdf, template_ref, spec_file)
    dest_pdf.parent.mkdir(parents=True, exist_ok=True)
    fields = spec.get("fields", [])

    engine = HandwritingEngine(
        profile,
        medians_path=medians_path,
        backend=backend,
        cjk_font=cjk_font,
        domain_terms=spec.get("domain_terms"),
    )
    normalized_texts = [normalize_math_markup(f.get("text", "")) for f in fields]
    engine.preload_han(normalized_texts)

    with pymupdf.open(str(template_ref)) as doc:
        page_sizes = [(p.rect.width, p.rect.height) for p in doc]

    if not page_sizes:
        raise ValueError("Template PDF has no pages")

    by_page: dict[int, list[tuple[dict, str]]] = {}
    for field_spec, norm_txt in zip(fields, normalized_texts):
        pno = int(field_spec.get("page", 1))
        if not 1 <= pno <= len(page_sizes):
            raise ValueError(f"Overlay field page {pno} is outside the template")
        by_page.setdefault(pno, []).append((field_spec, norm_txt))

    with tempfile.TemporaryDirectory() as tmpdir:
        overlay_pdf = Path(tmpdir) / "overlay.pdf"
        c = rl_canvas.Canvas(str(overlay_pdf), pagesize=page_sizes[0], pageCompression=1)
        for pno, (pw, ph) in enumerate(page_sizes, 1):
            c.setPageSize((pw, ph))
            for field_spec, norm_txt in by_page.get(pno, []):
                x = float(field_spec["x"])
                y_top = float(field_spec["y_top"])
                max_w = min(pw - x, float(field_spec.get("width", pw - x - 40.0)))
                size = float(field_spec.get("size", 12.0))
                lh = float(field_spec.get("line_height", size * 1.9))
                if x < 0 or not 0 <= y_top <= ph or min(max_w, size, lh) <= 0:
                    raise ValueError(f"Invalid overlay field dimensions on page {pno}")
                y_cursor = ph - y_top
                for para in norm_txt.split("\n"):
                    for ind, line_str, atoms, width in engine.wrap_paragraph(para, size, max_w):
                        if line_str:
                            scale = min(1.0, (max_w - ind) / width)
                            if y_cursor < 0:
                                raise ValueError(f"Overlay field extends below page {pno}")
                            c.saveState()
                            c.translate(x + ind, y_cursor)
                            c.scale(scale, scale)
                            engine.draw_atoms_at(c, atoms, 0, 0, size, line_str)
                            c.restoreState()
                        y_cursor -= lh
            c.showPage()
        c.save()
        merge_overlay_onto_template(template_ref, overlay_pdf, dest_pdf)

    supp_pdf_out: Path | None = None
    supp_meta_out: Path | None = None
    fallback_sorted = sorted(engine.fallback_han_used)
    if fallback_sorted and target_supp is not None:
        supp_pdf_out, supp_meta_out = generate_supplement_sheet(
            fallback_sorted,
            target_supp,
            title=f"{spec.get('title', dest_pdf.stem)} · 笔迹补写表",
            cjk_font=cjk_font,
        )

    return RenderResult(
        pdf_path=dest_pdf,
        pages=len(page_sizes),
        backend=engine.backend,
        total_unique_han=len(engine.used_han),
        real_photo_han=sorted(engine.real_han_used),
        fallback_han=fallback_sorted,
        supplement_pdf=supp_pdf_out,
        supplement_meta=supp_meta_out,
        font_fallbacks=sorted(engine.font_fallbacks),
    )

"""Isolated per-user personal handwriting glyph bank & style model store."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from .config import resolve_profile_dir
from .stroke_model import default_style_model, fit_style_model, load_medians


class GlyphProfile:
    """Manages real photographed glyph exemplars and a fitted pen-style model on disk.

    Stored outside the code repository (default: ~/.realink-pdf/profiles/<name>) so
    personal handwriting samples never leak into Git.
    """

    def __init__(self, root: str | Path = "default") -> None:
        self.root = resolve_profile_dir(root)
        self.glyphs_dir = self.root / "glyphs"
        self.meta_path = self.root / "profile.json"
        self.style_path = self.root / "style-model.json"
        self._cache: dict[str, list[tuple[str, Image.Image]]] = {}

    def ensure(self) -> None:
        self.glyphs_dir.mkdir(parents=True, exist_ok=True)
        if not self.meta_path.is_file():
            self._write_meta(
                {
                    "version": 1,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                    "sources": [],
                }
            )

    def _read_meta(self) -> dict:
        if self.meta_path.is_file():
            return json.loads(self.meta_path.read_text(encoding="utf-8"))
        return {"version": 1, "sources": []}

    def _write_meta(self, data: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        self.meta_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _char_key(char: str) -> str:
        return f"u{ord(char):04x}"

    def _char_dir(self, char: str) -> Path:
        return self.glyphs_dir / self._char_key(char)

    def add_glyph(self, char: str, mask: Image.Image, *, source: str = "sheet") -> Path:
        """Store one grayscale alpha ink mask exemplar for `char` (newest prioritized)."""
        if len(char) != 1:
            raise ValueError(f"Expected a single character, got {char!r}")
        if not source or any(c in source for c in "/\\\0"):
            raise ValueError("Source tag must be a nonempty filename label")
        clean = mask.convert("L")
        if not clean.getbbox():
            raise ValueError("Empty glyph mask")
        self.ensure()
        cdir = self._char_dir(char)
        cdir.mkdir(parents=True, exist_ok=True)
        next_idx = 1 + max((self._exemplar_index(path) for path in cdir.glob("*.png")), default=0)
        dest = cdir / f"{next_idx:03d}_{source}.png"
        clean.save(dest)
        self._cache.pop(char, None)
        return dest

    def record_source(self, source_info: dict) -> None:
        self.ensure()
        meta = self._read_meta()
        meta.setdefault("sources", []).append(
            {"timestamp": datetime.now(timezone.utc).isoformat(), **source_info}
        )
        self._write_meta(meta)

    def list_chars(self) -> list[str]:
        if not self.glyphs_dir.is_dir():
            return []
        chars: list[str] = []
        for entry in sorted(self.glyphs_dir.iterdir()):
            if entry.is_dir() and entry.name.startswith("u") and any(entry.glob("*.png")):
                try:
                    chars.append(chr(int(entry.name[1:], 16)))
                except ValueError:
                    continue
        return chars

    @staticmethod
    def _exemplar_index(path: Path) -> int:
        prefix = path.name.partition("_")[0]
        return int(prefix) if prefix.isdecimal() else 0

    def get_exemplars(self, char: str) -> list[tuple[str, Image.Image]]:
        """Return all stored (label, L-mode PIL Image) exemplars for `char`, newest first."""
        if char in self._cache:
            return self._cache[char]
        cdir = self._char_dir(char)
        if not cdir.is_dir():
            return []
        files = sorted(cdir.glob("*.png"), key=self._exemplar_index, reverse=True)
        items: list[tuple[str, Image.Image]] = []
        for fp in files:
            with Image.open(fp) as im:
                mask = im.convert("L")
                if mask.getbbox():
                    items.append((fp.stem, mask))
        self._cache[char] = items
        return items

    def all_samples(self) -> dict[str, list[tuple[str, Image.Image]]]:
        return {ch: self.get_exemplars(ch) for ch in self.list_chars()}

    def load_style_model(self) -> dict:
        if self.style_path.is_file():
            return json.loads(self.style_path.read_text(encoding="utf-8"))
        return default_style_model()

    def save_style_model(self, model: dict, receipt: dict | None = None) -> Path:
        self.ensure()
        self.style_path.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
        if receipt is not None:
            meta = self._read_meta()
            meta["style_model_receipt"] = receipt
            self._write_meta(meta)
        return self.style_path

    def refit_style_model(self, medians_path: str | Path) -> tuple[dict, dict]:
        """Refit personal stroke-fallback style model from all Han glyphs in this profile."""
        han_chars = [c for c in self.list_chars() if "\u3400" <= c <= "\u9fff"]
        medians = load_medians(medians_path, han_chars)
        samples = {c: self.get_exemplars(c) for c in han_chars if c in medians}
        model, receipt = fit_style_model(medians, samples)
        self.save_style_model(model, receipt)
        return model, receipt

    def stats(self) -> dict:
        chars = self.list_chars()
        han = [c for c in chars if "\u3400" <= c <= "\u9fff"]
        ascii_chars = [c for c in chars if c.isascii()]
        total_masks = sum(len(list(self._char_dir(c).glob("*.png"))) for c in chars)
        meta = self._read_meta()
        return {
            "profile_dir": str(self.root),
            "unique_chars": len(chars),
            "han_chars": len(han),
            "ascii_chars": len(ascii_chars),
            "total_exemplars": total_masks,
            "has_fitted_style_model": self.style_path.is_file(),
            "style_model_receipt": meta.get("style_model_receipt"),
            "ingest_count": len(meta.get("sources", [])),
        }

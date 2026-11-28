"""Cross-platform paths, profile resolution, and font discovery."""

from __future__ import annotations

import os
from pathlib import Path

from reportlab import rl_config
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont


def get_home_dir() -> Path:
    """Return the local user data root (~/.realink-pdf or $REALINK_HOME)."""
    override = os.environ.get("REALINK_HOME")
    if override:
        return Path(override).expanduser().resolve()
    return (Path.home() / ".realink-pdf").resolve()


def get_assets_dir() -> Path:
    """Return cached runtime assets directory (MakeMeAHanzi graphics.txt, open fonts)."""
    return get_home_dir() / "assets"


def get_profiles_dir() -> Path:
    """Return root directory for isolated personal handwriting profiles."""
    return get_home_dir() / "profiles"


def resolve_profile_dir(profile: str | Path = "default") -> Path:
    """Resolve either a named profile under ~/.realink-pdf/profiles or an explicit path."""
    p = Path(profile).expanduser()
    if p.is_absolute() or os.sep in str(profile) or "/" in str(profile):
        return p.resolve()
    return (get_profiles_dir() / str(profile)).resolve()


def find_medians_file(explicit: str | Path | None = None) -> Path | None:
    """Locate MakeMeAHanzi graphics.txt from explicit arg, env var, or local asset cache."""
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    env_path = os.environ.get("REALINK_MEDIANS")
    if env_path:
        candidates.append(Path(env_path).expanduser())
    candidates.append(get_assets_dir() / "graphics.txt")
    for path in candidates:
        if path.is_file() and path.stat().st_size > 0:
            return path.resolve()
    return None


def _candidate_latin_fonts() -> list[Path]:
    assets = get_assets_dir()
    return [
        assets / "DejaVuSerif.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf"),
        Path("/usr/share/fonts/TTF/DejaVuSerif.ttf"),
        *(Path(directory) / "Vera.ttf" for directory in rl_config.TTFSearchPath),
    ]


def _candidate_cjk_fonts() -> list[Path]:
    assets = get_assets_dir()
    env_font = os.environ.get("REALINK_CJK_FONT")
    out: list[Path] = []
    if env_font:
        out.append(Path(env_font).expanduser())
    out.extend(
        [
            assets / "LXGWWenKai-Regular.ttf",
            assets / "NotoSerifCJKsc-Regular.otf",
            assets / "NotoSansCJKsc-Regular.otf",
            Path("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc"),
            Path("/usr/share/fonts/truetype/arphic/ukai.ttc"),
            Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
        ]
    )
    return out


def ensure_pdf_fonts(cjk_font_path: str | Path | None = None) -> tuple[str, str]:
    """Register cross-platform CJK and Latin fonts for searchable layers & guide sheets.

    Always succeeds offline: falls back to ReportLab's built-in UnicodeCIDFont
    (`STSong-Light`) for CJK and built-in `Helvetica` for Latin if no TTF is found.
    Returns `(cjk_font_name, latin_font_name)`.
    """
    registered = set(pdfmetrics.getRegisteredFontNames())

    # 1. CJK font (prefer TTF/OTF if available and ReportLab-compatible, else built-in CID font)
    cjk_name = "RealInkCJK"
    if cjk_name not in registered:
        chosen_cjk: Path | None = None
        if cjk_font_path:
            p = Path(cjk_font_path).expanduser()
            if p.is_file():
                chosen_cjk = p
        if chosen_cjk is None:
            for cand in _candidate_cjk_fonts():
                if cand.is_file() and cand.suffix.lower() == ".ttf":
                    chosen_cjk = cand
                    break
        if chosen_cjk is not None:
            try:
                pdfmetrics.registerFont(TTFont(cjk_name, str(chosen_cjk)))
                registered.add(cjk_name)
            except Exception:
                chosen_cjk = None
        if cjk_name not in registered:
            cjk_name = "STSong-Light"
            if cjk_name not in registered:
                pdfmetrics.registerFont(UnicodeCIDFont(cjk_name))
                registered.add(cjk_name)

    # 2. Latin / Math searchable font
    latin_name = "RealInkLatin"
    if latin_name not in registered:
        chosen_latin: Path | None = None
        for cand in _candidate_latin_fonts():
            if cand.is_file() and cand.suffix.lower() == ".ttf":
                chosen_latin = cand
                break
        if chosen_latin is not None:
            try:
                pdfmetrics.registerFont(TTFont(latin_name, str(chosen_latin)))
                registered.add(latin_name)
            except Exception:
                chosen_latin = None
        if latin_name not in registered:
            latin_name = "Helvetica"

    return cjk_name, latin_name

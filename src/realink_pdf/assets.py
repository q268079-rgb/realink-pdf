"""On-demand downloader for open-source runtime assets (MakeMeAHanzi & open fonts)."""

from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

from .config import get_assets_dir

MAKEMEAHANZI_GRAPHICS_URL = (
    "https://raw.githubusercontent.com/skishore/makemeahanzi/master/graphics.txt"
)
MAKEMEAHANZI_LICENSE_URL = (
    "https://raw.githubusercontent.com/skishore/makemeahanzi/master/ARPHICPL.TXT"
)
LXGW_WENKAI_URL = (
    "https://github.com/lxgw/LxgwWenKai/releases/latest/download/LXGWWenKai-Regular.ttf"
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _download(url: str, dest: Path, timeout: int = 60) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "realink-pdf/0.2.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as out:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            out.write(chunk)
    tmp.replace(dest)
    return dest


def init_assets(
    *,
    assets_dir: Path | None = None,
    include_font: bool = False,
    force: bool = False,
) -> dict[str, str]:
    """Download MakeMeAHanzi stroke medians (+ license) and optional open CJK font."""
    target_dir = (assets_dir or get_assets_dir()).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, str] = {}

    graphics = target_dir / "graphics.txt"
    if force or not graphics.is_file() or graphics.stat().st_size == 0:
        _download(MAKEMEAHANZI_GRAPHICS_URL, graphics, timeout=120)
    results["graphics.txt"] = str(graphics)

    arphic = target_dir / "ARPHICPL.TXT"
    if force or not arphic.is_file():
        try:
            _download(MAKEMEAHANZI_LICENSE_URL, arphic, timeout=30)
            results["ARPHICPL.TXT"] = str(arphic)
        except Exception:
            pass

    if include_font:
        font = target_dir / "LXGWWenKai-Regular.ttf"
        if force or not font.is_file() or font.stat().st_size == 0:
            _download(LXGW_WENKAI_URL, font, timeout=120)
        results["LXGWWenKai-Regular.ttf"] = str(font)

    return results

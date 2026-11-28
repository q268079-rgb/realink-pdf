"""Command-line interface for realink-pdf (`realink`)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .assets import init_assets
from .config import find_medians_file
from .extractor import extract_sheet_photo
from .ink_ops import make_synthetic_glyph
from .profile import GlyphProfile
from .qa import verify_pdf
from .renderer import render_markdown_to_pdf, render_template_overlay
from .sheet import generate_supplement_sheet
from .vectorize import has_potrace_cli, resolve_backend


def _print_json(data: dict) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2)
    try:
        print(text)
    except UnicodeEncodeError:
        print(json.dumps(data, ensure_ascii=True, indent=2))


def _cmd_init_assets(args: argparse.Namespace) -> int:
    res = init_assets(include_font=args.with_font, force=args.force)
    _print_json({"status": "ok", "assets": res})
    return 0


def _cmd_profile(args: argparse.Namespace) -> int:
    profile = GlyphProfile(args.profile)
    if args.profile_cmd == "status":
        data = profile.stats()
        data["potrace_cli_available"] = has_potrace_cli()
        data["default_backend"] = resolve_backend("auto")
        data["medians_file"] = str(find_medians_file(args.medians)) if find_medians_file(args.medians) else None
        _print_json(data)
        return 0
    if args.profile_cmd == "fit":
        medians = find_medians_file(args.medians)
        if medians is None:
            print("Error: MakeMeAHanzi graphics.txt not found. Run `realink init-assets` or pass --medians.", file=sys.stderr)
            return 2
        _, receipt = profile.refit_style_model(medians)
        _print_json({"status": "ok", "profile": str(profile.root), "receipt": receipt})
        return 0
    return 1


def _cmd_sheet(args: argparse.Namespace) -> int:
    chars = args.chars or ""
    if args.chars_file:
        chars += Path(args.chars_file).read_text(encoding="utf-8")
    pdf_path, meta_path = generate_supplement_sheet(
        chars,
        args.output,
        title=args.title,
        repeats=args.repeats,
        cjk_font=args.cjk_font,
    )
    _print_json({"status": "ok", "sheet_pdf": str(pdf_path), "sheet_meta": str(meta_path)})
    return 0


def _cmd_extract(args: argparse.Namespace) -> int:
    profile = GlyphProfile(args.profile)
    medians = find_medians_file(args.medians) if not args.no_refit else None
    result = extract_sheet_photo(
        args.photo,
        args.meta,
        profile,
        page=args.page,
        source_tag=args.source_tag,
        qa_contact_path=args.qa_contact,
        medians_path=medians,
    )
    _print_json({"status": "ok", **result})
    return 0


def _cmd_render(args: argparse.Namespace) -> int:
    profile = GlyphProfile(args.profile)
    md_text = Path(args.input).read_text(encoding="utf-8")
    terms = args.domain_terms.split() if args.domain_terms else None
    res = render_markdown_to_pdf(
        md_text,
        args.output,
        profile,
        paper_style=args.paper,
        body_size=args.body_size,
        title_size=args.title_size,
        backend=args.backend,
        medians_path=args.medians,
        cjk_font=args.cjk_font,
        supplement_pdf=args.supplement,
        domain_terms=terms,
        title=args.title,
    )
    qa = verify_pdf(res.pdf_path, qa_dir=args.qa_dir, prefix=res.pdf_path.stem) if args.verify or args.qa_dir else None
    payload = {
        "status": "ok" if (qa is None or qa.passed) else "qa_failed",
        "pdf": str(res.pdf_path),
        "pages": res.pages,
        "backend": res.backend,
        "coverage": {
            "total_unique_han": res.total_unique_han,
            "real_photo_han": len(res.real_photo_han),
            "fallback_han": len(res.fallback_han),
            "real_ratio_pct": round(100.0 * len(res.real_photo_han) / max(1, res.total_unique_han), 1),
            "fallback_chars": "".join(res.fallback_han),
        },
        "supplement_pdf": str(res.supplement_pdf) if res.supplement_pdf else None,
        "supplement_meta": str(res.supplement_meta) if res.supplement_meta else None,
        "font_fallbacks": res.font_fallbacks,
        "qa": qa.to_dict() if qa else None,
    }
    _print_json(payload)
    return 0 if (qa is None or qa.passed) else 1


def _cmd_overlay(args: argparse.Namespace) -> int:
    profile = GlyphProfile(args.profile)
    res = render_template_overlay(
        args.spec,
        args.output,
        profile,
        backend=args.backend,
        medians_path=args.medians,
        cjk_font=args.cjk_font,
        supplement_pdf=args.supplement,
    )
    qa = (
        verify_pdf(res.pdf_path, qa_dir=args.qa_dir, prefix=res.pdf_path.stem, allow_raster=True, expect_a4=False)
        if args.verify or args.qa_dir
        else None
    )
    _print_json(
        {
            "status": "ok" if (qa is None or qa.passed) else "qa_failed",
            "pdf": str(res.pdf_path),
            "pages": res.pages,
            "backend": res.backend,
            "fallback_chars": "".join(res.fallback_han),
            "supplement_pdf": str(res.supplement_pdf) if res.supplement_pdf else None,
            "qa": qa.to_dict() if qa else None,
        }
    )
    return 0 if (qa is None or qa.passed) else 1


def _cmd_verify(args: argparse.Namespace) -> int:
    qa = verify_pdf(
        args.pdf,
        qa_dir=args.qa_dir,
        prefix=args.prefix or Path(args.pdf).stem,
        dpi=args.dpi,
        allow_raster=args.allow_raster,
        expect_a4=not args.any_size,
    )
    _print_json(qa.to_dict())
    return 0 if qa.passed else 1


def _cmd_demo(args: argparse.Namespace) -> int:
    out_dir = Path(args.output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    profile = GlyphProfile(out_dir / "synthetic_profile")

    sample_md = """# 物理光学与概率统计笔记示例

## 一、空气劈尖等厚干涉公式

当单色光垂直入射空气劈尖时，相邻明纹或暗纹间距 $b$ 与劈尖倾角 $\\theta$ 满足：

$b = \\frac{\\lambda}{2\\theta}$ ，故微细丝直径 $D = \\frac{L\\lambda}{2b} = (33.77 \\pm 0.21)\\ \\mu m$ 。

## 二、中心极限定理与误差表

设随机变量 $X_1, X_2, \\dots, X_n$ 独立同分布，则 $\\bar{X} = \\frac{1}{n} \\sum_{i=1}^{n} X_i$ 近似服从正态分布。

| 组别 | 读数 $x_1$ (mm) | 读数 $x_2$ (mm) | 间距 $b$ (mm) |
| --- | --- | --- | --- |
| 第 1 组 | 47.067 | 41.662 | 0.1802 |
| 第 2 组 | 41.662 | 36.256 | 0.1802 |
| 第 3 组 | 36.256 | 30.849 | 0.1802 |

- 缺字自动回退笔画模型，并生成带四角定位标的《笔迹补写表》供拍照增量入库。
- 全页采用纯矢量三次贝塞尔路径输出，放大 400% 依然锐利无锯齿，并附隐形可搜索文字层。
"""
    # Seed a small synthetic personal subset so the demo showcases real + fallback coverage
    for ch in "物理光学概率统计笔记示例公式空气":
        for rep in range(2):
            profile.add_glyph(ch, make_synthetic_glyph(ch, size=96, seed=rep), source="synthetic")

    demo_pdf = out_dir / "demo_handwritten.pdf"
    res = render_markdown_to_pdf(
        sample_md,
        demo_pdf,
        profile,
        paper_style=args.paper,
        backend=args.backend,
        medians_path=args.medians,
        supplement_pdf=out_dir / "demo_supplement.pdf",
    )
    qa = verify_pdf(demo_pdf, qa_dir=out_dir / "qa", prefix="demo")
    _print_json(
        {
            "status": "ok" if qa.passed else "qa_failed",
            "demo_pdf": str(demo_pdf),
            "supplement_pdf": str(res.supplement_pdf) if res.supplement_pdf else None,
            "backend": res.backend,
            "qa": qa.to_dict(),
        }
    )
    return 0 if qa.passed else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="realink",
        description="realink-pdf: Offline personal handwriting vector PDF engine & AI Agent Skill",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-assets", help="Download MakeMeAHanzi stroke medians (+ optional open CJK font)")
    p_init.add_argument("--with-font", action="store_true", help="Also download LXGW WenKai (OFL) font")
    p_init.add_argument("--force", action="store_true", help="Re-download existing files")
    p_init.set_defaults(func=_cmd_init_assets)

    p_prof = sub.add_parser("profile", help="Inspect or refit a personal handwriting profile")
    p_prof.add_argument("profile_cmd", choices=["status", "fit"])
    p_prof.add_argument("--profile", default="default", help="Profile name or directory path")
    p_prof.add_argument("--medians", default=None, help="Explicit path to MakeMeAHanzi graphics.txt")
    p_prof.set_defaults(func=_cmd_profile)

    p_sheet = sub.add_parser("sheet", help="Generate a printable A4 fiducial-marked handwriting supplement sheet")
    p_sheet.add_argument("--chars", default="", help="Characters to include on the sheet")
    p_sheet.add_argument("--chars-file", default=None, help="UTF-8 text file whose unique characters will be listed")
    p_sheet.add_argument("-o", "--output", required=True, help="Destination supplement sheet PDF path")
    p_sheet.add_argument("--title", default="RealInk 笔迹补写表", help="Sheet title")
    p_sheet.add_argument("--repeats", type=int, default=2, help="Writing boxes per character (1-4)")
    p_sheet.add_argument("--cjk-font", default=None, help="Optional CJK TTF font path")
    p_sheet.set_defaults(func=_cmd_sheet)

    p_ext = sub.add_parser("extract", help="Auto-rectify a photographed fiducial sheet and ingest glyphs into a profile")
    p_ext.add_argument("--photo", required=True, help="Photo/scan image of the completed fiducial sheet")
    p_ext.add_argument("--meta", required=True, help="Corresponding .sheet.json metadata file")
    p_ext.add_argument("--profile", default="default", help="Target profile name or directory path")
    p_ext.add_argument("--page", type=int, default=1, help="Page number in metadata (default: 1)")
    p_ext.add_argument("--source-tag", default="sheet", help="Label tag for extracted exemplars")
    p_ext.add_argument("--qa-contact", default=None, help="Optional PNG path for extracted glyph QA contact sheet")
    p_ext.add_argument("--medians", default=None, help="MakeMeAHanzi graphics.txt path for auto style-model refit")
    p_ext.add_argument("--no-refit", action="store_true", help="Skip refitting stroke style model after extraction")
    p_ext.set_defaults(func=_cmd_extract)

    p_ren = sub.add_parser("render", help="Render a Markdown (+ math) document to a pure-vector handwritten PDF")
    p_ren.add_argument("input", help="Input Markdown / text file")
    p_ren.add_argument("-o", "--output", required=True, help="Destination PDF path")
    p_ren.add_argument("--profile", default="default", help="Personal handwriting profile name or path")
    p_ren.add_argument("--paper", default="lined-red", choices=["lined-red", "lined-gray", "lined-blue", "grid", "blank"])
    p_ren.add_argument("--body-size", type=float, default=12.6, help="Body font size in PDF points")
    p_ren.add_argument("--title-size", type=float, default=16.4, help="Title font size in PDF points")
    p_ren.add_argument("--backend", default="auto", choices=["auto", "potrace", "builtin"])
    p_ren.add_argument("--medians", default=None, help="Explicit MakeMeAHanzi graphics.txt path")
    p_ren.add_argument("--cjk-font", default=None, help="Optional CJK TTF font for searchable layer / supplement sheet")
    p_ren.add_argument("--supplement", default="auto", help="auto | none | custom output path for missing-glyph sheet")
    p_ren.add_argument("--domain-terms", default=None, help="Space-separated Chinese terms to keep tightly grouped")
    p_ren.add_argument("--title", default=None, help="Override PDF document title")
    p_ren.add_argument("--verify", action="store_true", help="Run automated QA checks after rendering")
    p_ren.add_argument("--qa-dir", default=None, help="Directory to export 200 DPI QA preview PNGs")
    p_ren.set_defaults(func=_cmd_render)

    p_ov = sub.add_parser("overlay", help="Overlay pure-vector handwriting onto an existing PDF template")
    p_ov.add_argument("spec", help="JSON overlay specification file")
    p_ov.add_argument("-o", "--output", required=True, help="Destination merged PDF path")
    p_ov.add_argument("--profile", default="default", help="Personal handwriting profile name or path")
    p_ov.add_argument("--backend", default="auto", choices=["auto", "potrace", "builtin"])
    p_ov.add_argument("--medians", default=None, help="Explicit MakeMeAHanzi graphics.txt path")
    p_ov.add_argument("--cjk-font", default=None, help="Optional CJK TTF font path")
    p_ov.add_argument("--supplement", default="auto", help="auto | none | custom output path")
    p_ov.add_argument("--verify", action="store_true", help="Run QA checks after overlay")
    p_ov.add_argument("--qa-dir", default=None, help="Directory to export QA preview PNGs")
    p_ov.set_defaults(func=_cmd_overlay)

    p_ver = sub.add_parser("verify", help="Verify vector paths, zero-raster guarantee, text layer, and SHA-256")
    p_ver.add_argument("pdf", help="PDF path to inspect")
    p_ver.add_argument("--qa-dir", default=None, help="Export QA preview PNGs to this directory")
    p_ver.add_argument("--prefix", default=None, help="Prefix for QA PNG filenames")
    p_ver.add_argument("--dpi", type=int, default=200, help="QA PNG render DPI")
    p_ver.add_argument("--allow-raster", action="store_true", help="Allow raster images (for scanned template overlays)")
    p_ver.add_argument("--any-size", action="store_true", help="Skip strict A4 page-size check")
    p_ver.set_defaults(func=_cmd_verify)

    p_demo = sub.add_parser("demo", help="Run an offline privacy-safe synthetic demo and verify output")
    p_demo.add_argument("-o", "--output-dir", default="demo_output", help="Output directory")
    p_demo.add_argument("--paper", default="lined-red", choices=["lined-red", "lined-gray", "lined-blue", "grid", "blank"])
    p_demo.add_argument("--backend", default="auto", choices=["auto", "potrace", "builtin"])
    p_demo.add_argument("--medians", default=None, help="Explicit MakeMeAHanzi graphics.txt path")
    p_demo.set_defaults(func=_cmd_demo)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

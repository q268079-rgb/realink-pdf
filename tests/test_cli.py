import importlib
import json
import pkgutil
import subprocess
import sys
from pathlib import Path

import pymupdf
from test_sheet_extract import make_sheet_photo

import realink_pdf


def run_cli(*args, exit_code=0):
    proc = subprocess.run(
        [sys.executable, "-W", "error::FutureWarning", "-m", "realink_pdf", *map(str, args)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == exit_code, proc.stderr + proc.stdout
    return json.loads(proc.stdout)


def test_cli_sheet_extract_render_and_verify(tmp_path):
    profile = tmp_path / "profile"
    assert run_cli("profile", "status", "--profile", profile)["unique_chars"] == 0
    sheet = run_cli("sheet", "--chars", "甲乙丙丁", "-o", tmp_path / "sheet.pdf")
    photo, contact = tmp_path / "phone.jpg", tmp_path / "contact.png"
    _, written, _ = make_sheet_photo(Path(sheet["sheet_pdf"]), Path(sheet["sheet_meta"]), photo)
    result = run_cli(
        "extract", "--profile", profile, "--photo", photo, "--meta", sheet["sheet_meta"],
        "--qa-contact", contact, "--no-refit",
    )
    assert result["unique_chars"] == len(written)
    assert contact.is_file()
    assert run_cli("profile", "status", "--profile", profile)["ingest_count"] == 1

    md, pdf = tmp_path / "notes.md", tmp_path / "notes.pdf"
    md.write_text("# CLI Render\n\nSearchable vector handwriting 甲未 with measurements.", encoding="utf-8")
    render = run_cli("render", md, "-o", pdf, "--profile", profile, "--backend", "builtin", "--verify")
    assert render["qa"]["passed"] and render["coverage"]["real_photo_han"] == 1
    assert Path(render["supplement_meta"]).is_file()
    verify = run_cli("verify", pdf, "--qa-dir", tmp_path / "qa")
    assert verify["passed"] and verify["sha256"] == render["qa"]["sha256"]
    assert Path(verify["page_checks"][0]["qa_png"]).is_file()


def test_cli_overlay_and_verify(tmp_path):
    template, spec, result = [tmp_path / name for name in ("template.pdf", "spec.json", "result.pdf")]
    with pymupdf.open() as doc:
        doc.new_page(width=310, height=280)
        doc.save(template)
    spec.write_text(json.dumps({
        "template_pdf": template.name,
        "fields": [{"x": 35, "y_top": 95, "width": 240, "text": "Blank form overlay receipt"}],
    }), encoding="utf-8")
    output = run_cli(
        "overlay", spec, "-o", result, "--profile", tmp_path / "p", "--backend", "builtin", "--verify",
    )
    assert output["qa"]["passed"]
    assert output["qa"]["page_checks"][0]["raster_images"] == 0
    assert run_cli("verify", result, exit_code=1)["passed"] is False
    assert run_cli("verify", result, "--any-size")["passed"]


def test_cli_demo(tmp_path):
    report = run_cli("demo", "-o", tmp_path / "demo", "--backend", "builtin")
    assert report["backend"] == "builtin"
    assert report["qa"]["passed"]
    assert Path(report["supplement_pdf"]).with_suffix(".sheet.json").is_file()


def test_backend_module_imports_are_free_of_future_warnings():
    for module in pkgutil.iter_modules(realink_pdf.__path__, prefix="realink_pdf."):
        if not module.name.endswith(".__main__"):
            importlib.import_module(module.name)


def test_print_json_falls_back_on_cp1252_stdout(monkeypatch):
    import io

    from realink_pdf.cli import _print_json

    buf = io.BytesIO()
    wrapper = io.TextIOWrapper(buf, encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", wrapper)
    _print_json({"chars": "甲未", "ok": True})
    wrapper.flush()
    assert json.loads(buf.getvalue().decode("cp1252")) == {"chars": "甲未", "ok": True}

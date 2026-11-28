# Contributing to `realink-pdf`

Contributions are welcome! Whether it is improving perspective extraction, adding paper templates, extending vector math symbols, or refining the Agent Skill, please follow these guidelines.

## Development Setup

```bash
git clone https://github.com/q268079-rgb/realink-pdf.git
cd realink-pdf
python -m venv .venv
source .venv/bin/activate  # or .venv\Scripts\activate on Windows
pip install -e ".[dev]"
```

## Privacy & Licensing Rules (Important)

- **Never commit personal handwriting photos**, personal assignments, school-proprietary PDF templates, or commercial fonts (e.g., `simkai.ttf`).
- All tests and examples must use synthetically generated sample glyphs or permissively licensed assets.
- Keep `realink-pdf` MIT-clean: do not link GPL C libraries directly into the Python package.

## Running Quality Checks

```bash
ruff check src tests examples
pytest
```

Please make sure every pull request passes both `ruff` and `pytest` before requesting review.

"""Markdown block parser and LaTeX-friendly math markup normalizer."""

from __future__ import annotations

import re
from dataclasses import dataclass

_LATEX_SYMBOLS = {
    "pm": "±",
    "times": "×",
    "cdot": "·",
    "approx": "≈",
    "leq": "≤",
    "le": "≤",
    "geq": "≥",
    "ge": "≥",
    "rightarrow": "→",
    "to": "→",
    "infty": "∞",
    "sim": "~",
    "alpha": "α",
    "beta": "β",
    "gamma": "γ",
    "lambda": "λ",
    "mu": "μ",
    "sigma": "σ",
    "Delta": "Δ",
    "Phi": "Φ",
    "rho": "ρ",
    "varepsilon": "ε",
    "epsilon": "ε",
    "chi": "χ",
    "pi": "π",
    "theta": "θ",
    "sum": "∑",
    "dots": "…",
    "ldots": "…",
    "left": "",
    "right": "",
    "quad": " ",
    ",": " ",
    ";": " ",
    " ": " ",
}
_LATEX_COMMAND = re.compile(r'\\([A-Za-z]+|[,; ])')


def _extract_group(text: str, pos: int, opening: str = "{", closing: str = "}") -> tuple[str, int] | None:
    if pos >= len(text) or text[pos] != opening:
        return None
    depth = 0
    for i in range(pos, len(text)):
        ch = text[i]
        if ch == opening:
            depth += 1
        elif ch == closing:
            depth -= 1
            if depth == 0:
                return text[pos + 1 : i], i + 1
    return None


def _replace_latex_fracs(text: str) -> str:
    """Convert nested or flat \\frac{num}{den} into native [[num|den]] syntax."""
    out: list[str] = []
    i = 0
    while i < len(text):
        if text.startswith(r"\frac{", i):
            g1 = _extract_group(text, i + 5)
            if g1 is not None:
                num, next_pos = g1
                g2 = _extract_group(text, next_pos)
                if g2 is not None:
                    den, end_pos = g2
                    out.append(f"[[{_replace_latex_fracs(num)}|{_replace_latex_fracs(den)}]]")
                    i = end_pos
                    continue
        if text.startswith(r"\sqrt{", i):
            g = _extract_group(text, i + 5)
            if g is not None:
                inner, end_pos = g
                inner_norm = _replace_latex_fracs(inner)
                if "[[" in inner_norm:
                    out.append(f"√[[[{inner_norm}]]]")
                elif len(inner_norm) == 1:
                    out.append(f"√{inner_norm}")
                else:
                    out.append(f"√({inner_norm})")
                i = end_pos
                continue
        if text.startswith(r"\bar{X}", i):
            out.append("X̄")
            i += 7
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def normalize_math_markup(text: str) -> str:
    """Translate common LaTeX math sugar into native realink inline markup."""
    # Unwrap $...$ and $$...$$ delimiters (non-escaped)
    cleaned = re.sub(r"\$\$(.+?)\$\$", r"\1", text)
    cleaned = re.sub(r"(?<!\\)\$(.+?)(?<!\\)\$", r"\1", cleaned)
    cleaned = cleaned.replace(r"\$", "$")
    cleaned = _LATEX_COMMAND.sub(lambda m: _LATEX_SYMBOLS.get(m[1], m[0]), cleaned)
    cleaned = _replace_latex_fracs(cleaned)
    # Normalize bare ^2 or _i into ^{2} / _{i} inside math runs
    cleaned = re.sub(r"\^([A-Za-z0-9])(?![{])", r"^{\1}", cleaned)
    cleaned = re.sub(r"_([A-Za-z0-9])(?![\w{])", r"_{\1}", cleaned)
    return cleaned


_INLINE_START = re.compile(r"∑_\{|√|\[\[|X̄|[\^_]\{|[\u3400-\u9fff]+")
_LIST_ITEM = re.compile(r"^(?:([-*+])|(\d+[.)]))\s+(.+)$")
_TABLE_DIVIDER = re.compile(r":?-{3,}:?")


def _fraction_parts(text: str) -> tuple[str, str] | None:
    depth = 0
    for i, char in enumerate(text):
        if char in "[{(":
            depth += 1
        elif char in "]})":
            depth -= 1
        elif char == "|" and depth == 0:
            return text[:i], text[i + 1:]
    return None


def iter_inline_runs(text: str):
    """Yield (kind, source, children) while keeping balanced math constructs together."""
    start = 0
    while match := _INLINE_START.search(text, start):
        i, end = match.span()
        head = match.group()
        kind, children = "plain", ()
        if head == "[[":
            group = _extract_group(text, i, "[", "]")
            if group and group[0].startswith("[") and group[0].endswith("]"):
                parts = _fraction_parts(group[0][1:-1])
                if parts and all(parts):
                    kind, end, children = "frac", group[1], parts
        elif head == "√":
            if text.startswith("[[[", end):
                group = _extract_group(text, end, "[", "]")
                if group and group[0].startswith("[[") and group[0].endswith("]]"):
                    kind, end, children = "radical", group[1], (group[0][2:-2],)
            elif end < len(text) and text[end] == "(":
                group = _extract_group(text, end, "(", ")")
                if group:
                    kind, end, children = "radical", group[1], (group[0],)
            elif end < len(text) and text[end].isalnum():
                kind, end, children = "radical", end + 1, (text[end],)
        elif head == "∑_{":
            lower = _extract_group(text, i + 2)
            if lower and text.startswith("^{", lower[1]):
                upper = _extract_group(text, lower[1] + 1)
                if upper:
                    kind, end, children = "summation", upper[1], (lower[0], upper[0])
            if kind == "plain":
                end = i + 1
        elif head in ("^{", "_{"):
            group = _extract_group(text, i + 1)
            if group:
                kind, end, children = ("sup" if head == "^{" else "sub"), group[1], (group[0],)
        elif head == "X̄":
            kind, children = "overbar", ("X",)
        else:
            kind = "han"
        if start < i:
            yield "plain", text[start:i], ()
        yield kind, text[i:end], children
        start = end
    if start < len(text):
        yield "plain", text[start:], ()


def _table_cells(line: str) -> list[str]:
    return [cell.strip().replace(r"\|", "|") for cell in re.split(r"(?<!\\)\|", line[1:-1])]


@dataclass
class DocBlock:
    kind: str  # "title" | "heading" | "paragraph" | "bullet" | "table" | "blank"
    text: str = ""
    rows: list[list[str]] | None = None
    level: int = 1


def parse_markdown_document(source: str) -> list[DocBlock]:
    """Parse lightweight Markdown (+ tables + LaTeX/native math) into ordered DocBlocks."""
    lines = source.replace("\r\n", "\n").split("\n")
    blocks: list[DocBlock] = []
    i = 0
    seen_title = False

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()

        if not stripped:
            if blocks and blocks[-1].kind != "blank":
                blocks.append(DocBlock("blank"))
            i += 1
            continue

        # Headings (# Title, ## Section)
        m_head = re.match(r"^(#{1,3})\s+(.+)$", stripped)
        if m_head:
            level = len(m_head.group(1))
            txt = normalize_math_markup(m_head.group(2).strip())
            if level == 1 and not seen_title:
                blocks.append(DocBlock("title", text=txt, level=1))
                seen_title = True
            else:
                blocks.append(DocBlock("heading", text=txt, level=level))
            i += 1
            continue

        # Markdown table block
        if stripped.startswith("|") and stripped.endswith("|") and i + 1 < len(lines):
            next_s = lines[i + 1].strip()
            if next_s.startswith("|") and next_s.endswith("|") and all(
                _TABLE_DIVIDER.fullmatch(cell) for cell in _table_cells(next_s)
            ):
                table_rows: list[list[str]] = []
                header = [normalize_math_markup(c.strip()) for c in _table_cells(stripped)]
                table_rows.append(header)
                i += 2
                while i < len(lines):
                    row_s = lines[i].strip()
                    if not (row_s.startswith("|") and row_s.endswith("|")):
                        break
                    cells = [normalize_math_markup(c.strip()) for c in _table_cells(row_s)]
                    table_rows.append(cells)
                    i += 1
                blocks.append(DocBlock("table", rows=table_rows))
                continue

        # Bullet list item
        m_bul = _LIST_ITEM.match(stripped)
        if m_bul:
            prefix = m_bul.group(2) or "·"
            blocks.append(DocBlock("bullet", text=prefix + " " + normalize_math_markup(m_bul.group(3))))
            i += 1
            continue

        # Regular paragraph (join consecutive plain lines until blank/heading/table/bullet)
        para_parts = [stripped]
        i += 1
        while i < len(lines):
            nxt = lines[i].strip()
            if not nxt or nxt.startswith("#") or nxt.startswith("|") or _LIST_ITEM.match(nxt):
                break
            para_parts.append(nxt)
            i += 1
        text = normalize_math_markup(" ".join(para_parts))
        blocks.append(DocBlock("paragraph", text=text))

    # Drop trailing blanks
    while blocks and blocks[-1].kind == "blank":
        blocks.pop()
    return blocks

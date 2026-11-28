"""
KIDDO Source Code Auto-Formatter (`kiddo fmt` / `kiddo/devtools/formatter.py`).

Enforces canonical KIDDO style across `.kid` files and directories:
- 4-space indentation (normalizes tabs & uneven indent steps)
- Clean spacing around binary operators (`a + b`, `x = 10`, `2 ^ 3`), commas (`[1, 2, 3]`),
  and Map/header colons (`{"hp": 100}`, `if score >= 10:`)
- Preserves `#` inline/line comments, `###` doc blocks, `"..."` `{expr}` interpolations,
  triple-quoted multi-line strings, and `#!/usr/bin/env kiddo` shebangs
- Verifies AST parse validity before & after formatting so code is never broken.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import NamedTuple

from kiddo.errors import KiddoError
from kiddo.lexer import Lexer
from kiddo.parser import Parser

BINARY_OPS = {
    "//=", "+=", "-=", "*=", "/=", "%=",
    "==", "!=", "<=", ">=", "//",
    "+", "-", "*", "/", "%", "^", "=", "<", ">",
}

UNARY_PREDECESSORS = BINARY_OPS | {
    "(", "[", "{", ",", ":",
    "return", "step", "to", "when", "if", "while",
    "and", "or", "not", "in", "is", "fail", "else", "ask", "show",
}

SPACE_AFTER_KEYWORDS = {
    "if", "else", "choose", "when", "repeat", "times", "to", "step",
    "while", "each", "in", "as", "return", "catch", "fail", "use",
    "from", "define", "blueprint", "and", "or", "not", "is",
}

WORD_RE = re.compile(r"^[a-zA-Z0-9_]+$")

_SCAN_RE = re.compile(
    r'(?P<dstr>"(?:\\.|[^"\\])*")'
    r"|(?P<sstr>'(?:\\.|[^'\\])*')"
    r"|(?P<num>0[xXbBoO][0-9a-fA-F_]+|\d[\d_]*(?:\.[\d_]+)?(?:[eE][+-]?\d+)?)"
    r"|(?P<op>//=|\+=|-=|\*=|/=|%=|==|!=|<=|>=|//|[+\-*/%^=<>])"
    r"|(?P<punct>[()\[\]{},.:])"
    r"|(?P<ident>[a-zA-Z_][a-zA-Z0-9_]*)"
    r"|(?P<ws>\s+)"
    r"|(?P<other>.)"
)


class _LineToken(NamedTuple):
    kind: str   # "str" | "num" | "op" | "punct" | "ident" | "other"
    text: str


def _split_code_and_comment(line: str) -> tuple[str, str]:
    """Split `line` into `(code_part, comment_part)` respecting quoted strings."""
    i = 0
    n = len(line)
    in_quote: str | None = None
    while i < n:
        ch = line[i]
        if in_quote is not None:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_quote = ch
            i += 1
            continue
        if ch == "#":
            return line[:i], line[i:]
        i += 1
    return line, ""


def _tokenize_code_segment(code: str) -> list[_LineToken]:
    out: list[_LineToken] = []
    for m in _SCAN_RE.finditer(code):
        kind = m.lastgroup or "other"
        if kind == "ws":
            continue
        if kind in ("dstr", "sstr"):
            out.append(_LineToken("str", m.group(0)))
        else:
            out.append(_LineToken(kind, m.group(0)))
    return out


def _format_tokens_on_line(tokens: list[_LineToken]) -> str:
    if not tokens:
        return ""

    parts: list[str] = []
    bracket_stack: list[str] = []  # "(" | "[" | "{"

    for i, tok in enumerate(tokens):
        prev = tokens[i - 1] if i > 0 else None
        prev_prev = tokens[i - 2] if i > 1 else None

        # Determine whether a space is needed between `prev` and `tok`
        need_space = False
        if prev is not None:
            pt, pk = prev.text, prev.kind
            ct, ck = tok.text, tok.kind

            # Identify if `prev` was unary `-` or variadic `*`
            prev_was_unary_minus = (
                pt == "-"
                and (prev_prev is None or prev_prev.text in UNARY_PREDECESSORS)
            )
            prev_was_variadic_star = (
                pt == "*"
                and prev_prev is not None
                and prev_prev.text in ("(", ",")
            )

            # Identify if current `tok` is unary `-` or variadic `*`
            cur_is_unary_minus = ct == "-" and pt in UNARY_PREDECESSORS
            cur_is_variadic_star = ct == "*" and pt in ("(", ",")

            if pt in ("(", "[", "{", ".") or ct in (")", "]", "}", ",", "."):
                need_space = False
            elif prev_was_unary_minus or prev_was_variadic_star:
                need_space = False
            elif ct == ":":
                need_space = False
            elif pt == ":":
                # Map key: value (`{"a": 1}`) gets a space after `:`
                need_space = True
            elif pt == ",":
                need_space = True
            elif ct == "(":
                # `if (x):` gets space after keyword; `show(x)` has no space!
                need_space = pk == "ident" and pt in SPACE_AFTER_KEYWORDS
            elif ct == "[":
                # `x[0]` has no space; `x in [1, 2]` or `return [1]` gets space!
                need_space = (pk == "ident" and pt in SPACE_AFTER_KEYWORDS) or pt in BINARY_OPS
            elif cur_is_unary_minus:
                need_space = pt not in ("(", "[", "{")
            elif cur_is_variadic_star:
                need_space = pt == ","
            elif ct in BINARY_OPS or pt in BINARY_OPS:
                need_space = True
            elif (pk in ("ident", "num", "str") or pt in (")", "]", "}")) and (
                ck in ("ident", "num", "str") or ct == "{"
            ):
                need_space = True

        if tok.text in ("(", "[", "{"):
            bracket_stack.append(tok.text)
        elif tok.text in (")", "]", "}") and bracket_stack:
            bracket_stack.pop()

        if need_space:
            parts.append(" ")
        parts.append(tok.text)

    return "".join(parts)


def _format_comment(comment: str, has_code_before: bool) -> str:
    if not comment:
        return ""
    if comment.startswith("#!"):
        return comment.rstrip()
    body = comment[1:].rstrip()
    if body and not body.startswith((" ", "#")):
        body = " " + body
    formatted = "#" + body
    return ("  " + formatted) if has_code_before else formatted


def _count_unquoted_triple_quotes(line: str) -> int:
    return len(re.findall(r'(?<!\\)"""', line))


def _update_bracket_depth(code: str, depth: int) -> int:
    for tok in _tokenize_code_segment(code):
        if tok.text in ("(", "[", "{"):
            depth += 1
        elif tok.text in (")", "]", "}"):
            depth = max(0, depth - 1)
    return depth


def format_kiddo_source(source: str, filename: str = "<format>") -> str:
    """
    Format `source` according to canonical KIDDO style rules.
    Raises `KiddoError` if `source` contains syntax errors.
    """
    if not source.strip():
        return ""

    # Normalize leading tab indentation to 4 spaces before syntax validation so `kiddo fmt` auto-heals tabs!
    tab_healed = re.sub(r"^[\t ]+", lambda m: m.group(0).expandtabs(4), source, flags=re.MULTILINE)

    # 1. Verify input parses cleanly before formatting
    tokens = Lexer(tab_healed, filename).tokenize()
    Parser(tokens, filename).parse_program()

    raw_lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out_lines: list[str] = []

    in_block_comment = False
    in_multiline_str = False
    bracket_depth = 0
    indent_stops: list[int] = [0]
    blank_streak = 0

    for line_idx, raw in enumerate(raw_lines):
        # Preserve `"""..."""` multi-line string interiors verbatim
        if in_multiline_str:
            out_lines.append(raw)
            if _count_unquoted_triple_quotes(raw) % 2 == 1:
                in_multiline_str = False
            continue

        # Handle `### ... ###` block doc comments
        stripped = raw.strip()
        if stripped.startswith("###"):
            expanded = raw.expandtabs(4).rstrip()
            cur_level = len(indent_stops) - 1
            out_lines.append(("    " * cur_level) + stripped if not in_block_comment else expanded)
            triple_hashes = len(re.findall(r"###", stripped))
            if triple_hashes == 1 or (triple_hashes > 1 and stripped == "###"):
                in_block_comment = not in_block_comment
            blank_streak = 0
            continue

        if in_block_comment:
            out_lines.append(raw.rstrip())
            continue

        # Blank line collapsing (max 2 at top level, max 1 inside indented blocks)
        if not stripped:
            blank_streak += 1
            max_blanks = 2 if len(indent_stops) <= 1 else 1
            if out_lines and blank_streak <= max_blanks:
                out_lines.append("")
            continue

        blank_streak = 0

        # Check if this line opens an unclosed `"""` multi-line string
        if _count_unquoted_triple_quotes(raw) % 2 == 1:
            in_multiline_str = True
            out_lines.append(raw.expandtabs(4).rstrip())
            continue

        expanded = raw.expandtabs(4)
        raw_indent = len(expanded) - len(expanded.lstrip(" "))

        prev_bracket_depth = bracket_depth
        code_part, comment_part = _split_code_and_comment(expanded.lstrip(" "))
        line_tokens = _tokenize_code_segment(code_part)

        # Update logical indentation stack when not inside multi-line `(...)` / `[...]` / `{...}`
        if prev_bracket_depth == 0 and code_part.strip():
            if raw_indent > indent_stops[-1]:
                indent_stops.append(raw_indent)
            else:
                while len(indent_stops) > 1 and raw_indent < indent_stops[-1]:
                    indent_stops.pop()
            canonical_indent = "    " * (len(indent_stops) - 1)
        elif prev_bracket_depth == 0:
            # Comment-only line: align to nearest current block level
            level = len(indent_stops) - 1
            while level > 0 and raw_indent < indent_stops[level]:
                level -= 1
            canonical_indent = "    " * level
        else:
            # Inside multi-line `[...]`, `{...}`, or `(...)`: snap to nearest 4-space stop
            snapped = max(len(indent_stops), round(raw_indent / 4))
            canonical_indent = "    " * snapped

        formatted_code = _format_tokens_on_line(line_tokens)
        formatted_comment = _format_comment(comment_part, has_code_before=bool(formatted_code))

        # Preserve line 1 shebang at column 0
        if line_idx == 0 and comment_part.startswith("#!") and not formatted_code:
            out_lines.append(formatted_comment)
        else:
            out_lines.append(f"{canonical_indent}{formatted_code}{formatted_comment}".rstrip())

        bracket_depth = _update_bracket_depth(code_part, prev_bracket_depth)

    while out_lines and out_lines[-1] == "":
        out_lines.pop()

    result = "\n".join(out_lines) + "\n"

    # 2. Safety verification: ensure formatted output still parses without errors!
    try:
        check_toks = Lexer(result, filename).tokenize()
        Parser(check_toks, filename).parse_program()
    except KiddoError:
        return source if source.endswith("\n") else (source + "\n")

    return result


def format_path(target: Path, check_only: bool = False) -> tuple[int, int]:
    """
    Format a `.kid` file or recursively format all `.kid` files in a directory.
    Returns `(changed_count, total_checked)`.
    """
    files: list[Path] = []
    if target.is_file():
        files = [target]
    elif target.is_dir():
        files = sorted(
            p for p in target.rglob("*.kid")
            if not any(part.startswith(".") or part in ("__pycache__", "dist", "build") for part in p.parts)
        )

    changed = 0
    for fpath in files:
        orig = fpath.read_text(encoding="utf-8")
        formatted = format_kiddo_source(orig, filename=str(fpath))
        if formatted != orig.replace("\r\n", "\n"):
            changed += 1
            if not check_only:
                fpath.write_text(formatted, encoding="utf-8")
    return changed, len(files)

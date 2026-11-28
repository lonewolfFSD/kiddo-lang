"""ANSI Terminal Syntax Highlighter for KIDDO `.kid` code, REPL, Error Reports & Debugger."""

from __future__ import annotations

import os
import re
import sys
from typing import Optional

# ANSI 256 / True-compatible 16-color escape sequences
RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"

FG_COMMENT = "\033[90m"       # Muted gray
FG_KEYWORD = "\033[95m"       # Bright magenta
FG_DECL = "\033[94m"          # Bright blue (define / blueprint)
FG_FUNC_NAME = "\033[93m"     # Bright yellow
FG_STRING = "\033[92m"        # Bright green
FG_INTERP = "\033[96m"        # Bright cyan ({...})
FG_NUMBER = "\033[36m"        # Cyan
FG_CONSTANT = "\033[91m"      # Coral / bright red (true, false, nothing, current, me)
FG_BUILTIN = "\033[33m"       # Gold / yellow
FG_TYPE = "\033[96m"          # Bright cyan
FG_ERROR = "\033[91m"         # Bright red
FG_HINT = "\033[96m"          # Bright cyan
FG_GUTTER = "\033[90m"        # Gray gutter
FG_ACTIVE = "\033[92m"        # Green active debugger arrow

_VT_ENABLED = False


def enable_windows_ansi() -> bool:
    """Enable ANSI escape sequence rendering in Windows CMD / PowerShell 5.1 consoles."""
    global _VT_ENABLED
    if _VT_ENABLED:
        return True
    if os.name != "nt":
        _VT_ENABLED = True
        return True
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_ulong()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
            kernel32.SetConsoleMode(handle, mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING)
            _VT_ENABLED = True
            return True
    except Exception:
        pass
    return False


def supports_color(stream: Optional[object] = None) -> bool:
    """Detect whether ANSI color codes should be emitted."""
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        enable_windows_ansi()
        return True
    target = stream if stream is not None else sys.stdout
    isatty = getattr(target, "isatty", None)
    if callable(isatty) and isatty():
        return enable_windows_ansi()
    return False


_KEYWORDS = {
    "if", "else", "choose", "when", "otherwise", "repeat", "times", "to", "step",
    "while", "forever", "each", "in", "as", "stop", "skip", "return", "try",
    "catch", "always", "fail", "use", "from", "and", "or", "not", "is",
}
_DECL_WORDS = {"define", "blueprint"}
_CONST_WORDS = {"true", "false", "nothing", "current", "me"}
_TYPE_WORDS = {"Number", "Text", "Boolean", "List", "Map", "Nothing", "Function"}
_BUILTIN_WORDS = {
    "show", "ask", "ask_text", "debug", "pause", "breakpoint", "last_error",
    "assert_true", "number", "text", "bool", "list", "type_of", "format_num",
    "copy_of", "length", "push", "pop", "insert", "remove_at", "find_index",
    "contains", "count_of", "unique", "flat", "zip", "keys", "values", "entries",
    "get", "has_key", "remove_key", "merge", "sort", "reverse", "map", "filter",
    "reduce", "any_true", "all_true", "range_list", "min", "max", "sum",
    "average", "median", "abs", "round", "random", "pick", "upper", "lower",
    "title_case", "trim", "split", "lines", "chars", "join", "replace",
    "starts_with", "ends_with", "find", "pad_left", "pad_right", "json_parse", "json_text",
}

_TOKEN_REGEX = re.compile(
    r'(?P<comment>#.*$)'
    r'|(?P<dstr>"(?:\\.|[^"\\])*")'
    r"|(?P<sstr>'(?:\\.|[^'\\])*')"
    r'|(?P<hex>\b0[xX][0-9a-fA-F_]+\b)'
    r'|(?P<bin>\b0[bB][01_]+\b)'
    r'|(?P<oct>\b0[oO][0-7_]+\b)'
    r'|(?P<num>\b\d[\d_]*(?:\.[\d_]+)?(?:[eE][+-]?\d+)?\b)'
    r'|(?P<ident>\b[a-zA-Z_][a-zA-Z0-9_]*\b)'
)

_INTERP_PART_RE = re.compile(r'(?<!\\)\{[^{}]*\}')


def _highlight_dstr(raw: str) -> str:
    """Highlight double-quoted string while coloring `{...}` interpolations in cyan."""
    out: list[str] = []
    last = 0
    for m in _INTERP_PART_RE.finditer(raw):
        if m.start() > last:
            out.append(f"{FG_STRING}{raw[last:m.start()]}{RESET}")
        out.append(f"{FG_INTERP}{BOLD}{m.group(0)}{RESET}")
        last = m.end()
    if last < len(raw):
        out.append(f"{FG_STRING}{raw[last:]}{RESET}")
    return "".join(out)


def highlight_line(line: str, color: bool = True) -> str:
    """Syntax-highlight a single line of KIDDO source code."""
    if not color or not line:
        return line

    out: list[str] = []
    last_end = 0
    prev_word = ""

    for m in _TOKEN_REGEX.finditer(line):
        if m.start() > last_end:
            out.append(line[last_end : m.start()])

        tok = m.group(0)
        kind = m.lastgroup

        if kind == "comment":
            out.append(f"{FG_COMMENT}{tok}{RESET}")
        elif kind == "dstr":
            out.append(_highlight_dstr(tok))
        elif kind == "sstr":
            out.append(f"{FG_STRING}{tok}{RESET}")
        elif kind in ("hex", "bin", "oct", "num"):
            out.append(f"{FG_NUMBER}{tok}{RESET}")
        elif kind == "ident":
            if prev_word in ("define", "blueprint"):
                out.append(f"{FG_FUNC_NAME}{BOLD}{tok}{RESET}")
            elif tok in _DECL_WORDS:
                out.append(f"{FG_DECL}{BOLD}{tok}{RESET}")
            elif tok in _KEYWORDS:
                out.append(f"{FG_KEYWORD}{BOLD}{tok}{RESET}")
            elif tok in _CONST_WORDS:
                out.append(f"{FG_CONSTANT}{tok}{RESET}")
            elif tok in _TYPE_WORDS:
                out.append(f"{FG_TYPE}{tok}{RESET}")
            elif tok in _BUILTIN_WORDS:
                out.append(f"{FG_BUILTIN}{tok}{RESET}")
            else:
                out.append(tok)
            prev_word = tok
        else:
            out.append(tok)

        if kind != "ident":
            prev_word = ""
        last_end = m.end()

    if last_end < len(line):
        out.append(line[last_end:])
    return "".join(out)


def highlight_kiddo(
    source: str,
    color: bool = True,
    line_numbers: bool = False,
    start_line: int = 1,
    active_line: Optional[int] = None,
    breakpoints: Optional[set[int]] = None,
) -> str:
    """Highlight multi-line KIDDO source with optional gutter, active arrow, and breakpoints."""
    raw_lines = source.splitlines()
    if not color and not line_numbers and active_line is None and not breakpoints:
        return source

    bps = breakpoints or set()
    rendered: list[str] = []
    in_block_comment = False

    for offset, raw in enumerate(raw_lines):
        ln = start_line + offset
        stripped = raw.strip()

        if "###" in stripped:
            # Handle ### block comment delimiters cleanly
            colored = f"{FG_COMMENT}{raw}{RESET}" if color else raw
            if raw.count("###") % 2 == 1:
                in_block_comment = not in_block_comment
        elif in_block_comment:
            colored = f"{FG_COMMENT}{raw}{RESET}" if color else raw
        else:
            colored = highlight_line(raw, color=color)

        if line_numbers or active_line is not None or bps:
            bp_mark = "●" if ln in bps else " "
            arrow = "-->" if ln == active_line else "   "
            if color:
                bp_col = f"{FG_ERROR}{bp_mark}{RESET}" if ln in bps else " "
                arr_col = f"{FG_ACTIVE}{BOLD}{arrow}{RESET}" if ln == active_line else "   "
                gutter = f"{bp_col}{arr_col} {FG_GUTTER}{ln:>4} |{RESET} "
            else:
                gutter = f"{bp_mark}{arrow} {ln:>4} | "
            rendered.append(f"{gutter}{colored}")
        else:
            rendered.append(colored)

    return "\n".join(rendered)

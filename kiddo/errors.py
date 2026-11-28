"""Friendly error diagnostics, multi-line context locations, carets, and stack traces."""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import Iterable, Optional

from kiddo.tokens import SourceSpan

BEGINNER_ALIAS_HINTS: dict[str, str] = {
    "print": "In KIDDO, use show(...) instead of print(...).",
    "console": "In KIDDO, use show(...) to display output.",
    "input": "In KIDDO, use ask(\"...\") instead of input(...).",
    "def": "In KIDDO, functions start with 'define', e.g., define greet(name):",
    "func": "In KIDDO, functions start with 'define', e.g., define greet(name):",
    "function": "In KIDDO, functions start with 'define', e.g., define greet(name):",
    "elif": "In KIDDO, write 'else if' instead of 'elif'.",
    "None": "In KIDDO, empty/null is written 'nothing' (lowercase).",
    "null": "In KIDDO, empty/null is written 'nothing'.",
    "nil": "In KIDDO, empty/null is written 'nothing'.",
    "True": "In KIDDO, booleans are lowercase: 'true' and 'false'.",
    "False": "In KIDDO, booleans are lowercase: 'true' and 'false'.",
    "break": "In KIDDO, use 'stop' to exit a loop instead of 'break'.",
    "continue": "In KIDDO, use 'skip' to jump to the next loop step instead of 'continue'.",
    "class": "In KIDDO, classes are declared with 'blueprint', e.g., blueprint Player:",
    "self": "In KIDDO, methods automatically provide 'me' instead of 'self'.",
    "this": "In KIDDO, methods automatically provide 'me' instead of 'this'.",
    "import": "In KIDDO, modules are loaded with 'use', e.g., use math",
    "len": "In KIDDO, use length(x) instead of len(x).",
    "str": "In KIDDO, use text(x) to convert values to Text.",
    "int": "In KIDDO, use number(x) (and ask() converts numbers automatically!).",
    "float": "In KIDDO, use number(x) to convert values to a Number.",
}


@dataclass
class StackFrame:
    function_name: str
    span: SourceSpan


class KiddoError(Exception):
    """Base class for all KIDDO syntax and runtime errors."""

    kind: str = "KIDDO Error"

    def __init__(
        self,
        message: str,
        span: Optional[SourceSpan] = None,
        hint: Optional[str] = None,
        stack: Optional[list[StackFrame]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.span = span
        self.hint = hint
        self.stack: list[StackFrame] = list(stack) if stack else []

    def format_report(
        self,
        sources: dict[str, str] | Optional[str] = None,
        color: bool = False,
        context_lines: int = 1,
    ) -> str:
        """Render a diagnostic with clickable `file:line:col`, surrounding context, caret, and hints."""
        from kiddo.devtools.highlighter import (
            BOLD,
            FG_ERROR,
            FG_GUTTER,
            FG_HINT,
            RESET,
            highlight_line,
        )

        lines: list[str] = []
        if color:
            lines.append(f"{FG_ERROR}{BOLD}[{self.kind}]{RESET} {BOLD}{self.message}{RESET}")
        else:
            lines.append(f"[{self.kind}] {self.message}")

        if self.span is not None:
            loc_str = f"{self.span.filename}:{self.span.line}:{self.span.col}"
            lines.append(f"  {FG_GUTTER}-->{RESET} {loc_str}" if color else f"  --> {loc_str}")

            src_text = _lookup_source(sources, self.span.filename)
            if src_text is not None:
                src_lines = src_text.splitlines()
                if 1 <= self.span.line <= len(src_lines):
                    start_ln = max(1, self.span.line - context_lines)
                    end_ln = min(len(src_lines), self.span.line + context_lines)
                    lines.append(f"     {FG_GUTTER}|{RESET}" if color else "     |")

                    for ln in range(start_ln, end_ln + 1):
                        raw_code = src_lines[ln - 1]
                        rendered_code = highlight_line(raw_code, color=color)
                        marker = ">" if ln == self.span.line else " "
                        if color:
                            m_col = f"{FG_ERROR}{BOLD}{marker}{RESET}" if marker == ">" else " "
                            lines.append(f"{m_col}{FG_GUTTER}{ln:>3} |{RESET} {rendered_code}")
                        else:
                            lines.append(f"{ln:>4} | {rendered_code}")

                        if ln == self.span.line:
                            caret_pad = " " * max(0, self.span.col - 1)
                            span_len = max(1, self.span.length)
                            if raw_code:
                                max_avail = max(1, len(raw_code) - self.span.col + 1)
                                span_len = max(1, min(span_len, max_avail))
                            carets = "^" * span_len
                            if color:
                                lines.append(f"     {FG_GUTTER}|{RESET} {caret_pad}{FG_ERROR}{BOLD}{carets}{RESET}")
                            else:
                                lines.append(f"     | {caret_pad}{carets}")

        if self.stack:
            lines.append("  Call Stack (most recent call first):")
            for frame in reversed(self.stack):
                f_loc = f"{frame.span.filename}:{frame.span.line}:{frame.span.col}"
                lines.append(f"    at {frame.function_name} ({f_loc})")

        if self.hint:
            if color:
                lines.append(f"  {FG_HINT}{BOLD}Hint:{RESET} {self.hint}")
            else:
                lines.append(f"  Hint: {self.hint}")

        return "\n".join(lines)


class KiddoSyntaxError(KiddoError):
    kind = "Syntax Error"


class KiddoIndentationError(KiddoSyntaxError):
    kind = "Indentation Error"


class KiddoRuntimeError(KiddoError):
    kind = "Runtime Error"


class KiddoNameError(KiddoRuntimeError):
    kind = "Name Error"


class KiddoTypeError(KiddoRuntimeError):
    kind = "Type Error"


class KiddoMathError(KiddoRuntimeError):
    kind = "Math Error"


class KiddoIndexError(KiddoRuntimeError):
    kind = "Index Error"


class KiddoArgumentError(KiddoRuntimeError):
    kind = "Argument Error"


def suggest_identifier(unknown: str, candidates: Iterable[str]) -> Optional[str]:
    if unknown in BEGINNER_ALIAS_HINTS:
        return BEGINNER_ALIAS_HINTS[unknown]
    matches = difflib.get_close_matches(unknown, list(set(candidates)), n=1, cutoff=0.65)
    if matches:
        return f"Did you mean '{matches[0]}'?"
    return None


def _lookup_source(sources: dict[str, str] | Optional[str], filename: str) -> Optional[str]:
    if sources is None:
        return None
    if isinstance(sources, str):
        return sources
    return sources.get(filename)

"""Indentation-aware Lexer (Tokenizer) for KIDDO v1.0."""

from __future__ import annotations

from kiddo.errors import KiddoIndentationError, KiddoSyntaxError
from kiddo.tokens import KEYWORDS, SourceSpan, Token, TokenType

TWO_CHAR_OPS: dict[str, TokenType] = {
    "+=": TokenType.PLUS_EQ,
    "-=": TokenType.MINUS_EQ,
    "*=": TokenType.STAR_EQ,
    "/=": TokenType.SLASH_EQ,
    "%=": TokenType.PERCENT_EQ,
    "//": TokenType.DSLASH,
    "==": TokenType.EQ,
    "!=": TokenType.NEQ,
    "<=": TokenType.LTE,
    ">=": TokenType.GTE,
}

SINGLE_CHAR_OPS: dict[str, TokenType] = {
    "+": TokenType.PLUS,
    "-": TokenType.MINUS,
    "*": TokenType.STAR,
    "/": TokenType.SLASH,
    "%": TokenType.PERCENT,
    "^": TokenType.CARET,
    "=": TokenType.ASSIGN,
    "<": TokenType.LT,
    ">": TokenType.GT,
    "(": TokenType.LPAREN,
    ")": TokenType.RPAREN,
    "[": TokenType.LBRACKET,
    "]": TokenType.RBRACKET,
    "{": TokenType.LBRACE,
    "}": TokenType.RBRACE,
    ":": TokenType.COLON,
    ",": TokenType.COMMA,
    ".": TokenType.DOT,
}

ESCAPE_MAP: dict[str, str] = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "\\": "\\",
    '"': '"',
    "'": "'",
}


class Lexer:
    """Converts `.kid` source text into a stream of Tokens with INDENT/DEDENT."""

    def __init__(self, source: str, filename: str = "<stdin>") -> None:
        # Normalize Windows and classic Mac newlines to '\n'
        self.source = source.replace("\r\n", "\n").replace("\r", "\n")
        self.filename = filename
        self.pos = 0
        self.line = 1
        self.col = 1
        self.length = len(self.source)
        self.tokens: list[Token] = []
        self.indent_stack: list[int] = [0]
        self.bracket_depth: int = 0
        self.at_line_start: bool = True

    def _span(self, line: int, col: int, length: int = 1) -> SourceSpan:
        return SourceSpan(self.filename, line, col, max(1, length))

    def _peek(self, offset: int = 0) -> str:
        idx = self.pos + offset
        if idx >= self.length:
            return ""
        return self.source[idx]

    def _advance(self, count: int = 1) -> str:
        out = self.source[self.pos : self.pos + count]
        for ch in out:
            if ch == "\n":
                self.line += 1
                self.col = 1
            else:
                self.col += 1
        self.pos += count
        return out

    def tokenize(self) -> list[Token]:
        while self.pos < self.length:
            if self.at_line_start and self.bracket_depth == 0:
                self._handle_line_indentation()
                if self.pos >= self.length:
                    break
                if self.at_line_start:
                    # Blank or comment-only line was consumed
                    continue

            ch = self._peek()

            # Inline whitespace
            if ch in (" ", "\t"):
                self._advance()
                continue

            # Newline
            if ch == "\n":
                line, col = self.line, self.col
                self._advance()
                if self.bracket_depth == 0:
                    if self.tokens and self.tokens[-1].type not in (
                        TokenType.NEWLINE,
                        TokenType.INDENT,
                        TokenType.DEDENT,
                    ):
                        self.tokens.append(Token(TokenType.NEWLINE, None, line, col, 1))
                    self.at_line_start = True
                continue

            # Multi-line comment ### ... ###
            if self.source.startswith("###", self.pos):
                self._skip_multiline_comment()
                continue

            # Single-line comment # ...
            if ch == "#":
                while self.pos < self.length and self._peek() != "\n":
                    self._advance()
                continue

            # Numbers
            if ch.isdigit():
                self.tokens.append(self._read_number())
                continue

            # Strings (single, double, triple-single, triple-double)
            if ch in ('"', "'"):
                self.tokens.append(self._read_string())
                continue

            # Identifiers & Keywords
            if ch.isalpha() or ch == "_":
                self.tokens.append(self._read_identifier())
                continue

            # Three-char operator //=
            if self.source.startswith("//=", self.pos):
                line, col = self.line, self.col
                self._advance(3)
                self.tokens.append(Token(TokenType.DSLASH_EQ, "//=", line, col, 3))
                continue

            # Two-char operators
            two = self.source[self.pos : self.pos + 2]
            if two in TWO_CHAR_OPS:
                line, col = self.line, self.col
                self._advance(2)
                self.tokens.append(Token(TWO_CHAR_OPS[two], two, line, col, 2))
                continue

            # Single-char operators & punctuation
            if ch in SINGLE_CHAR_OPS:
                line, col = self.line, self.col
                tok_type = SINGLE_CHAR_OPS[ch]
                self._advance(1)
                if tok_type in (TokenType.LPAREN, TokenType.LBRACKET, TokenType.LBRACE):
                    self.bracket_depth += 1
                elif tok_type in (TokenType.RPAREN, TokenType.RBRACKET, TokenType.RBRACE):
                    if self.bracket_depth == 0:
                        raise KiddoSyntaxError(
                            f"Unmatched closing '{ch}'.",
                            self._span(line, col, 1),
                            hint=f"Remove this extra '{ch}' or add its matching opening bracket earlier.",
                        )
                    self.bracket_depth -= 1
                self.tokens.append(Token(tok_type, ch, line, col, 1))
                continue

            raise KiddoSyntaxError(
                f"Unexpected character '{ch}'.",
                self._span(self.line, self.col, 1),
                hint="Check for stray symbols or unsupported punctuation.",
            )

        if self.bracket_depth > 0:
            raise KiddoSyntaxError(
                "Unclosed bracket, parenthesis, or brace before end of file.",
                self._span(self.line, self.col, 1),
                hint="Make sure every '(', '[', and '{' has a matching ')', ']', or '}'.",
            )

        # Ensure trailing NEWLINE before closing DEDENTs
        if self.tokens and self.tokens[-1].type not in (
            TokenType.NEWLINE,
            TokenType.INDENT,
            TokenType.DEDENT,
        ):
            self.tokens.append(Token(TokenType.NEWLINE, None, self.line, self.col, 1))

        while len(self.indent_stack) > 1:
            self.indent_stack.pop()
            self.tokens.append(Token(TokenType.DEDENT, None, self.line, self.col, 1))

        self.tokens.append(Token(TokenType.EOF, None, self.line, self.col, 1))
        return self.tokens

    def _handle_line_indentation(self) -> None:
        spaces = 0
        line_start = self.line
        while self.pos < self.length:
            ch = self._peek()
            if ch == " ":
                spaces += 1
                self._advance()
            elif ch == "\t":
                raise KiddoIndentationError(
                    "Tabs are not allowed in indentation; use 4 spaces per block.",
                    self._span(self.line, self.col, 1),
                    hint="Configure your editor to insert 4 spaces instead of Tab.",
                )
            else:
                break

        # Empty line or EOF
        if self.pos >= self.length:
            self.at_line_start = False
            return
        if self._peek() == "\n":
            self._advance()
            return

        # Single-line comment on an otherwise empty line
        if self._peek() == "#" and not self.source.startswith("###", self.pos):
            while self.pos < self.length and self._peek() != "\n":
                self._advance()
            if self._peek() == "\n":
                self._advance()
            return

        # Multi-line comment starting at line start
        if self.source.startswith("###", self.pos):
            self._skip_multiline_comment()
            # Check if remainder of line after closing ### is purely whitespace/comment
            saved_pos, saved_line, saved_col = self.pos, self.line, self.col
            while self.pos < self.length and self._peek() in (" ", "\t"):
                self._advance()
            if self.pos >= self.length:
                self.at_line_start = False
                return
            if self._peek() == "\n":
                self._advance()
                return
            if self._peek() == "#" and not self.source.startswith("###", self.pos):
                while self.pos < self.length and self._peek() != "\n":
                    self._advance()
                if self._peek() == "\n":
                    self._advance()
                return
            # Real tokens follow on the same line after ###
            self.pos, self.line, self.col = saved_pos, saved_line, saved_col

        current_indent = self.indent_stack[-1]
        if spaces > current_indent:
            self.indent_stack.append(spaces)
            self.tokens.append(Token(TokenType.INDENT, None, line_start, 1, spaces))
        elif spaces < current_indent:
            while len(self.indent_stack) > 1 and self.indent_stack[-1] > spaces:
                self.indent_stack.pop()
                self.tokens.append(Token(TokenType.DEDENT, None, line_start, max(1, spaces), 1))
            if self.indent_stack[-1] != spaces:
                raise KiddoIndentationError(
                    f"Inconsistent indentation ({spaces} spaces does not match any outer block level).",
                    self._span(line_start, 1, max(1, spaces)),
                    hint="Align this line with an outer block (4 spaces per indentation level).",
                )

        self.at_line_start = False

    def _skip_multiline_comment(self) -> None:
        start_line, start_col = self.line, self.col
        self._advance(3)  # Opening ###
        while self.pos < self.length:
            if self.source.startswith("###", self.pos):
                self._advance(3)
                return
            self._advance()
        raise KiddoSyntaxError(
            "Unterminated multi-line comment '###'.",
            self._span(start_line, start_col, 3),
            hint="Add closing '###' to finish this multi-line comment.",
        )

    def _read_number(self) -> Token:
        start_line, start_col = self.line, self.col
        start_pos = self.pos

        # Hexadecimal (0x...), Binary (0b...), Octal (0o...)
        if self._peek() == "0" and self._peek(1) in ("x", "X", "b", "B", "o", "O"):
            prefix = self._peek(1).lower()
            base = {"x": 16, "b": 2, "o": 8}[prefix]
            valid_chars = {
                "x": "0123456789abcdefABCDEF_",
                "b": "01_",
                "o": "01234567_",
            }[prefix]
            self._advance(2)
            digits_start = self.pos
            while self.pos < self.length and self._peek() in valid_chars:
                self._advance()
            raw = self.source[start_pos : self.pos]
            digits = self.source[digits_start : self.pos].replace("_", "")
            if not digits:
                raise KiddoSyntaxError(
                    f"Incomplete base-{base} number literal '{raw}'.",
                    self._span(start_line, start_col, len(raw)),
                )
            return Token(TokenType.NUMBER, int(digits, base), start_line, start_col, len(raw))

        is_float = False
        while self.pos < self.length and (self._peek().isdigit() or self._peek() == "_"):
            self._advance()

        if self._peek() == "." and self._peek(1).isdigit():
            is_float = True
            self._advance()  # '.'
            while self.pos < self.length and (self._peek().isdigit() or self._peek() == "_"):
                self._advance()

        # Scientific notation: e.g., 1.5e6, 2e-3
        if self._peek() in ("e", "E"):
            nxt1 = self._peek(1)
            nxt2 = self._peek(2)
            if nxt1.isdigit() or (nxt1 in ("+", "-") and nxt2.isdigit()):
                is_float = True
                self._advance()  # 'e' / 'E'
                if self._peek() in ("+", "-"):
                    self._advance()
                while self.pos < self.length and (self._peek().isdigit() or self._peek() == "_"):
                    self._advance()

        raw = self.source[start_pos : self.pos]
        cleaned = raw.replace("_", "")
        value: int | float = float(cleaned) if is_float else int(cleaned)
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return Token(TokenType.NUMBER, value, start_line, start_col, len(raw))

    def _read_identifier(self) -> Token:
        start_line, start_col = self.line, self.col
        start_pos = self.pos
        while self.pos < self.length and (self._peek().isalnum() or self._peek() == "_"):
            self._advance()
        ident = self.source[start_pos : self.pos]
        tok_type = KEYWORDS.get(ident, TokenType.IDENT)
        val = ident if tok_type == TokenType.IDENT else ident
        return Token(tok_type, val, start_line, start_col, len(ident))

    def _read_string(self) -> Token:
        start_line, start_col = self.line, self.col
        quote = self._peek()
        triple = self.source.startswith(quote * 3, self.pos)
        delim = quote * 3 if triple else quote
        allow_interp = quote == '"'

        self._advance(len(delim))
        buf: list[str] = []
        parts: list[tuple[bool, str, int, int]] = []
        seg_line, seg_col = self.line, self.col

        while self.pos < self.length:
            if self.source.startswith(delim, self.pos):
                raw_len = (self.pos + len(delim)) - (self.pos - len(buf))
                self._advance(len(delim))
                if not any(is_expr for is_expr, _, _, _ in parts):
                    full_text = "".join(t for _, t, _, _ in parts) + "".join(buf)
                    return Token(TokenType.STRING, full_text, start_line, start_col, max(2, raw_len))
                if buf:
                    parts.append((False, "".join(buf), seg_line, seg_col))
                return Token(TokenType.FSTRING, parts, start_line, start_col, max(2, raw_len))

            ch = self._peek()
            if ch == "\n" and not triple:
                raise KiddoSyntaxError(
                    "Unterminated string literal before end of line.",
                    self._span(start_line, start_col, 1),
                    hint=f"Close the string with {delim} or use triple quotes \"\"\"...\"\"\" for multi-line text.",
                )

            if ch == "\\":
                esc_line, esc_col = self.line, self.col
                self._advance()  # '\'
                if self.pos >= self.length:
                    break
                nxt = self._advance()
                if nxt in ESCAPE_MAP:
                    buf.append(ESCAPE_MAP[nxt])
                elif nxt in ("{", "}"):
                    buf.append(nxt)
                else:
                    raise KiddoSyntaxError(
                        f"Unknown escape sequence '\\{nxt}'.",
                        self._span(esc_line, esc_col, 2),
                        hint="Supported escapes: \\n, \\t, \\\\, \\\", \\', \\{, \\}.",
                    )
                continue

            if allow_interp and ch == "{":
                brace_line, brace_col = self.line, self.col
                if buf:
                    parts.append((False, "".join(buf), seg_line, seg_col))
                    buf = []
                self._advance()  # '{'
                expr_line, expr_col = self.line, self.col
                expr_text = self._scan_interpolation_expr(brace_line, brace_col)
                if not expr_text.strip():
                    raise KiddoSyntaxError(
                        "Empty '{}' inside interpolated Text.",
                        self._span(brace_line, brace_col, 2),
                        hint="Place a variable or expression inside '{...}', or escape as '\\{' for a literal brace.",
                    )
                parts.append((True, expr_text, expr_line, expr_col))
                seg_line, seg_col = self.line, self.col
                continue

            buf.append(self._advance())

        raise KiddoSyntaxError(
            f"Unterminated string literal (missing closing {delim}).",
            self._span(start_line, start_col, len(delim)),
            hint=f"Add closing {delim} to finish the Text value.",
        )

    def _scan_interpolation_expr(self, open_line: int, open_col: int) -> str:
        """Read characters inside `{...}` up to matching `}`, respecting nested braces & strings."""
        depth = 1
        chars: list[str] = []
        while self.pos < self.length:
            ch = self._peek()
            if ch in ('"', "'"):
                q = self._advance()
                chars.append(q)
                while self.pos < self.length:
                    c2 = self._advance()
                    chars.append(c2)
                    if c2 == "\\" and self.pos < self.length:
                        chars.append(self._advance())
                    elif c2 == q:
                        break
                continue
            if ch == "{":
                depth += 1
                chars.append(self._advance())
                continue
            if ch == "}":
                depth -= 1
                self._advance()
                if depth == 0:
                    return "".join(chars)
                chars.append("}")
                continue
            chars.append(self._advance())

        raise KiddoSyntaxError(
            "Unclosed '{' inside interpolated string.",
            self._span(open_line, open_col, 1),
            hint="Add '}' after the expression inside your string, or use '\\{' for a literal brace.",
        )

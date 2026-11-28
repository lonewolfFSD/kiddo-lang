"""Token definitions and reserved keywords for the KIDDO lexer."""

from dataclasses import dataclass
from enum import Enum, auto
from typing import Any


class TokenType(Enum):
    # Literals & Identifiers
    NUMBER = auto()
    STRING = auto()
    FSTRING = auto()      # Interpolated string containing [(is_expr, text, line, col), ...]
    IDENT = auto()

    # Keywords — Values & References
    TRUE = auto()
    FALSE = auto()
    NOTHING = auto()
    ME = auto()
    CURRENT = auto()

    # Keywords — Logic & Type/Membership
    AND = auto()
    OR = auto()
    NOT = auto()
    IN = auto()
    IS = auto()

    # Keywords — Branching
    IF = auto()
    ELSE = auto()
    CHOOSE = auto()
    WHEN = auto()
    OTHERWISE = auto()

    # Keywords — Loops
    REPEAT = auto()
    TIMES = auto()
    TO = auto()
    STEP = auto()
    WHILE = auto()
    FOREVER = auto()
    EACH = auto()
    AS = auto()
    STOP = auto()
    SKIP = auto()

    # Keywords — Functions & OOP
    DEFINE = auto()
    RETURN = auto()
    BLUEPRINT = auto()
    FROM = auto()

    # Keywords — Errors & Modules
    TRY = auto()
    CATCH = auto()
    ALWAYS = auto()
    FAIL = auto()
    USE = auto()

    # Arithmetic Operators
    PLUS = auto()         # +
    MINUS = auto()        # -
    STAR = auto()         # *
    SLASH = auto()        # /
    DSLASH = auto()       # //
    PERCENT = auto()      # %
    CARET = auto()        # ^

    # Assignment Operators
    ASSIGN = auto()       # =
    PLUS_EQ = auto()      # +=
    MINUS_EQ = auto()     # -=
    STAR_EQ = auto()      # *=
    SLASH_EQ = auto()     # /=
    DSLASH_EQ = auto()    # //=
    PERCENT_EQ = auto()   # %=

    # Comparison Operators
    EQ = auto()           # ==
    NEQ = auto()          # !=
    LT = auto()           # <
    LTE = auto()          # <=
    GT = auto()           # >
    GTE = auto()          # >=

    # Delimiters & Punctuation
    LPAREN = auto()       # (
    RPAREN = auto()       # )
    LBRACKET = auto()     # [
    RBRACKET = auto()     # ]
    LBRACE = auto()       # {
    RBRACE = auto()       # }
    COLON = auto()        # :
    COMMA = auto()        # ,
    DOT = auto()          # .

    # Structure
    NEWLINE = auto()
    INDENT = auto()
    DEDENT = auto()
    EOF = auto()


KEYWORDS: dict[str, TokenType] = {
    "true": TokenType.TRUE,
    "false": TokenType.FALSE,
    "nothing": TokenType.NOTHING,
    "me": TokenType.ME,
    "current": TokenType.CURRENT,
    "and": TokenType.AND,
    "or": TokenType.OR,
    "not": TokenType.NOT,
    "in": TokenType.IN,
    "is": TokenType.IS,
    "if": TokenType.IF,
    "else": TokenType.ELSE,
    "choose": TokenType.CHOOSE,
    "when": TokenType.WHEN,
    "otherwise": TokenType.OTHERWISE,
    "repeat": TokenType.REPEAT,
    "times": TokenType.TIMES,
    "to": TokenType.TO,
    "step": TokenType.STEP,
    "while": TokenType.WHILE,
    "forever": TokenType.FOREVER,
    "each": TokenType.EACH,
    "as": TokenType.AS,
    "stop": TokenType.STOP,
    "skip": TokenType.SKIP,
    "define": TokenType.DEFINE,
    "return": TokenType.RETURN,
    "blueprint": TokenType.BLUEPRINT,
    "from": TokenType.FROM,
    "try": TokenType.TRY,
    "catch": TokenType.CATCH,
    "always": TokenType.ALWAYS,
    "fail": TokenType.FAIL,
    "use": TokenType.USE,
}

ASSIGNMENT_TOKENS = {
    TokenType.ASSIGN,
    TokenType.PLUS_EQ,
    TokenType.MINUS_EQ,
    TokenType.STAR_EQ,
    TokenType.SLASH_EQ,
    TokenType.DSLASH_EQ,
    TokenType.PERCENT_EQ,
}


@dataclass(frozen=True)
class SourceSpan:
    filename: str
    line: int
    col: int
    length: int = 1


@dataclass(frozen=True)
class Token:
    type: TokenType
    value: Any
    line: int
    col: int
    length: int = 1

    def span(self, filename: str) -> SourceSpan:
        return SourceSpan(filename=filename, line=self.line, col=self.col, length=max(1, self.length))

    def __repr__(self) -> str:
        if self.value is not None and self.type not in (TokenType.NEWLINE, TokenType.INDENT, TokenType.DEDENT, TokenType.EOF):
            return f"Token({self.type.name}, {self.value!r}, {self.line}:{self.col})"
        return f"Token({self.type.name}, {self.line}:{self.col})"

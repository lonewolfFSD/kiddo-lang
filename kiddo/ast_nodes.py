"""Abstract Syntax Tree (AST) node definitions for KIDDO v1.0."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from kiddo.tokens import SourceSpan


@dataclass
class ASTNode:
    span: SourceSpan


# ============================================================================
# Expressions
# ============================================================================

@dataclass
class Expr(ASTNode):
    pass


@dataclass
class Literal(Expr):
    value: Any  # int | float | str | bool | None


@dataclass
class InterpolatedString(Expr):
    parts: list[Expr]  # Sequence of Literal(str) and arbitrary Expr nodes


@dataclass
class Identifier(Expr):
    name: str


@dataclass
class CurrentExpr(Expr):
    pass


@dataclass
class MeExpr(Expr):
    pass


@dataclass
class ListLiteral(Expr):
    elements: list[Expr]


@dataclass
class MapLiteral(Expr):
    entries: list[tuple[Expr, Expr]]


@dataclass
class UnaryOp(Expr):
    op: str     # "-" | "not"
    operand: Expr


@dataclass
class BinaryOp(Expr):
    left: Expr
    op: str     # "+", "-", "*", "/", "//", "%", "^", "==", "!=", "<", "<=", ">", ">=", "and", "or", "in", "not in", "is", "is not"
    right: Expr


@dataclass
class InlineIf(Expr):
    true_expr: Expr
    condition: Expr
    false_expr: Expr


@dataclass
class CallArg:
    name: Optional[str]
    value: Expr
    span: SourceSpan


@dataclass
class CallExpr(Expr):
    callee: Expr
    args: list[CallArg]


@dataclass
class IndexExpr(Expr):
    target: Expr
    index: Expr


@dataclass
class SliceExpr(Expr):
    target: Expr
    start: Expr
    end: Expr


@dataclass
class MemberExpr(Expr):
    target: Expr
    member: str


@dataclass
class Param:
    name: str
    default: Optional[Expr]
    span: SourceSpan
    variadic: bool = False


@dataclass
class LambdaExpr(Expr):
    params: list[Param]
    body: Expr


# ============================================================================
# Statements
# ============================================================================

@dataclass
class Stmt(ASTNode):
    pass


@dataclass
class Program(ASTNode):
    statements: list[Stmt] = field(default_factory=list)


@dataclass
class ExprStmt(Stmt):
    expr: Expr


@dataclass
class AssignStmt(Stmt):
    targets: list[Expr]   # Identifier | IndexExpr | MemberExpr (len > 1 only with "=")
    op: str               # "=", "+=", "-=", "*=", "/=", "//=", "%="
    value: Expr


@dataclass
class IfBranch:
    condition: Expr
    body: list[Stmt]
    span: SourceSpan


@dataclass
class IfStmt(Stmt):
    branches: list[IfBranch]
    else_body: Optional[list[Stmt]]


@dataclass
class WhenBranch:
    values: list[Expr]
    body: list[Stmt]
    span: SourceSpan


@dataclass
class ChooseStmt(Stmt):
    subject: Expr
    branches: list[WhenBranch]
    otherwise_body: Optional[list[Stmt]]


@dataclass
class RepeatTimesStmt(Stmt):
    count: Expr
    alias: Optional[str]
    body: list[Stmt]


@dataclass
class RepeatRangeStmt(Stmt):
    start: Expr
    end: Expr
    step: Optional[Expr]
    alias: Optional[str]
    body: list[Stmt]


@dataclass
class RepeatWhileStmt(Stmt):
    condition: Expr
    body: list[Stmt]


@dataclass
class RepeatForeverStmt(Stmt):
    body: list[Stmt]


@dataclass
class RepeatEachStmt(Stmt):
    var1: str
    var2: Optional[str]
    iterable: Expr
    body: list[Stmt]


@dataclass
class StopStmt(Stmt):
    pass


@dataclass
class SkipStmt(Stmt):
    pass


@dataclass
class FuncDefStmt(Stmt):
    name: str
    params: list[Param]
    body: list[Stmt]


@dataclass
class BlueprintDefStmt(Stmt):
    name: str
    parent: Optional[str]
    methods: list[FuncDefStmt]


@dataclass
class ReturnStmt(Stmt):
    value: Optional[Expr]


@dataclass
class FailStmt(Stmt):
    message: Expr


@dataclass
class TryStmt(Stmt):
    try_body: list[Stmt]
    error_name: Optional[str]
    catch_body: Optional[list[Stmt]]
    always_body: Optional[list[Stmt]]


@dataclass
class UseStmt(Stmt):
    module: str
    is_path: bool
    alias: Optional[str]


@dataclass
class FromUseStmt(Stmt):
    module: str
    is_path: bool
    items: list[tuple[str, Optional[str]]]  # [(symbol_name, alias_or_none), ...]
    import_all: bool = False


def format_ast(node: Any, indent: int = 0) -> str:
    """Pretty-print an AST tree for debugging (`--ast` and `:ast`)."""
    pad = "  " * indent
    if isinstance(node, list):
        if not node:
            return "[]"
        inner = "\n".join(f"{'  ' * (indent + 1)}{format_ast(item, indent + 1).lstrip()}" for item in node)
        return f"[\n{inner}\n{pad}]"
    if not isinstance(node, (ASTNode, Param, CallArg, IfBranch, WhenBranch)):
        return repr(node)

    cls_name = type(node).__name__
    fields_out: list[str] = []
    for k, v in vars(node).items():
        if k == "span":
            continue
        formatted = format_ast(v, indent + 1).lstrip()
        fields_out.append(f"{k}={formatted}")

    if not fields_out:
        return f"{pad}{cls_name}()"
    joined = ", ".join(fields_out)
    if "\n" not in joined and len(joined) < 72:
        return f"{pad}{cls_name}({joined})"
    multi = "\n".join(f"{'  ' * (indent + 1)}{f}" for f in fields_out)
    return f"{pad}{cls_name}(\n{multi}\n{pad})"

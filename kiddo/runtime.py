"""Runtime value representations, types, functions, blueprints, and helpers for KIDDO."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Optional

from kiddo import ast_nodes as ast
from kiddo.errors import KiddoMathError

if TYPE_CHECKING:
    from kiddo.environment import Environment
    from kiddo.interpreter import Interpreter

_INT_RE = re.compile(r"^-?(?:0|[1-9]\d*)$")
_FLOAT_RE = re.compile(r"^-?(?:0|[1-9]\d*)\.\d+$")


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def normalize_number(value: int | float, span: Any = None) -> int | float:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            raise KiddoMathError("Math result is out of range (infinity or NaN).", span=span)
        if value.is_integer():
            return int(value)
    return value


def is_truthy(value: Any) -> bool:
    """In KIDDO, only `false` and `nothing` are falsy (wrapped Python objects defer to `bool()`)."""
    if value is False or value is None:
        return False
    if hasattr(value, "obj") and hasattr(value, "py_type_name"):
        return bool(value.obj)
    return True


def parse_smart_input(raw: str) -> int | float | str:
    """Smart auto-typing for `ask()`: clean numbers become Number, preserving leading-zero IDs as Text."""
    cleaned = raw.rstrip("\r\n")
    trimmed = cleaned.strip()
    if _INT_RE.match(trimmed):
        return int(trimmed)
    if _FLOAT_RE.match(trimmed):
        return normalize_number(float(trimmed))
    return cleaned


def kiddo_type_name(value: Any) -> str:
    if value is None:
        return "Nothing"
    if isinstance(value, bool):
        return "Boolean"
    if is_number(value):
        return "Number"
    if isinstance(value, str):
        return "Text"
    if isinstance(value, list):
        return "List"
    if isinstance(value, dict):
        return "Map"
    if isinstance(value, (KiddoFunction, KiddoBuiltin, VMFunction)):
        return "Function"
    if isinstance(value, KiddoBlueprint):
        return "Blueprint"
    if isinstance(value, KiddoInstance):
        return value.blueprint.name
    if isinstance(value, KiddoModule):
        return "Module"
    if isinstance(value, KiddoType):
        return "Type"
    if hasattr(value, "py_type_name"):
        return f"Py({value.py_type_name})"
    if hasattr(value, "func") and hasattr(value, "name"):
        return "Function"
    return type(value).__name__


def format_value(value: Any, quote_strings: bool = False) -> str:
    """Convert any KIDDO runtime value to human-readable Text."""
    if value is None:
        return "nothing"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if is_number(value):
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, str):
        if quote_strings:
            escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            return f'"{escaped}"'
        return value
    if isinstance(value, list):
        inner = ", ".join(format_value(el, quote_strings=True) for el in value)
        return f"[{inner}]"
    if isinstance(value, dict):
        pairs = ", ".join(
            f"{format_value(k, quote_strings=True)}: {format_value(v, quote_strings=True)}"
            for k, v in value.items()
        )
        return "{" + pairs + "}"
    if isinstance(value, KiddoInstance):
        fields_str = ", ".join(
            f"{k}={format_value(v, quote_strings=True)}" for k, v in value.fields.items()
        )
        return f"<{value.blueprint.name} {fields_str}>".rstrip()
    if hasattr(value, "obj") and hasattr(value, "py_type_name"):
        return str(value.obj)
    return str(value)


def kiddo_equals(a: Any, b: Any) -> bool:
    """Strict type-safe equality (`true == 1` is False, unlike raw Python!)."""
    if hasattr(a, "obj") and hasattr(a, "py_type_name"):
        a = a.obj
    if hasattr(b, "obj") and hasattr(b, "py_type_name"):
        b = b.obj
    if type(a) is bool or type(b) is bool:
        return type(a) is type(b) and a == b
    if is_number(a) and is_number(b):
        return a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(kiddo_equals(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        if len(a) != len(b):
            return False
        for k, v in a.items():
            if k not in b or not kiddo_equals(v, b[k]):
                return False
        return True
    return type(a) is type(b) and a == b


@dataclass(frozen=True)
class KiddoType:
    """First-class type tag for `x is Number`, `x is Text`, etc."""
    name: str
    checker: Callable[[Any], bool]

    def __repr__(self) -> str:
        return f"<Type {self.name}>"


@dataclass
class VMFunction:
    """Compiled bytecode function closure executed by the KIDDO Virtual Machine."""
    name: str
    chunk: Any  # CodeChunk
    root_functions: list[Any]
    defaults: list[Any]
    closure: "Environment"
    bound_me: Optional["KiddoInstance"] = None

    def bind(self, instance: "KiddoInstance") -> "VMFunction":
        return VMFunction(
            name=self.name,
            chunk=self.chunk,
            root_functions=self.root_functions,
            defaults=self.defaults,
            closure=self.closure,
            bound_me=instance,
        )

    def __repr__(self) -> str:
        return f"<compiled function {self.name}>"


TYPE_NUMBER = KiddoType("Number", is_number)
TYPE_TEXT = KiddoType("Text", lambda v: isinstance(v, str))
TYPE_BOOLEAN = KiddoType("Boolean", lambda v: isinstance(v, bool))
TYPE_LIST = KiddoType("List", lambda v: isinstance(v, list))
TYPE_MAP = KiddoType("Map", lambda v: isinstance(v, dict))
TYPE_NOTHING = KiddoType("Nothing", lambda v: v is None)
TYPE_FUNCTION = KiddoType("Function", lambda v: isinstance(v, (KiddoFunction, KiddoBuiltin, VMFunction)))


@dataclass
class KiddoBuiltin:
    name: str
    func: Callable[..., Any]
    needs_interpreter: bool = False

    def __repr__(self) -> str:
        return f"<built-in function {self.name}>"


@dataclass
class KiddoFunction:
    name: str
    params: list[ast.Param]
    body: list[ast.Stmt] | ast.Expr
    closure: "Environment"
    bound_me: Optional["KiddoInstance"] = None

    def bind(self, instance: "KiddoInstance") -> "KiddoFunction":
        return KiddoFunction(
            name=self.name,
            params=self.params,
            body=self.body,
            closure=self.closure,
            bound_me=instance,
        )

    def __repr__(self) -> str:
        return f"<function {self.name}>"


@dataclass
class KiddoBlueprint:
    name: str
    parent: Optional["KiddoBlueprint"]
    methods: dict[str, KiddoFunction] = field(default_factory=dict)

    def find_method(self, name: str) -> Optional[KiddoFunction]:
        if name in self.methods:
            return self.methods[name]
        if self.parent is not None:
            return self.parent.find_method(name)
        return None

    def is_subclass_of(self, other: "KiddoBlueprint") -> bool:
        cur: Optional[KiddoBlueprint] = self
        while cur is not None:
            if cur is other:
                return True
            cur = cur.parent
        return False

    def __repr__(self) -> str:
        return f"<blueprint {self.name}>"


@dataclass
class KiddoInstance:
    blueprint: KiddoBlueprint
    fields: dict[str, Any] = field(default_factory=dict)


@dataclass
class KiddoModule:
    name: str
    exports: dict[str, Any] = field(default_factory=dict)

    def __repr__(self) -> str:
        return f"<module {self.name}>"


# Internal Control-Flow Signals
class _ReturnSignal(Exception):
    def __init__(self, value: Any) -> None:
        self.value = value


class _StopSignal(Exception):
    pass


class _SkipSignal(Exception):
    pass

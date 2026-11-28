"""
Seamless Python Library Interoperability Bridge (`kiddo/py_bridge.py`).

Lets KIDDO programs import and use ANY Python standard library or third-party `pip`
package (e.g. `datetime`, `re`, `sqlite3`, `hashlib`, `numpy`, `requests`) using pure
KIDDO syntax (`use`, `from ... use ...`, `.method()`, `[idx]`, `repeat each`, and
passing KIDDO `define` functions as Python callbacks!).
"""

from __future__ import annotations

import importlib
import importlib.util
import numbers
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Optional

from kiddo.errors import KiddoNameError, KiddoRuntimeError, suggest_identifier
from kiddo.runtime import (
    KiddoBuiltin,
    KiddoFunction,
    KiddoModule,
    VMFunction,
    normalize_number,
)

if TYPE_CHECKING:
    from kiddo.tokens import SourceSpan


@dataclass
class KiddoPyObject:
    """Wraps any non-primitive Python object so it behaves like a native KIDDO value."""

    obj: Any

    @property
    def py_type_name(self) -> str:
        return type(self.obj).__name__

    def __repr__(self) -> str:
        return repr(self.obj)

    def __str__(self) -> str:
        return str(self.obj)


@dataclass
class KiddoPyCallable:
    """Wraps any Python function, bound method, or class constructor for KIDDO calls."""

    func: Callable[..., Any]
    name: str

    def __repr__(self) -> str:
        return f"<python callable {self.name}>"


def is_python_module_available(module_name: str) -> bool:
    """Return True if `module_name` can be resolved by Python's import machinery."""
    clean = module_name.strip()
    if not clean or "/" in clean or "\\" in clean or clean.endswith(".kid"):
        return False
    try:
        return importlib.util.find_spec(clean) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def py_to_kiddo(value: Any) -> Any:
    """Convert a Python return value into the most natural KIDDO runtime value."""
    if value is None or isinstance(value, str):
        return value
    if type(value).__name__ in ("bool", "bool_"):
        return bool(value)
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        return normalize_number(float(value))
    if isinstance(value, (KiddoPyObject, KiddoPyCallable, KiddoModule, KiddoFunction, KiddoBuiltin, VMFunction)):
        return value
    if isinstance(value, list):
        return [py_to_kiddo(v) for v in value]
    if isinstance(value, tuple):
        return [py_to_kiddo(v) for v in value]
    if isinstance(value, dict):
        return {py_to_kiddo(k): py_to_kiddo(v) for k, v in value.items()}
    if callable(value):
        name = getattr(value, "__name__", type(value).__name__)
        return KiddoPyCallable(func=value, name=str(name))
    return KiddoPyObject(value)


def kiddo_to_py(value: Any, runtime: Any = None, span: Any = None) -> Any:
    """Convert a KIDDO value into a Python value, wrapping KIDDO functions as callbacks."""
    if isinstance(value, KiddoPyObject):
        return value.obj
    if isinstance(value, KiddoPyCallable):
        return value.func
    if isinstance(value, (KiddoFunction, VMFunction, KiddoBuiltin)) and runtime is not None:
        def _kiddo_callback(*args: Any, **kwargs: Any) -> Any:
            k_pos = [py_to_kiddo(a) for a in args]
            k_kw = {k: py_to_kiddo(v) for k, v in kwargs.items()}
            res = runtime.call_value(value, k_pos, k_kw, span)
            return kiddo_to_py(res, runtime=runtime, span=span)

        return _kiddo_callback
    if isinstance(value, list):
        return [kiddo_to_py(v, runtime=runtime, span=span) for v in value]
    if isinstance(value, dict):
        return {
            kiddo_to_py(k, runtime=runtime, span=span): kiddo_to_py(v, runtime=runtime, span=span)
            for k, v in value.items()
        }
    return value


def invoke_py_callable(
    callee: KiddoPyCallable,
    pos_args: list[Any],
    kw_args: dict[str, Any],
    runtime: Any,
    span: "SourceSpan",
) -> Any:
    """Invoke a wrapped Python callable using KIDDO arguments and convert the result."""
    py_pos = [kiddo_to_py(a, runtime=runtime, span=span) for a in pos_args]
    py_kw = {k: kiddo_to_py(v, runtime=runtime, span=span) for k, v in kw_args.items()}
    try:
        res = callee.func(*py_pos, **py_kw)
    except Exception as exc:
        from kiddo.errors import KiddoError
        if isinstance(exc, KiddoError):
            raise
        raise KiddoRuntimeError(
            f"Python error in '{callee.name}()': {type(exc).__name__}: {exc}",
            span=span,
        ) from exc
    return py_to_kiddo(res)


def load_python_module(module_spec: str, span: "SourceSpan") -> tuple[KiddoModule, str]:
    """
    Import a Python module (with optional `py:` prefix) as a `KiddoModule`.
    Returns `(KiddoModule, default_binding_name)`.
    """
    mod_name = module_spec[3:].strip() if module_spec.startswith("py:") else module_spec.strip()
    if not mod_name:
        raise KiddoRuntimeError(
            "Empty Python module name after 'py:'.",
            span=span,
            hint='Example: use "py:datetime" as dt',
        )

    try:
        py_mod = importlib.import_module(mod_name)
    except Exception as exc:
        raise KiddoRuntimeError(
            f"Could not import Python module '{mod_name}': {exc}",
            span=span,
            hint=f"If '{mod_name}' is a third-party package, install it with: pip install {mod_name.split('.')[0]}",
        ) from exc

    exports: dict[str, Any] = {}
    for attr_name in dir(py_mod):
        if attr_name.startswith("_"):
            continue
        try:
            exports[attr_name] = py_to_kiddo(getattr(py_mod, attr_name))
        except Exception:
            continue

    default_name = mod_name.rsplit(".", 1)[-1]
    return KiddoModule(name=mod_name, exports=exports), default_name


def get_py_member(target: KiddoPyObject, member: str, span: "SourceSpan") -> Any:
    """Read an attribute or method from a `KiddoPyObject`."""
    try:
        val = getattr(target.obj, member)
    except AttributeError as exc:
        public_attrs = [a for a in dir(target.obj) if not a.startswith("_")]
        raise KiddoNameError(
            f"Python object '{target.py_type_name}' has no attribute or method '{member}'.",
            span=span,
            hint=suggest_identifier(member, public_attrs),
        ) from exc
    return py_to_kiddo(val)


def set_py_member(target: KiddoPyObject, member: str, val: Any, runtime: Any, span: "SourceSpan") -> None:
    """Set an attribute on a `KiddoPyObject`."""
    try:
        setattr(target.obj, member, kiddo_to_py(val, runtime=runtime, span=span))
    except Exception as exc:
        raise KiddoRuntimeError(
            f"Cannot set '.{member}' on Python '{target.py_type_name}': {exc}",
            span=span,
        ) from exc

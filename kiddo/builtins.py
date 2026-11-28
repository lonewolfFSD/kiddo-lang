"""Always-available KIDDO Prelude functions and Type tags (Phase 3 Expanded)."""

from __future__ import annotations

import copy
import json
import random as _py_random
import statistics as _stats
from typing import TYPE_CHECKING, Any

from kiddo.errors import (
    KiddoArgumentError,
    KiddoIndexError,
    KiddoRuntimeError,
    KiddoTypeError,
)
from kiddo.runtime import (
    TYPE_BOOLEAN,
    TYPE_FUNCTION,
    TYPE_LIST,
    TYPE_MAP,
    TYPE_NOTHING,
    TYPE_NUMBER,
    TYPE_TEXT,
    KiddoBuiltin,
    format_value,
    is_number,
    is_truthy,
    kiddo_equals,
    kiddo_type_name,
    normalize_number,
    parse_smart_input,
)
from kiddo.tokens import SourceSpan

if TYPE_CHECKING:
    from kiddo.environment import Environment
    from kiddo.interpreter import Interpreter


def _require_type(val: Any, check: Any, expected: str, fn_name: str) -> None:
    if not check(val):
        raise KiddoTypeError(f"'{fn_name}()' expects {expected}, got {kiddo_type_name(val)}.")


def install_prelude(env: "Environment", interp: "Interpreter") -> None:
    """Populate `env` with built-in types and Phase 3 prelude functions."""

    env.define("Number", TYPE_NUMBER)
    env.define("Text", TYPE_TEXT)
    env.define("Boolean", TYPE_BOOLEAN)
    env.define("List", TYPE_LIST)
    env.define("Map", TYPE_MAP)
    env.define("Nothing", TYPE_NOTHING)
    env.define("Function", TYPE_FUNCTION)

    def reg(name: str, fn: Any, needs_interp: bool = False) -> None:
        env.define(name, KiddoBuiltin(name=name, func=fn, needs_interpreter=needs_interp))

    # --- I/O, Assertions & Debugging ---
    def _show(rt: "Interpreter", _span: SourceSpan, *args: Any) -> None:
        rt.output_fn(" ".join(format_value(a) for a in args))
        return None

    def _ask(rt: "Interpreter", span: SourceSpan, prompt: Any = "") -> Any:
        try:
            raw = rt.input_fn(format_value(prompt))
        except EOFError as exc:
            raise KiddoRuntimeError(
                "Input ended unexpectedly while waiting for 'ask()'.",
                span=span,
                hint="Provide a line of input when running interactively or piping stdin.",
            ) from exc
        return parse_smart_input(raw)

    def _ask_text(rt: "Interpreter", span: SourceSpan, prompt: Any = "") -> str:
        try:
            raw = rt.input_fn(format_value(prompt))
        except EOFError as exc:
            raise KiddoRuntimeError("Input ended unexpectedly while waiting for 'ask_text()'.", span=span) from exc
        return raw.rstrip("\r\n")

    def _debug(rt: "Interpreter", span: SourceSpan, value: Any, label: str = "") -> Any:
        prefix = f"{label} = " if label else ""
        rt.output_fn(
            f"[DEBUG {span.filename}:{span.line}] {prefix}{format_value(value, quote_strings=True)} ({kiddo_type_name(value)})"
        )
        return value

    def _last_error(rt: "Interpreter", _span: SourceSpan) -> Any:
        return dict(rt.last_error_info) if rt.last_error_info is not None else None

    def _assert_true(rt: "Interpreter", span: SourceSpan, condition: Any, message: Any = "Assertion failed!") -> bool:
        if not is_truthy(condition):
            raise KiddoRuntimeError(format_value(message), span=span)
        return True

    def _pause_debugger(rt: "Interpreter", _span: SourceSpan) -> None:
        from kiddo.devtools.debugger import KiddoDebugger

        if getattr(rt, "debugger", None) is None:
            dbg = KiddoDebugger(rt, start_paused=True)
            dbg.attach()
        else:
            rt.debugger.request_pause()
        return None

    reg("show", _show, needs_interp=True)
    reg("ask", _ask, needs_interp=True)
    reg("ask_text", _ask_text, needs_interp=True)
    reg("debug", _debug, needs_interp=True)
    reg("pause", _pause_debugger, needs_interp=True)
    reg("breakpoint", _pause_debugger, needs_interp=True)
    reg("last_error", _last_error, needs_interp=True)
    reg("assert_true", _assert_true, needs_interp=True)

    # --- Type Conversions & Reflection ---
    def _to_number(value: Any, base: Any = 10) -> int | float:
        if is_number(value):
            return normalize_number(value)
        if isinstance(value, bool):
            return 1 if value else 0
        if isinstance(value, str):
            s = value.strip()
            try:
                if int(base) != 10:
                    return int(s, int(base))
                if s.lower().startswith(("0x", "0b", "0o")):
                    return int(s, 0)
                if "." in s or "e" in s.lower():
                    return normalize_number(float(s))
                return int(s)
            except ValueError as exc:
                raise KiddoTypeError(
                    f"Cannot convert Text {format_value(value, quote_strings=True)} to a Number.",
                    hint="Make sure the text contains valid digits like \"42\" or \"3.14\".",
                ) from exc
        raise KiddoTypeError(f"Cannot convert {kiddo_type_name(value)} to a Number.")

    def _to_text(value: Any) -> str:
        return format_value(value)

    def _to_bool(value: Any) -> bool:
        return is_truthy(value)

    def _to_list(value: Any) -> list[Any]:
        if isinstance(value, list):
            return list(value)
        if isinstance(value, str):
            return list(value)
        if isinstance(value, dict):
            return list(value.keys())
        raise KiddoTypeError(f"Cannot convert {kiddo_type_name(value)} to a List.")

    def _format_num(n: Any, decimals: Any = 2) -> str:
        _require_type(n, is_number, "a Number", "format_num")
        _require_type(decimals, is_number, "a Number of decimals", "format_num")
        return f"{float(n):.{max(0, int(decimals))}f}"

    reg("number", _to_number)
    reg("text", _to_text)
    reg("bool", _to_bool)
    reg("list", _to_list)
    reg("type_of", kiddo_type_name)
    reg("format_num", _format_num)
    reg("copy_of", lambda v: copy.deepcopy(v))

    # --- Lists, Maps & Higher-Order Functions ---
    def _length(value: Any) -> int:
        if isinstance(value, (list, str, dict)):
            return len(value)
        if hasattr(value, "obj") and hasattr(value.obj, "__len__"):
            return len(value.obj)
        raise KiddoTypeError(f"'length()' works on Lists, Text, and Maps, got {kiddo_type_name(value)}.")

    def _push(lst: Any, item: Any) -> int:
        _require_type(lst, lambda v: isinstance(v, list), "a List", "push")
        lst.append(item)
        return len(lst)

    def _pop(lst: Any) -> Any:
        _require_type(lst, lambda v: isinstance(v, list), "a List", "pop")
        if not lst:
            raise KiddoIndexError("Cannot 'pop()' from an empty List.")
        return lst.pop()

    def _insert(lst: Any, idx: Any, item: Any) -> None:
        _require_type(lst, lambda v: isinstance(v, list), "a List", "insert")
        _require_type(idx, is_number, "a Number index", "insert")
        lst.insert(int(idx), item)
        return None

    def _remove_at(lst: Any, idx: Any) -> Any:
        _require_type(lst, lambda v: isinstance(v, list), "a List", "remove_at")
        _require_type(idx, is_number, "a Number index", "remove_at")
        i = int(idx)
        actual = len(lst) + i if i < 0 else i
        if actual < 0 or actual >= len(lst):
            raise KiddoIndexError(f"Index {i} out of range for 'remove_at()'.")
        return lst.pop(actual)

    def _find_index(seq: Any, target: Any) -> int:
        if isinstance(seq, str):
            return seq.find(format_value(target))
        _require_type(seq, lambda v: isinstance(v, list), "a List or Text", "find_index")
        for idx, el in enumerate(seq):
            if kiddo_equals(el, target):
                return idx
        return -1

    def _contains(seq: Any, item: Any) -> bool:
        if isinstance(seq, str):
            return format_value(item) in seq
        if isinstance(seq, list):
            return any(kiddo_equals(item, el) for el in seq)
        if isinstance(seq, dict):
            return item in seq
        raise KiddoTypeError(f"'contains()' expects a List, Map, or Text, got {kiddo_type_name(seq)}.")

    def _count_of(seq: Any, item: Any) -> int:
        if isinstance(seq, str):
            return seq.count(format_value(item))
        _require_type(seq, lambda v: isinstance(v, list), "a List or Text", "count_of")
        return sum(1 for el in seq if kiddo_equals(item, el))

    def _unique(lst: Any) -> list[Any]:
        _require_type(lst, lambda v: isinstance(v, list), "a List", "unique")
        out: list[Any] = []
        for el in lst:
            if not any(kiddo_equals(el, seen) for seen in out):
                out.append(el)
        return out

    def _flat(lst: Any) -> list[Any]:
        _require_type(lst, lambda v: isinstance(v, list), "a List", "flat")
        out: list[Any] = []
        for el in lst:
            if isinstance(el, list):
                out.extend(el)
            else:
                out.append(el)
        return out

    def _zip(a: Any, b: Any) -> list[list[Any]]:
        _require_type(a, lambda v: isinstance(v, list), "a List", "zip")
        _require_type(b, lambda v: isinstance(v, list), "a List", "zip")
        return [[x, y] for x, y in zip(a, b)]

    def _keys(mp: Any) -> list[Any]:
        _require_type(mp, lambda v: isinstance(v, dict), "a Map", "keys")
        return list(mp.keys())

    def _values(mp: Any) -> list[Any]:
        _require_type(mp, lambda v: isinstance(v, dict), "a Map", "values")
        return list(mp.values())

    def _entries(mp: Any) -> list[list[Any]]:
        _require_type(mp, lambda v: isinstance(v, dict), "a Map", "entries")
        return [[k, v] for k, v in mp.items()]

    def _get(mp: Any, key: Any, default: Any = None) -> Any:
        _require_type(mp, lambda v: isinstance(v, dict), "a Map", "get")
        return mp.get(key, default)

    def _has_key(mp: Any, key: Any) -> bool:
        _require_type(mp, lambda v: isinstance(v, dict), "a Map", "has_key")
        return key in mp

    def _remove_key(mp: Any, key: Any, default: Any = None) -> Any:
        _require_type(mp, lambda v: isinstance(v, dict), "a Map", "remove_key")
        return mp.pop(key, default)

    def _merge(m1: Any, m2: Any) -> dict[Any, Any]:
        _require_type(m1, lambda v: isinstance(v, dict), "a Map", "merge")
        _require_type(m2, lambda v: isinstance(v, dict), "a Map", "merge")
        return {**m1, **m2}

    def _sort(lst: Any) -> list[Any]:
        _require_type(lst, lambda v: isinstance(v, list), "a List", "sort")
        try:
            return sorted(lst)
        except TypeError as exc:
            raise KiddoTypeError("Cannot sort List containing mixed, incomparable types.") from exc

    def _reverse(seq: Any) -> Any:
        if isinstance(seq, list):
            return list(reversed(seq))
        if isinstance(seq, str):
            return seq[::-1]
        raise KiddoTypeError(f"'reverse()' expects a List or Text, got {kiddo_type_name(seq)}.")

    def _map(rt: "Interpreter", span: SourceSpan, lst: Any, fn: Any) -> list[Any]:
        _require_type(lst, lambda v: isinstance(v, list), "a List", "map")
        return [rt.call_value(fn, [item], {}, span) for item in lst]

    def _filter(rt: "Interpreter", span: SourceSpan, lst: Any, fn: Any) -> list[Any]:
        _require_type(lst, lambda v: isinstance(v, list), "a List", "filter")
        return [item for item in lst if is_truthy(rt.call_value(fn, [item], {}, span))]

    def _reduce(rt: "Interpreter", span: SourceSpan, lst: Any, fn: Any, initial: Any) -> Any:
        _require_type(lst, lambda v: isinstance(v, list), "a List", "reduce")
        acc = initial
        for item in lst:
            acc = rt.call_value(fn, [acc, item], {}, span)
        return acc

    def _any_true(lst: Any) -> bool:
        _require_type(lst, lambda v: isinstance(v, list), "a List", "any_true")
        return any(is_truthy(el) for el in lst)

    def _all_true(lst: Any) -> bool:
        _require_type(lst, lambda v: isinstance(v, list), "a List", "all_true")
        return all(is_truthy(el) for el in lst)

    def _range_list(start: Any, end: Any, step: Any = 1) -> list[int | float]:
        if not (is_number(start) and is_number(end) and is_number(step)):
            raise KiddoTypeError("'range_list()' arguments must be Numbers.")
        if step == 0:
            raise KiddoArgumentError("'range_list()' step cannot be 0.")
        out: list[int | float] = []
        cur = normalize_number(start)
        end_n = normalize_number(end)
        step_n = normalize_number(step)
        while (cur <= end_n) if step_n > 0 else (cur >= end_n):
            out.append(cur)
            cur = normalize_number(cur + step_n)
        return out

    reg("length", _length)
    reg("push", _push)
    reg("pop", _pop)
    reg("insert", _insert)
    reg("remove_at", _remove_at)
    reg("find_index", _find_index)
    reg("contains", _contains)
    reg("count_of", _count_of)
    reg("unique", _unique)
    reg("flat", _flat)
    reg("zip", _zip)
    reg("keys", _keys)
    reg("values", _values)
    reg("entries", _entries)
    reg("get", _get)
    reg("has_key", _has_key)
    reg("remove_key", _remove_key)
    reg("merge", _merge)
    reg("sort", _sort)
    reg("reverse", _reverse)
    reg("map", _map, needs_interp=True)
    reg("filter", _filter, needs_interp=True)
    reg("reduce", _reduce, needs_interp=True)
    reg("any_true", _any_true)
    reg("all_true", _all_true)
    reg("range_list", _range_list)

    # --- Math, Statistics & Random Essentials ---
    def _min(*args: Any) -> Any:
        items = args[0] if (len(args) == 1 and isinstance(args[0], list)) else list(args)
        if not items:
            raise KiddoArgumentError("'min()' requires at least one value or a non-empty List.")
        try:
            return min(items)
        except TypeError as exc:
            raise KiddoTypeError("'min()' items must all be comparable Numbers or Text.") from exc

    def _max(*args: Any) -> Any:
        items = args[0] if (len(args) == 1 and isinstance(args[0], list)) else list(args)
        if not items:
            raise KiddoArgumentError("'max()' requires at least one value or a non-empty List.")
        try:
            return max(items)
        except TypeError as exc:
            raise KiddoTypeError("'max()' items must all be comparable Numbers or Text.") from exc

    def _sum(lst: Any) -> int | float:
        _require_type(lst, lambda v: isinstance(v, list), "a List of Numbers", "sum")
        total: int | float = 0
        for el in lst:
            if not is_number(el):
                raise KiddoTypeError(f"'sum()' requires all List items to be Numbers, got {kiddo_type_name(el)}.")
            total += el
        return normalize_number(total)

    def _average(lst: Any) -> int | float:
        _require_type(lst, lambda v: isinstance(v, list), "a List of Numbers", "average")
        if not lst:
            raise KiddoArgumentError("'average()' requires a non-empty List.")
        return normalize_number(_sum(lst) / len(lst))

    def _median(lst: Any) -> int | float:
        _require_type(lst, lambda v: isinstance(v, list), "a List of Numbers", "median")
        if not lst:
            raise KiddoArgumentError("'median()' requires a non-empty List.")
        for el in lst:
            if not is_number(el):
                raise KiddoTypeError("'median()' requires all List items to be Numbers.")
        return normalize_number(_stats.median(lst))

    def _abs(n: Any) -> int | float:
        _require_type(n, is_number, "a Number", "abs")
        return normalize_number(abs(n))

    def _round(n: Any, digits: Any = 0) -> int | float:
        _require_type(n, is_number, "a Number", "round")
        _require_type(digits, is_number, "a Number of digits", "round")
        d = int(digits)
        return int(round(n)) if d == 0 else normalize_number(round(float(n), d))

    def _random(lo: Any, hi: Any) -> int:
        if not (is_number(lo) and is_number(hi)):
            raise KiddoTypeError("'random(min, max)' requires two Numbers.")
        a, b = int(lo), int(hi)
        if a > b:
            a, b = b, a
        return _py_random.randint(a, b)

    def _pick(seq: Any) -> Any:
        if not isinstance(seq, (list, str)) or len(seq) == 0:
            raise KiddoArgumentError("'pick()' requires a non-empty List or Text.")
        return _py_random.choice(seq)

    reg("min", _min)
    reg("max", _max)
    reg("sum", _sum)
    reg("average", _average)
    reg("median", _median)
    reg("abs", _abs)
    reg("round", _round)
    reg("random", _random)
    reg("pick", _pick)

    # --- String Manipulation Suite ---
    def _upper(s: Any) -> str:
        _require_type(s, lambda v: isinstance(v, str), "Text", "upper")
        return s.upper()

    def _lower(s: Any) -> str:
        _require_type(s, lambda v: isinstance(v, str), "Text", "lower")
        return s.lower()

    def _title_case(s: Any) -> str:
        _require_type(s, lambda v: isinstance(v, str), "Text", "title_case")
        return s.title()

    def _trim(s: Any) -> str:
        _require_type(s, lambda v: isinstance(v, str), "Text", "trim")
        return s.strip()

    def _trim_left(s: Any) -> str:
        _require_type(s, lambda v: isinstance(v, str), "Text", "trim_left")
        return s.lstrip()

    def _trim_right(s: Any) -> str:
        _require_type(s, lambda v: isinstance(v, str), "Text", "trim_right")
        return s.rstrip()

    def _split(s: Any, sep: Any = " ") -> list[str]:
        _require_type(s, lambda v: isinstance(v, str), "Text", "split")
        _require_type(sep, lambda v: isinstance(v, str), "Text separator", "split")
        return list(s) if sep == "" else s.split(sep)

    def _lines(s: Any) -> list[str]:
        _require_type(s, lambda v: isinstance(v, str), "Text", "lines")
        return s.splitlines()

    def _chars(s: Any) -> list[str]:
        _require_type(s, lambda v: isinstance(v, str), "Text", "chars")
        return list(s)

    def _join(lst: Any, sep: Any = "") -> str:
        _require_type(lst, lambda v: isinstance(v, list), "a List", "join")
        _require_type(sep, lambda v: isinstance(v, str), "Text separator", "join")
        return sep.join(format_value(item) for item in lst)

    def _replace(s: Any, old: Any, new: Any) -> str:
        _require_type(s, lambda v: isinstance(v, str), "Text", "replace")
        return s.replace(format_value(old), format_value(new))

    def _starts_with(s: Any, prefix: Any) -> bool:
        _require_type(s, lambda v: isinstance(v, str), "Text", "starts_with")
        return s.startswith(format_value(prefix))

    def _ends_with(s: Any, suffix: Any) -> bool:
        _require_type(s, lambda v: isinstance(v, str), "Text", "ends_with")
        return s.endswith(format_value(suffix))

    def _find(s: Any, sub: Any) -> int:
        _require_type(s, lambda v: isinstance(v, str), "Text", "find")
        return s.find(format_value(sub))

    def _pad_left(s: Any, width: Any, ch: Any = " ") -> str:
        _require_type(s, lambda v: isinstance(v, str), "Text", "pad_left")
        _require_type(width, is_number, "Number width", "pad_left")
        fill = str(ch)[0] if str(ch) else " "
        return s.rjust(int(width), fill)

    def _pad_right(s: Any, width: Any, ch: Any = " ") -> str:
        _require_type(s, lambda v: isinstance(v, str), "Text", "pad_right")
        _require_type(width, is_number, "Number width", "pad_right")
        fill = str(ch)[0] if str(ch) else " "
        return s.ljust(int(width), fill)

    def _is_digit(s: Any) -> bool:
        _require_type(s, lambda v: isinstance(v, str), "Text", "is_digit")
        return s.isdigit()

    def _is_alpha(s: Any) -> bool:
        _require_type(s, lambda v: isinstance(v, str), "Text", "is_alpha")
        return s.isalpha()

    def _char_code(ch: Any) -> int:
        _require_type(ch, lambda v: isinstance(v, str), "a 1-character Text", "char_code")
        if len(ch) != 1:
            raise KiddoArgumentError("'char_code()' expects a single character.")
        return ord(ch)

    def _from_char_code(code: Any) -> str:
        _require_type(code, is_number, "a Number code point", "from_char_code")
        return chr(int(code))

    reg("upper", _upper)
    reg("lower", _lower)
    reg("title_case", _title_case)
    reg("trim", _trim)
    reg("trim_left", _trim_left)
    reg("trim_right", _trim_right)
    reg("split", _split)
    reg("lines", _lines)
    reg("chars", _chars)
    reg("join", _join)
    reg("replace", _replace)
    reg("starts_with", _starts_with)
    reg("ends_with", _ends_with)
    reg("find", _find)
    reg("pad_left", _pad_left)
    reg("pad_right", _pad_right)
    reg("is_digit", _is_digit)
    reg("is_alpha", _is_alpha)
    reg("char_code", _char_code)
    reg("from_char_code", _from_char_code)

    # --- In-Memory JSON Helpers ---
    def _json_parse(raw: Any) -> Any:
        _require_type(raw, lambda v: isinstance(v, str), "JSON Text", "json_parse")
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise KiddoRuntimeError(f"Invalid JSON text: {exc.msg}") from exc

    def _json_text(val: Any, indent: Any = None) -> str:
        ind = int(indent) if is_number(indent) else None
        try:
            return json.dumps(val, indent=ind, ensure_ascii=False)
        except TypeError as exc:
            raise KiddoTypeError(f"Cannot convert value to JSON: {exc}") from exc

    reg("json_parse", _json_parse)
    reg("json_text", _json_text)

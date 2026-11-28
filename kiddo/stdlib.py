"""Built-in KIDDO Standard Library modules loaded via `use` / `from ... use` (Phase 3)."""

from __future__ import annotations

import csv
import datetime
import json
import math as _math
import os
import shutil
import subprocess
import sys
import time as _time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kiddo.errors import (
    KiddoArgumentError,
    KiddoMathError,
    KiddoNameError,
    KiddoRuntimeError,
    KiddoTypeError,
    suggest_identifier,
)
from kiddo.runtime import (
    KiddoBuiltin,
    KiddoModule,
    format_value,
    is_number,
    normalize_number,
    parse_smart_input,
)
from kiddo.tokens import SourceSpan

if TYPE_CHECKING:
    from kiddo.interpreter import Interpreter

AVAILABLE_MODULES = ("math", "files", "json", "time", "web", "system", "turtle", "game")


def _wrap(exports: dict[str, Any], name: str, fn: Any, needs_interp: bool = False) -> None:
    exports[name] = KiddoBuiltin(name=name, func=fn, needs_interpreter=needs_interp)


def load_builtin_module(name: str, interp: "Interpreter", span: SourceSpan) -> KiddoModule:
    cache_key = f"builtin:{name}"
    if cache_key in interp._module_cache:
        return interp._module_cache[cache_key]

    builders = {
        "math": _build_math,
        "files": _build_files,
        "json": _build_json,
        "time": _build_time,
        "web": _build_web,
        "system": _build_system,
        "turtle": _build_turtle,
        "game": _build_game,
    }
    if name not in builders:
        raise KiddoNameError(
            f"Unknown built-in module '{name}'.",
            span=span,
            hint=suggest_identifier(name, AVAILABLE_MODULES)
            or f"Available modules: {', '.join(AVAILABLE_MODULES)} (or pass a quoted file path like use \"my_file.kid\").",
        )
    mod = builders[name](interp)
    interp._module_cache[cache_key] = mod
    return mod


# ============================================================================
# 1. `use math` (Comprehensive Math, Trig & Number Theory)
# ============================================================================

def _build_math(_interp: "Interpreter") -> KiddoModule:
    ex: dict[str, Any] = {
        "pi": _math.pi,
        "e": _math.e,
        "tau": _math.tau,
    }

    def _num(x: Any, fn_name: str) -> float:
        if not is_number(x):
            raise KiddoTypeError(f"'math.{fn_name}()' expects a Number, got {type(x).__name__}.")
        return float(x)

    def _int_arg(x: Any, fn_name: str) -> int:
        if not is_number(x) or (isinstance(x, float) and not x.is_integer()):
            raise KiddoTypeError(f"'math.{fn_name}()' expects a whole Number.")
        return int(x)

    def _sqrt(x: Any) -> int | float:
        v = _num(x, "sqrt")
        if v < 0:
            raise KiddoMathError("'math.sqrt()' requires a non-negative Number.")
        return normalize_number(_math.sqrt(v))

    def _cbrt(x: Any) -> int | float:
        v = _num(x, "cbrt")
        res = (abs(v) ** (1.0 / 3.0)) * (-1 if v < 0 else 1)
        return normalize_number(round(res, 12))

    def _is_prime(n: Any) -> bool:
        val = _int_arg(n, "is_prime")
        if val < 2:
            return False
        if val in (2, 3):
            return True
        if val % 2 == 0 or val % 3 == 0:
            return False
        i = 5
        while i * i <= val:
            if val % i == 0 or val % (i + 2) == 0:
                return False
            i += 6
        return True

    def _factorial(n: Any) -> int:
        val = _int_arg(n, "factorial")
        if val < 0:
            raise KiddoMathError("'math.factorial()' requires n >= 0.")
        return _math.factorial(val)

    _wrap(ex, "sqrt", _sqrt)
    _wrap(ex, "cbrt", _cbrt)
    _wrap(ex, "pow", lambda a, b: normalize_number(_math.pow(_num(a, "pow"), _num(b, "pow"))))
    _wrap(ex, "exp", lambda x: normalize_number(_math.exp(_num(x, "exp"))))
    _wrap(ex, "sin", lambda x: normalize_number(_math.sin(_num(x, "sin"))))
    _wrap(ex, "cos", lambda x: normalize_number(_math.cos(_num(x, "cos"))))
    _wrap(ex, "tan", lambda x: normalize_number(_math.tan(_num(x, "tan"))))
    _wrap(ex, "asin", lambda x: normalize_number(_math.asin(_num(x, "asin"))))
    _wrap(ex, "acos", lambda x: normalize_number(_math.acos(_num(x, "acos"))))
    _wrap(ex, "atan", lambda x: normalize_number(_math.atan(_num(x, "atan"))))
    _wrap(ex, "atan2", lambda y, x: normalize_number(_math.atan2(_num(y, "atan2"), _num(x, "atan2"))))
    _wrap(ex, "radians", lambda deg: normalize_number(_math.radians(_num(deg, "radians"))))
    _wrap(ex, "degrees", lambda rad: normalize_number(_math.degrees(_num(rad, "degrees"))))
    _wrap(ex, "sin_deg", lambda deg: normalize_number(round(_math.sin(_math.radians(_num(deg, "sin_deg"))), 12)))
    _wrap(ex, "cos_deg", lambda deg: normalize_number(round(_math.cos(_math.radians(_num(deg, "cos_deg"))), 12)))
    _wrap(ex, "floor", lambda x: int(_math.floor(_num(x, "floor"))))
    _wrap(ex, "ceil", lambda x: int(_math.ceil(_num(x, "ceil"))))
    _wrap(ex, "trunc", lambda x: int(_math.trunc(_num(x, "trunc"))))
    _wrap(ex, "log", lambda x, base=_math.e: normalize_number(_math.log(_num(x, "log"), _num(base, "log"))))
    _wrap(ex, "log10", lambda x: normalize_number(_math.log10(_num(x, "log10"))))
    _wrap(ex, "log2", lambda x: normalize_number(_math.log2(_num(x, "log2"))))
    _wrap(ex, "hypot", lambda x, y: normalize_number(_math.hypot(_num(x, "hypot"), _num(y, "hypot"))))
    _wrap(ex, "gcd", lambda a, b: _math.gcd(_int_arg(a, "gcd"), _int_arg(b, "gcd")))
    _wrap(ex, "lcm", lambda a, b: _math.lcm(_int_arg(a, "lcm"), _int_arg(b, "lcm")))
    _wrap(ex, "factorial", _factorial)
    _wrap(ex, "is_prime", _is_prime)
    _wrap(ex, "is_even", lambda n: _int_arg(n, "is_even") % 2 == 0)
    _wrap(ex, "is_odd", lambda n: _int_arg(n, "is_odd") % 2 != 0)
    _wrap(ex, "sign", lambda x: 0 if _num(x, "sign") == 0 else (1 if _num(x, "sign") > 0 else -1))
    _wrap(ex, "lerp", lambda a, b, t: normalize_number(_num(a, "lerp") + (_num(b, "lerp") - _num(a, "lerp")) * _num(t, "lerp")))
    _wrap(
        ex,
        "clamp",
        lambda x, lo, hi: normalize_number(max(_num(lo, "clamp"), min(_num(hi, "clamp"), _num(x, "clamp")))),
    )
    return KiddoModule("math", ex)


# ============================================================================
# 2. `use files` (Text, Lines, Directories, Copy/Move, JSON & CSV)
# ============================================================================

def _build_files(interp: "Interpreter") -> KiddoModule:
    ex: dict[str, Any] = {}

    def _resolve(p: Any) -> Path:
        p_obj = Path(str(p))
        return p_obj if p_obj.is_absolute() else (interp.base_dir / p_obj)

    def _read(path: Any) -> str:
        target = _resolve(path)
        if not target.exists():
            raise KiddoRuntimeError(f"File not found: '{path}'.")
        return target.read_text(encoding="utf-8")

    def _read_lines(path: Any) -> list[str]:
        return _read(path).splitlines()

    def _write(path: Any, content: Any) -> None:
        target = _resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(format_value(content), encoding="utf-8")
        return None

    def _write_lines(path: Any, lines_list: Any) -> None:
        if not isinstance(lines_list, list):
            raise KiddoTypeError("'files.write_lines()' expects a List of lines.")
        _write(path, "\n".join(format_value(line) for line in lines_list) + "\n")
        return None

    def _append(path: Any, content: Any) -> None:
        target = _resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(format_value(content))
        return None

    def _exists(path: Any) -> bool:
        return _resolve(path).exists()

    def _is_file(path: Any) -> bool:
        return _resolve(path).is_file()

    def _is_dir(path: Any) -> bool:
        return _resolve(path).is_dir()

    def _size(path: Any) -> int:
        target = _resolve(path)
        if not target.exists():
            raise KiddoRuntimeError(f"Path not found: '{path}'.")
        return target.stat().st_size

    def _make_dir(path: Any) -> None:
        _resolve(path).mkdir(parents=True, exist_ok=True)
        return None

    def _copy(src: Any, dst: Any) -> None:
        s, d = _resolve(src), _resolve(dst)
        if not s.exists():
            raise KiddoRuntimeError(f"Source file not found: '{src}'.")
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(s, d)
        return None

    def _move(src: Any, dst: Any) -> None:
        s, d = _resolve(src), _resolve(dst)
        if not s.exists():
            raise KiddoRuntimeError(f"Source path not found: '{src}'.")
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(s), str(d))
        return None

    def _delete(path: Any) -> bool:
        target = _resolve(path)
        if target.is_file():
            target.unlink()
            return True
        if target.is_dir():
            shutil.rmtree(target)
            return True
        return False

    def _list_dir(path: Any = ".") -> list[str]:
        target = _resolve(path)
        if not target.is_dir():
            raise KiddoRuntimeError(f"Directory not found: '{path}'.")
        return sorted(entry.name for entry in target.iterdir())

    def _read_json(path: Any) -> Any:
        raw = _read(path)
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise KiddoRuntimeError(f"Invalid JSON in '{path}': {exc.msg}") from exc

    def _write_json(path: Any, data: Any) -> None:
        try:
            serialized = json.dumps(data, indent=2, ensure_ascii=False)
        except TypeError as exc:
            raise KiddoTypeError(f"Value cannot be converted to JSON: {exc}") from exc
        _write(path, serialized + "\n")
        return None

    def _read_csv(path: Any) -> list[dict[str, Any]]:
        target = _resolve(path)
        if not target.exists():
            raise KiddoRuntimeError(f"CSV file not found: '{path}'.")
        with target.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            rows: list[dict[str, Any]] = []
            for row in reader:
                rows.append({k: parse_smart_input(v) if v is not None else None for k, v in row.items() if k is not None})
            return rows

    def _write_csv(path: Any, rows: Any) -> None:
        if not isinstance(rows, list):
            raise KiddoTypeError("'files.write_csv()' expects a List of Maps.")
        target = _resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not rows:
            target.write_text("", encoding="utf-8")
            return None
        if not isinstance(rows[0], dict):
            raise KiddoTypeError("'files.write_csv()' rows must be Maps (e.g., [{\"name\": \"Alex\", \"score\": 95}]).")
        headers = list(rows[0].keys())
        with target.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=headers)
            writer.writeheader()
            for r in rows:
                writer.writerow({k: format_value(r.get(k, "")) for k in headers})
        return None

    _wrap(ex, "read", _read)
    _wrap(ex, "read_lines", _read_lines)
    _wrap(ex, "write", _write)
    _wrap(ex, "write_lines", _write_lines)
    _wrap(ex, "append", _append)
    _wrap(ex, "exists", _exists)
    _wrap(ex, "is_file", _is_file)
    _wrap(ex, "is_dir", _is_dir)
    _wrap(ex, "size", _size)
    _wrap(ex, "make_dir", _make_dir)
    _wrap(ex, "copy", _copy)
    _wrap(ex, "move", _move)
    _wrap(ex, "delete", _delete)
    _wrap(ex, "list_dir", _list_dir)
    _wrap(ex, "read_json", _read_json)
    _wrap(ex, "write_json", _write_json)
    _wrap(ex, "read_csv", _read_csv)
    _wrap(ex, "write_csv", _write_csv)
    return KiddoModule("files", ex)


# ============================================================================
# 3. `use json`
# ============================================================================

def _build_json(_interp: "Interpreter") -> KiddoModule:
    ex: dict[str, Any] = {}

    def _parse(text: Any) -> Any:
        if not isinstance(text, str):
            raise KiddoTypeError("'json.parse()' expects JSON Text.")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise KiddoRuntimeError(f"Invalid JSON: {exc.msg}") from exc

    def _stringify(val: Any, indent: Any = 2) -> str:
        ind = int(indent) if is_number(indent) else None
        try:
            return json.dumps(val, indent=ind, ensure_ascii=False)
        except TypeError as exc:
            raise KiddoTypeError(f"Value cannot be serialized to JSON: {exc}") from exc

    _wrap(ex, "parse", _parse)
    _wrap(ex, "stringify", _stringify)
    return KiddoModule("json", ex)


# ============================================================================
# 4. `use time`
# ============================================================================

def _build_time(_interp: "Interpreter") -> KiddoModule:
    ex: dict[str, Any] = {}

    def _wait(seconds: Any) -> None:
        if not is_number(seconds) or seconds < 0:
            raise KiddoTypeError("'time.wait(seconds)' expects a non-negative Number.")
        _time.sleep(float(seconds))
        return None

    _wrap(ex, "wait", _wait)
    _wrap(ex, "now", lambda: datetime.datetime.now().isoformat(timespec="seconds"))
    _wrap(ex, "unix", lambda: normalize_number(_time.time()))
    _wrap(ex, "clock", lambda: _time.perf_counter())
    return KiddoModule("time", ex)


# ============================================================================
# 5. `use web` (HTTP Client + 4-Line Web Server)
# ============================================================================

def _build_web(interp: "Interpreter") -> KiddoModule:
    ex: dict[str, Any] = {}
    routes: dict[str, Any] = {}

    def _decode_response(body_bytes: bytes, content_type: str) -> Any:
        text = body_bytes.decode("utf-8", errors="replace")
        if "application/json" in content_type.lower():
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return text
        stripped = text.strip()
        if stripped.startswith(("{", "[")):
            try:
                return json.loads(stripped)
            except json.JSONDecodeError:
                pass
        return text

    def _get(url: Any, headers: Any = None) -> Any:
        hdrs = dict(headers) if isinstance(headers, dict) else {}
        hdrs.setdefault("User-Agent", "KIDDO-Lang/1.0")
        req = urllib.request.Request(str(url), headers=hdrs, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                ctype = resp.headers.get("Content-Type", "")
                return _decode_response(resp.read(), ctype)
        except urllib.error.URLError as exc:
            raise KiddoRuntimeError(f"Web GET request failed: {exc}") from exc

    def _post(url: Any, data: Any = None, headers: Any = None) -> Any:
        hdrs = dict(headers) if isinstance(headers, dict) else {}
        hdrs.setdefault("User-Agent", "KIDDO-Lang/1.0")
        if isinstance(data, (dict, list)):
            payload = json.dumps(data).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        elif data is None:
            payload = b""
        else:
            payload = format_value(data).encode("utf-8")
            hdrs.setdefault("Content-Type", "text/plain; charset=utf-8")
        req = urllib.request.Request(str(url), data=payload, headers=hdrs, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                ctype = resp.headers.get("Content-Type", "")
                return _decode_response(resp.read(), ctype)
        except urllib.error.URLError as exc:
            raise KiddoRuntimeError(f"Web POST request failed: {exc}") from exc

    def _route(path: Any, handler: Any) -> None:
        routes[str(path)] = handler
        return None

    def _serve(rt: "Interpreter", span: SourceSpan, port: Any = 8000) -> None:
        p = int(port)

        class KiddoHTTPHandler(BaseHTTPRequestHandler):
            def _handle_all(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                handler = routes.get(parsed.path)
                if handler is None:
                    self.send_response(404)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(f"404 Not Found: {parsed.path}".encode("utf-8"))
                    return

                length = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(length).decode("utf-8", errors="replace") if length > 0 else ""
                query_map = {k: v[0] if len(v) == 1 else v for k, v in urllib.parse.parse_qs(parsed.query).items()}
                req_obj = {
                    "method": self.command,
                    "path": parsed.path,
                    "query": query_map,
                    "body": raw_body,
                }
                result = rt.call_value(handler, [req_obj], {}, span)
                self.send_response(200)
                if isinstance(result, (dict, list)):
                    out_bytes = json.dumps(result).encode("utf-8")
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                else:
                    out_bytes = format_value(result).encode("utf-8")
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(out_bytes)

            def do_GET(self) -> None:
                self._handle_all()

            def do_POST(self) -> None:
                self._handle_all()

            def log_message(self, fmt: str, *args: Any) -> None:
                rt.output_fn(f"[web] {fmt % args}")

        server = HTTPServer(("127.0.0.1", p), KiddoHTTPHandler)
        rt.output_fn(f"KIDDO Web Server running at http://127.0.0.1:{p} (Press Ctrl+C to stop)")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            rt.output_fn("\nKIDDO Web Server stopped.")
        finally:
            server.server_close()

    _wrap(ex, "get", _get)
    _wrap(ex, "post", _post)
    _wrap(ex, "route", _route)
    _wrap(ex, "serve", _serve, needs_interp=True)
    return KiddoModule("web", ex)


# ============================================================================
# 6. `use system`
# ============================================================================

def _build_system(_interp: "Interpreter") -> KiddoModule:
    ex: dict[str, Any] = {
        "args": list(sys.argv[2:]) if len(sys.argv) > 2 else [],
        "platform": sys.platform,
    }

    def _env(key: Any, default: Any = None) -> Any:
        return os.environ.get(str(key), default)

    def _run(cmd: Any) -> dict[str, Any]:
        completed = subprocess.run(
            str(cmd),
            shell=True,
            capture_output=True,
            text=True,
        )
        return {
            "code": completed.returncode,
            "output": (completed.stdout + completed.stderr).rstrip("\r\n"),
        }

    def _exit(code: Any = 0) -> None:
        sys.exit(int(code))

    _wrap(ex, "env", _env)
    _wrap(ex, "run", _run)
    _wrap(ex, "exit", _exit)
    return KiddoModule("system", ex)


# ============================================================================
# 7. `use turtle`
# ============================================================================

def _build_turtle(_interp: "Interpreter") -> KiddoModule:
    ex: dict[str, Any] = {}
    state: dict[str, Any] = {"t": None}

    def _t() -> Any:
        if state["t"] is None:
            import turtle as _py_turtle
            state["mod"] = _py_turtle
            state["t"] = _py_turtle.Turtle()
        return state["t"]

    _wrap(ex, "forward", lambda px: _t().forward(float(px)))
    _wrap(ex, "back", lambda px: _t().backward(float(px)))
    _wrap(ex, "left", lambda deg: _t().left(float(deg)))
    _wrap(ex, "right", lambda deg: _t().right(float(deg)))
    _wrap(ex, "color", lambda c: _t().color(str(c)))
    _wrap(ex, "speed", lambda s: _t().speed(int(s)))
    _wrap(ex, "pen_up", lambda: _t().penup())
    _wrap(ex, "pen_down", lambda: _t().pendown())
    _wrap(ex, "circle", lambda r: _t().circle(float(r)))
    _wrap(ex, "clear", lambda: _t().clear())
    _wrap(ex, "done", lambda: state["mod"].done() if state.get("mod") else None)
    return KiddoModule("turtle", ex)


# ============================================================================
# 8. `use game`
# ============================================================================

def _build_game(_interp: "Interpreter") -> KiddoModule:
    ex: dict[str, Any] = {}
    state: dict[str, Any] = {
        "root": None,
        "canvas": None,
        "open": False,
        "keys": set(),
        "mouse": [0, 0],
    }

    def _window(width: Any = 800, height: Any = 600, title: Any = "KIDDO Game") -> None:
        import tkinter as tk

        root = tk.Tk()
        root.title(str(title))
        root.resizable(False, False)
        canvas = tk.Canvas(root, width=int(width), height=int(height), bg="black", highlightthickness=0)
        canvas.pack()

        state["root"] = root
        state["canvas"] = canvas
        state["open"] = True

        def _on_close() -> None:
            state["open"] = False
            root.destroy()

        root.protocol("WM_DELETE_WINDOW", _on_close)
        root.bind("<KeyPress>", lambda e: state["keys"].add(e.keysym.lower()))
        root.bind("<KeyRelease>", lambda e: state["keys"].discard(e.keysym.lower()))
        canvas.bind("<Motion>", lambda e: state.__setitem__("mouse", [e.x, e.y]))

    def _require_canvas() -> Any:
        if state["canvas"] is None:
            raise KiddoRuntimeError("Call 'game.window(width, height, title)' before drawing.")
        return state["canvas"]

    def _clear(color: Any = "black") -> None:
        if not state["open"]:
            return
        c = _require_canvas()
        c.delete("all")
        c.configure(bg=str(color))

    def _rect(x: Any, y: Any, w: Any, h: Any, color: Any = "white") -> None:
        if not state["open"]:
            return
        _require_canvas().create_rectangle(float(x), float(y), float(x) + float(w), float(y) + float(h), fill=str(color), outline="")

    def _circle(x: Any, y: Any, r: Any, color: Any = "white") -> None:
        if not state["open"]:
            return
        fx, fy, fr = float(x), float(y), float(r)
        _require_canvas().create_oval(fx - fr, fy - fr, fx + fr, fy + fr, fill=str(color), outline="")

    def _draw_text(msg: Any, x: Any, y: Any, size: Any = 18, color: Any = "white") -> None:
        if not state["open"]:
            return
        _require_canvas().create_text(float(x), float(y), text=format_value(msg), fill=str(color), font=("Segoe UI", int(size), "bold"))

    def _present(fps: Any = 60) -> None:
        if not state["open"] or state["root"] is None:
            return
        state["root"].update_idletasks()
        state["root"].update()
        if fps and float(fps) > 0:
            _time.sleep(1.0 / float(fps))

    _wrap(ex, "window", _window)
    _wrap(ex, "open", lambda: bool(state["open"]))
    _wrap(ex, "clear", _clear)
    _wrap(ex, "rect", _rect)
    _wrap(ex, "circle", _circle)
    _wrap(ex, "draw_text", _draw_text)
    _wrap(ex, "key_down", lambda k: str(k).lower() in state["keys"])
    _wrap(ex, "mouse_pos", lambda: list(state["mouse"]))
    _wrap(ex, "present", _present)
    return KiddoModule("game", ex)

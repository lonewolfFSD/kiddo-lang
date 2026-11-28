"""
Local Multi-Threaded IDE Backend Server for KIDDO Studio (`kiddo/ide/server.py`).

Powers the Chromium-rendered KIDDO Studio desktop window (`msedge --app=...`) with
workspace file I/O, live syntax linting, context-aware autocomplete, non-blocking Run/VM
execution, instant Stop interrupts, interactive `ask()` prompts, visual step debugging,
bytecode/IR/ASM inspection, standalone `.exe` builds, and VS Code-style Package Management.
"""

from __future__ import annotations

import json
import mimetypes
import queue
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

from kiddo import __version__
from kiddo.compiler.bytecode import disassemble
from kiddo.compiler.codegen import compile_source
from kiddo.compiler.ir import format_ir
from kiddo.compiler.native_explorer import emit_c99, emit_x86_64_asm
from kiddo.compiler.packager import build_standalone
from kiddo.devtools.pkg import PackageManager
from kiddo.devtools.registry_packages import OFFICIAL_PACKAGES
from kiddo.devtools.terminal import KiddoTerminal
from kiddo.errors import KiddoError
from kiddo.ide.editor import check_live_syntax, compute_autocomplete_items
from kiddo.ide.runner import DebugSnapshot, IDEEvent, IDERunner

IGNORED_DIRS = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache", ".vscode", "node_modules"}
STATIC_DIR = Path(__file__).resolve().parent / "web"


class StudioState:
    """Shared server state for a KIDDO Studio desktop session."""

    def __init__(self, workspace_dir: Path, initial_file: Optional[Path] = None) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.initial_file = initial_file.resolve() if (initial_file and initial_file.is_file()) else None
        self.runner = IDERunner()
        self._term_buf: list[str] = []
        self.terminal = KiddoTerminal(
            cwd=self.workspace_dir,
            output_fn=self._term_buf.append,
            color=False,
        )
        self._lock = threading.Lock()
        self._state_lock = threading.Lock()
        self.client_connected: bool = False
        self.last_heartbeat: float = time.monotonic()
        self.active_requests: int = 0
        self.shutdown_event = threading.Event()
        self._activity_seq: int = 0

    def note_request_start(self, is_close_beacon: bool = False) -> None:
        with self._state_lock:
            if not is_close_beacon:
                self.client_connected = True
                self.last_heartbeat = time.monotonic()
                self._activity_seq += 1
                self.active_requests += 1

    def note_request_end(self, is_close_beacon: bool = False) -> None:
        with self._state_lock:
            if not is_close_beacon:
                self.active_requests = max(0, self.active_requests - 1)
                self.last_heartbeat = time.monotonic()

    def schedule_graceful_close(self, delay: float = 1.5) -> None:
        with self._state_lock:
            seq_snapshot = self._activity_seq

        def _verify_window_closed() -> None:
            time.sleep(delay)
            with self._state_lock:
                if self._activity_seq == seq_snapshot and self.active_requests == 0:
                    self.shutdown_event.set()

        threading.Thread(target=_verify_window_closed, daemon=True).start()

    def build_tree(self, directory: Optional[Path] = None, depth: int = 0) -> list[dict[str, Any]]:
        target = directory or self.workspace_dir
        if depth > 5 or not target.is_dir():
            return []
        nodes: list[dict[str, Any]] = []
        try:
            entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return []

        for entry in entries:
            if entry.name in IGNORED_DIRS or entry.name.startswith("."):
                continue
            if entry.is_dir():
                nodes.append(
                    {
                        "name": entry.name,
                        "path": str(entry.resolve()),
                        "type": "dir",
                        "open": depth == 0 and entry.name == "examples",
                        "children": self.build_tree(entry, depth + 1),
                    }
                )
            else:
                nodes.append(
                    {
                        "name": entry.name,
                        "path": str(entry.resolve()),
                        "ext": entry.suffix.lower(),
                        "type": "file",
                    }
                )
        return nodes

    def drain_events(self, wait_seconds: float = 0.25) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        try:
            first = self.runner.events.get(timeout=wait_seconds)
            out.append(self._serialize_event(first))
        except queue.Empty:
            return out

        while True:
            try:
                ev = self.runner.events.get_nowait()
                out.append(self._serialize_event(ev))
            except queue.Empty:
                break
        return out

    @staticmethod
    def _serialize_event(ev: IDEEvent) -> dict[str, Any]:
        if ev.kind == "paused" and isinstance(ev.payload, DebugSnapshot):
            snap: DebugSnapshot = ev.payload
            return {
                "kind": "paused",
                "filename": snap.filename,
                "line": snap.line,
                "function": snap.function_name,
                "variables": [{"name": n, "value": v, "type": t} for n, v, t in snap.variables],
                "call_stack": snap.call_stack,
            }
        if ev.kind == "runtime_error":
            err, report = ev.payload
            return {
                "kind": "runtime_error",
                "report": report,
                "error_kind": err.kind,
                "message": err.message,
                "line": err.span.line if err.span else None,
                "col": err.span.col if err.span else 1,
                "length": err.span.length if err.span else 1,
                "hint": err.hint,
            }
        return {"kind": ev.kind, "payload": ev.payload}

    def run_terminal_line(self, cmd: str) -> str:
        with self._lock:
            self._term_buf.clear()
            stripped = cmd.strip()
            if stripped.startswith(":"):
                self.terminal._handle_meta_command(stripped)
            else:
                self.terminal._eval_snippet(stripped)
            return "\n".join(self._term_buf)


def create_studio_server(
    workspace_dir: Path,
    initial_file: Optional[Path] = None,
    port: int = 0,
) -> tuple[ThreadingHTTPServer, StudioState, str]:
    state = StudioState(workspace_dir=workspace_dir, initial_file=initial_file)

    class StudioRequestHandler(BaseHTTPRequestHandler):
        def log_message(self, _format: str, *_args: Any) -> None:
            # Keep IDE server silent on stdout
            return

        def _send_json(self, payload: Any, status: int = 200) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}

        def _serve_static(self, rel_name: str) -> None:
            target = (STATIC_DIR / rel_name).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
                self.send_error(404, "Asset not found")
                return
            ctype, _ = mimetypes.guess_type(str(target))
            data = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", f"{ctype or 'application/octet-stream'}; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            state.note_request_start()
            try:
                self._do_GET_inner()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            finally:
                state.note_request_end()

        def _do_GET_inner(self) -> None:
            parsed = urlparse(self.path)
            route = parsed.path
            qs = parse_qs(parsed.query)

            if route == "/api/ping":
                self._send_json({"ok": True})
                return

            if route in ("/", "/index.html"):
                self._serve_static("index.html")
                return
            if route.startswith("/static/"):
                self._serve_static(route[len("/static/") :])
                return

            if route == "/api/workspace":
                init_path: Optional[Path] = state.initial_file
                if init_path is None:
                    for cand in (
                        state.workspace_dir / "examples" / "phase3_showcase.kid",
                        state.workspace_dir / "examples" / "factorial.kid",
                        state.workspace_dir / "main.kid",
                    ):
                        if cand.is_file():
                            init_path = cand.resolve()
                            break

                init_obj = None
                if init_path and init_path.is_file():
                    init_obj = {
                        "name": init_path.name,
                        "path": str(init_path),
                        "content": init_path.read_text(encoding="utf-8", errors="replace"),
                    }

                self._send_json(
                    {
                        "workspace": str(state.workspace_dir),
                        "workspace_name": state.workspace_dir.name or str(state.workspace_dir),
                        "version": __version__,
                        "tree": state.build_tree(),
                        "initial_file": init_obj,
                    }
                )
                return

            if route == "/api/file":
                raw_path = (qs.get("path") or [""])[0]
                p = Path(raw_path)
                if not p.is_file():
                    self._send_json({"ok": False, "error": f"File not found: {raw_path}"}, status=404)
                    return
                try:
                    content = p.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    content = f"# Binary file ({p.stat().st_size} bytes) — cannot display as UTF-8 text."
                self._send_json({"ok": True, "name": p.name, "path": str(p.resolve()), "content": content})
                return

            if route == "/api/poll":
                wait = float((qs.get("wait") or ["0.2"])[0])
                events = state.drain_events(wait_seconds=min(0.5, max(0.0, wait)))
                self._send_json(
                    {
                        "running": state.runner.is_running,
                        "paused": state.runner.is_paused,
                        "events": events,
                    }
                )
                return

            if route == "/api/packages":
                pm = PackageManager(project_dir=state.workspace_dir, out_fn=lambda _m: None)
                installed = {item["name"] for item in pm.list_installed()}
                catalog = []
                for pkg in OFFICIAL_PACKAGES.values():
                    catalog.append(
                        {
                            "name": pkg.name,
                            "version": pkg.version,
                            "description": pkg.description,
                            "installed": pkg.name in installed,
                        }
                    )
                self._send_json({"packages": catalog})
                return

            self.send_error(404, "Unknown route")

        def do_POST(self) -> None:
            is_close = urlparse(self.path).path == "/api/window-closed"
            state.note_request_start(is_close_beacon=is_close)
            try:
                self._do_POST_inner()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            finally:
                state.note_request_end(is_close_beacon=is_close)

        def _do_POST_inner(self) -> None:
            route = urlparse(self.path).path
            body = self._read_json_body()

            if route == "/api/window-closed":
                state.schedule_graceful_close(delay=1.5)
                self._send_json({"ok": True})
                return

            if route == "/api/lint":
                src = str(body.get("source", ""))
                fname = str(body.get("filename", "untitled.kid"))
                err = check_live_syntax(src, fname)
                if err is None:
                    self._send_json({"ok": True})
                else:
                    self._send_json(
                        {
                            "ok": False,
                            "kind": err.kind,
                            "message": err.message,
                            "line": err.span.line if err.span else 1,
                            "col": err.span.col if err.span else 1,
                            "length": err.span.length if err.span else 1,
                            "hint": err.hint or "",
                        }
                    )
                return

            if route == "/api/format":
                from kiddo.devtools.formatter import format_kiddo_source
                src = str(body.get("source", ""))
                fname = str(body.get("filename", "untitled.kid"))
                try:
                    formatted = format_kiddo_source(src, fname)
                    self._send_json({"ok": True, "formatted": formatted})
                except KiddoError as err:
                    self._send_json({"ok": False, "error": err.message})
                return

            if route == "/api/autocomplete":
                src = str(body.get("source", ""))
                prefix = str(body.get("line_prefix", ""))
                items = compute_autocomplete_items(src, prefix)
                self._send_json({"items": [{"label": w, "kind": k} for w, k in items]})
                return

            if route == "/api/file/save":
                raw_path = body.get("path")
                rel_name = body.get("name")
                content = str(body.get("content", ""))
                if raw_path:
                    target = Path(str(raw_path)).resolve()
                elif rel_name:
                    clean_name = str(rel_name).strip()
                    if not clean_name.endswith(".kid") and "." not in Path(clean_name).name:
                        clean_name += ".kid"
                    target = (state.workspace_dir / clean_name).resolve()
                else:
                    self._send_json({"ok": False, "error": "Missing file path."}, status=400)
                    return

                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
                self._send_json(
                    {
                        "ok": True,
                        "name": target.name,
                        "path": str(target),
                        "tree": state.build_tree(),
                    }
                )
                return

            if route == "/api/file/create":
                rel = str(body.get("rel_path", "")).strip()
                is_dir = bool(body.get("is_dir", False))
                if not rel:
                    self._send_json({"ok": False, "error": "Name cannot be empty."}, status=400)
                    return
                if not is_dir and "." not in Path(rel).name:
                    rel += ".kid"
                target = (state.workspace_dir / rel).resolve()
                if is_dir:
                    target.mkdir(parents=True, exist_ok=True)
                    self._send_json({"ok": True, "path": str(target), "tree": state.build_tree()})
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if not target.exists():
                        target.write_text(f"# {target.name}\n\nshow(\"Hello from {target.stem}!\")\n", encoding="utf-8")
                    self._send_json(
                        {
                            "ok": True,
                            "name": target.name,
                            "path": str(target),
                            "content": target.read_text(encoding="utf-8"),
                            "tree": state.build_tree(),
                        }
                    )
                return

            if route == "/api/file/delete":
                p = Path(str(body.get("path", "")))
                if p.is_file():
                    p.unlink()
                self._send_json({"ok": True, "tree": state.build_tree()})
                return

            if route == "/api/workspace/open":
                new_dir_str = str(body.get("path", "")).strip()
                p = Path(new_dir_str)
                if not p.is_dir():
                    self._send_json({"ok": False, "error": f"Folder not found: {new_dir_str}"}, status=400)
                    return
                state.workspace_dir = p.resolve()
                state.terminal.cwd = state.workspace_dir
                state.terminal.interp.base_dir = state.workspace_dir
                self._send_json(
                    {
                        "ok": True,
                        "workspace": str(state.workspace_dir),
                        "workspace_name": state.workspace_dir.name or str(state.workspace_dir),
                        "tree": state.build_tree(),
                    }
                )
                return

            if route == "/api/run":
                src = str(body.get("source", ""))
                raw_path = body.get("path")
                fname = str(raw_path if raw_path else body.get("filename", "untitled.kid"))
                base = Path(str(raw_path)).parent if raw_path else state.workspace_dir
                use_vm = bool(body.get("use_vm", False))
                debug = bool(body.get("debug", False))
                bps = {int(x) for x in body.get("breakpoints", [])}
                state.runner.start(
                    source=src,
                    filename=fname,
                    base_dir=base,
                    use_vm=use_vm,
                    debug_mode=debug,
                    breakpoints=bps,
                )
                self._send_json({"ok": True})
                return

            if route == "/api/stop":
                state.runner.stop()
                self._send_json({"ok": True})
                return

            if route == "/api/input":
                state.runner.submit_input(str(body.get("text", "")))
                self._send_json({"ok": True})
                return

            if route == "/api/debug/action":
                state.runner.debug_command(str(body.get("action", "step")))
                self._send_json({"ok": True})
                return

            if route == "/api/debug/breakpoints":
                bps = {int(x) for x in body.get("breakpoints", [])}
                state.runner.set_breakpoints(bps)
                self._send_json({"ok": True})
                return

            if route == "/api/debug/eval":
                expr = str(body.get("expr", ""))
                res = state.runner.evaluate_in_paused_scope(expr)
                self._send_json({"ok": True, "result": res})
                return

            if route == "/api/terminal":
                cmd = str(body.get("command", ""))
                output = state.run_terminal_line(cmd)
                self._send_json({"ok": True, "output": output, "tree": state.build_tree()})
                return

            if route == "/api/bytecode":
                src = str(body.get("source", ""))
                fname = str(body.get("filename", "untitled.kid"))
                try:
                    chunk, ir_mod, stats = compile_source(src, fname, optimize=True)
                    self._send_json(
                        {
                            "ok": True,
                            "stats": f"Optimizer: {stats.total_changes} pass improvements (folded={stats.constants_folded}, branches={stats.branches_simplified}, peepholes={stats.peepholes_applied})",
                            "bytecode": disassemble(chunk),
                            "ir": format_ir(ir_mod),
                            "asm": emit_x86_64_asm(src, fname),
                            "c99": emit_c99(src, fname),
                        }
                    )
                except KiddoError as err:
                    self._send_json({"ok": False, "error": err.format_report(src, color=False)})
                return

            if route == "/api/build":
                raw_path = str(body.get("path", "")).strip()
                if not raw_path or not Path(raw_path).is_file():
                    self._send_json({"ok": False, "error": "Save the .kid file first before building an .exe."}, status=400)
                    return
                try:
                    arts = build_standalone(Path(raw_path), optimize=True)
                    self._send_json(
                        {
                            "ok": True,
                            "kidc": str(arts.kidc_path),
                            "pyz": str(arts.pyz_path),
                            "exe": str(arts.exe_path) if arts.exe_path else None,
                            "tree": state.build_tree(),
                        }
                    )
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
                return

            if route == "/api/packages/install":
                pkg_name = str(body.get("name", "")).strip()
                logs: list[str] = []
                pm = PackageManager(project_dir=state.workspace_dir, out_fn=logs.append)
                try:
                    pm.install(pkg_name)
                    self._send_json({"ok": True, "log": "\n".join(logs), "tree": state.build_tree()})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                return

            if route == "/api/packages/remove":
                pkg_name = str(body.get("name", "")).strip()
                logs = []
                pm = PackageManager(project_dir=state.workspace_dir, out_fn=logs.append)
                pm.remove(pkg_name)
                self._send_json({"ok": True, "log": "\n".join(logs), "tree": state.build_tree()})
                return

            self.send_error(404, "Unknown POST route")

    server = ThreadingHTTPServer(("127.0.0.1", port), StudioRequestHandler)
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}"
    return server, state, url

"""Interactive Source-Level Step Debugger for KIDDO (`kiddo debug <file.kid>` & `breakpoint()`)."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional

from kiddo import ast_nodes as ast
from kiddo.devtools.highlighter import (
    BOLD,
    FG_ACTIVE,
    FG_GUTTER,
    FG_HINT,
    RESET,
    highlight_kiddo,
    supports_color,
)
from kiddo.errors import KiddoError
from kiddo.parser import Parser
from kiddo.runtime import KiddoBuiltin, KiddoType, format_value, kiddo_type_name

if TYPE_CHECKING:
    from kiddo.environment import Environment
    from kiddo.interpreter import Interpreter

DEBUGGER_HELP = """KIDDO Interactive Debugger Commands:
  s / step           Step INTO the next statement (enters function calls)
  n / next           Step OVER to the next line in the current function
  o / out            Step OUT until the current function returns
  c / continue       Continue running until the next breakpoint
  b <line>           Set a breakpoint at <line> (or 'b file.kid:12')
  clear <line|all>   Remove a breakpoint at <line> or clear all breakpoints
  p <expr>           Evaluate & print any KIDDO expression in current scope
  vars               Inspect all local/closure variables, 'current', and 'me'
  watch <expr>       Automatically display <expr> every time execution pauses
  unwatch <expr>     Remove a watched expression
  l / list           Show surrounding syntax-highlighted source lines
  where / bt         Show the active KIDDO call stack
  h / help           Show this debugger help
  q / quit           Stop debugging and exit"""


class KiddoDebuggerQuit(Exception):
    """Raised when the user quits the interactive debugger session."""


class KiddoDebugger:
    """Source-level interactive debugger supporting breakpoints, step/next/out, watches, and eval."""

    def __init__(
        self,
        interp: "Interpreter",
        cmd_input: Optional[Callable[[str], str]] = None,
        cmd_output: Optional[Callable[[str], None]] = None,
        start_paused: bool = True,
        color: Optional[bool] = None,
    ) -> None:
        self.interp = interp
        self.cmd_input: Callable[[str], str] = cmd_input if cmd_input is not None else input
        self.cmd_output: Callable[[str], None] = cmd_output if cmd_output is not None else print
        self.use_color = supports_color() if color is None else color

        self.mode: str = "step" if start_paused else "continue"
        self.target_depth: int = 0
        self.breakpoints: dict[str, set[int]] = {}  # normalized_filename -> set of lines
        self.watches: list[str] = []
        self._last_paused_loc: Optional[tuple[str, int]] = None
        self._last_cmd: str = "s"

    @staticmethod
    def _norm_file(filename: str) -> str:
        try:
            p = Path(filename)
            if p.exists():
                return str(p.resolve()).lower()
        except OSError:
            pass
        return filename.lower()

    def attach(self) -> None:
        self.interp.debugger = self
        self.interp.debug_hook = self._on_statement

    def detach(self) -> None:
        if self.interp.debug_hook == self._on_statement:
            self.interp.debug_hook = None
        if getattr(self.interp, "debugger", None) is self:
            self.interp.debugger = None

    def add_breakpoint(self, filename: str, line: int) -> None:
        key = self._norm_file(filename)
        self.breakpoints.setdefault(key, set()).add(line)

    def remove_breakpoint(self, filename: str, line: int) -> bool:
        key = self._norm_file(filename)
        if key in self.breakpoints and line in self.breakpoints[key]:
            self.breakpoints[key].remove(line)
            return True
        return False

    def clear_all_breakpoints(self) -> None:
        self.breakpoints.clear()

    def request_pause(self) -> None:
        """Called by `pause()` / `breakpoint()` built-in inside `.kid` code."""
        self.mode = "step"
        self._last_paused_loc = None

    def _should_pause(self, stmt: ast.Stmt) -> bool:
        fname = self._norm_file(stmt.span.filename)
        line = stmt.span.line
        cur_depth = len(self.interp._call_stack)

        # Check active breakpoint first
        if line in self.breakpoints.get(fname, set()):
            if self._last_paused_loc != (fname, line):
                return True

        if self.mode == "step":
            return self._last_paused_loc != (fname, line)
        if self.mode == "next":
            return cur_depth <= self.target_depth and self._last_paused_loc != (fname, line)
        if self.mode == "out":
            return cur_depth < self.target_depth
        return False

    def _on_statement(self, stmt: ast.Stmt, env: "Environment", interp: "Interpreter") -> None:
        if not self._should_pause(stmt):
            return

        fname_norm = self._norm_file(stmt.span.filename)
        line = stmt.span.line
        self._last_paused_loc = (fname_norm, line)

        self._render_pause_banner(stmt, env)
        self._command_loop(stmt, env)

    def _render_pause_banner(self, stmt: ast.Stmt, env: "Environment") -> None:
        fn_name = self.interp._call_stack[-1].function_name if self.interp._call_stack else "<module>"
        header = f"\n[PAUSED] {stmt.span.filename}:{stmt.span.line} in {fn_name}"
        if self.use_color:
            self.cmd_output(f"{FG_ACTIVE}{BOLD}{header}{RESET}")
        else:
            self.cmd_output(header)

        self._show_source_window(stmt.span.filename, stmt.span.line, radius=2)

        # Evaluate active watches
        for w_expr in self.watches:
            val_str = self._eval_watch_safe(w_expr, env)
            tag = f"{FG_HINT}  watch{RESET}" if self.use_color else "  watch"
            self.cmd_output(f"{tag} {w_expr} = {val_str}")

    def _show_source_window(self, filename: str, active_line: int, radius: int = 4) -> None:
        src = self.interp.sources.get(filename)
        if src is None and Path(filename).exists():
            src = Path(filename).read_text(encoding="utf-8")
            self.interp.sources[filename] = src
        if src is None:
            return

        all_lines = src.splitlines()
        start = max(1, active_line - radius)
        end = min(len(all_lines), active_line + radius)
        excerpt = "\n".join(all_lines[start - 1 : end])
        bps = self.breakpoints.get(self._norm_file(filename), set())

        rendered = highlight_kiddo(
            excerpt,
            color=self.use_color,
            line_numbers=True,
            start_line=start,
            active_line=active_line,
            breakpoints=bps,
        )
        self.cmd_output(rendered)

    def _eval_watch_safe(self, expr_src: str, env: "Environment") -> str:
        try:
            expr_node = Parser.from_source(expr_src, "<debugger>").parse_expression()
            val = self.interp._eval(expr_node, env)
            return f"{format_value(val, quote_strings=True)} ({kiddo_type_name(val)})"
        except Exception as exc:
            return f"<unavailable: {exc}>"

    def _command_loop(self, stmt: ast.Stmt, env: "Environment") -> None:
        prompt = f"{FG_GUTTER}(kiddo-db){RESET} " if self.use_color else "(kiddo-db) "
        while True:
            try:
                raw = self.cmd_input(prompt).strip()
            except (EOFError, KeyboardInterrupt) as exc:
                raise KiddoDebuggerQuit() from exc

            if not raw:
                raw = self._last_cmd

            parts = raw.split(" ", 1)
            cmd = parts[0].lower()
            arg = parts[1].strip() if len(parts) > 1 else ""

            if cmd in ("s", "step"):
                self.mode = "step"
                self._last_cmd = "s"
                return

            if cmd in ("n", "next"):
                self.mode = "next"
                self.target_depth = len(self.interp._call_stack)
                self._last_cmd = "n"
                return

            if cmd in ("o", "out"):
                self.mode = "out"
                self.target_depth = len(self.interp._call_stack)
                self._last_cmd = "o"
                return

            if cmd in ("c", "cont", "continue"):
                self.mode = "continue"
                self._last_cmd = "c"
                return

            if cmd in ("q", "quit", "exit"):
                raise KiddoDebuggerQuit()

            if cmd in ("h", "help", "?"):
                self.cmd_output(DEBUGGER_HELP)
                continue

            if cmd in ("l", "list"):
                self._show_source_window(stmt.span.filename, stmt.span.line, radius=5)
                continue

            if cmd in ("b", "break"):
                if not arg:
                    # List existing breakpoints
                    total_bps = sum(len(v) for v in self.breakpoints.values())
                    if total_bps == 0:
                        self.cmd_output("  (No breakpoints set)")
                    else:
                        for f_key, lines_set in self.breakpoints.items():
                            for ln in sorted(lines_set):
                                self.cmd_output(f"  ● {f_key}:{ln}")
                    continue
                target_file = stmt.span.filename
                line_part = arg
                if ":" in arg:
                    target_file, line_part = arg.rsplit(":", 1)
                try:
                    bp_line = int(line_part)
                    self.add_breakpoint(target_file, bp_line)
                    self.cmd_output(f"  Breakpoint ● set at {target_file}:{bp_line}")
                except ValueError:
                    self.cmd_output("  Usage: b <line>  or  b <file.kid>:<line>")
                continue

            if cmd == "clear":
                if arg.lower() == "all":
                    self.clear_all_breakpoints()
                    self.cmd_output("  Cleared all breakpoints.")
                else:
                    try:
                        ln = int(arg)
                        if self.remove_breakpoint(stmt.span.filename, ln):
                            self.cmd_output(f"  Removed breakpoint at line {ln}.")
                        else:
                            self.cmd_output(f"  No breakpoint found at line {ln}.")
                    except ValueError:
                        self.cmd_output("  Usage: clear <line>  or  clear all")
                continue

            if cmd in ("vars", "locals"):
                self._print_scope_vars(env)
                continue

            if cmd in ("p", "print", "eval"):
                if not arg:
                    self.cmd_output("  Usage: p <expression>")
                    continue
                try:
                    expr_node = Parser.from_source(arg, "<debugger>").parse_expression()
                    val = self.interp._eval(expr_node, env)
                    self.cmd_output(f"  = {format_value(val, quote_strings=True)}  ({kiddo_type_name(val)})")
                except KiddoError as err:
                    self.cmd_output(f"  [{err.kind}] {err.message}")
                continue

            if cmd == "watch":
                if not arg:
                    self.cmd_output("  Usage: watch <expression>")
                    continue
                if arg not in self.watches:
                    self.watches.append(arg)
                self.cmd_output(f"  Watching: {arg} -> {self._eval_watch_safe(arg, env)}")
                continue

            if cmd == "unwatch":
                if arg in self.watches:
                    self.watches.remove(arg)
                    self.cmd_output(f"  Removed watch: {arg}")
                else:
                    self.cmd_output(f"  Watch not found: {arg}")
                continue

            if cmd in ("where", "bt", "stack"):
                self.cmd_output(f"  --> <active> ({stmt.span.filename}:{stmt.span.line})")
                for frame in reversed(self.interp._call_stack):
                    self.cmd_output(f"      called from {frame.function_name} ({frame.span.filename}:{frame.span.line})")
                continue

            self.cmd_output(f"  Unknown command '{cmd}'. Type 'help' for debugger commands.")

    def _print_scope_vars(self, env: "Environment") -> None:
        collected: dict[str, Any] = {}
        cur: Optional["Environment"] = env
        while cur is not None:
            for k, v in cur.values.items():
                if k not in collected and not isinstance(v, (KiddoBuiltin, KiddoType)):
                    collected[k] = v
            if cur.is_root:
                break
            cur = cur.parent

        if self.interp._current_stack:
            self.cmd_output(f"  current = {format_value(self.interp._current_stack[-1], quote_strings=True)}  (loop variable)")
        if self.interp._me_stack:
            self.cmd_output(f"  me = {format_value(self.interp._me_stack[-1], quote_strings=True)}")

        if not collected:
            self.cmd_output("  (No user variables defined yet)")
            return
        for name in sorted(collected.keys()):
            val = collected[name]
            self.cmd_output(f"  {name} = {format_value(val, quote_strings=True)}  ({kiddo_type_name(val)})")

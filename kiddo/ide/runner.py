"""
Thread-safe Background Execution & Visual Debugging Controller for KIDDO Studio IDE.

Allows `.kid` scripts (including `repeat forever:` loops and interactive `ask()` prompts)
to run, pause at breakpoints, step line-by-line, inspect variables, and be stopped
instantly from the IDE UI without ever freezing the main window thread.
"""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from kiddo import ast_nodes as ast
from kiddo.compiler.bytecode import OpCode
from kiddo.compiler.codegen import compile_source
from kiddo.compiler.vm import VMFrame, VirtualMachine
from kiddo.environment import Environment
from kiddo.errors import KiddoError, SourceSpan
from kiddo.interpreter import Interpreter
from kiddo.parser import Parser
from kiddo.runtime import KiddoBuiltin, KiddoType, format_value, kiddo_type_name


class ExecutionStopped(Exception):
    """Internal signal raised when the user clicks the Stop button in KIDDO Studio."""


@dataclass
class DebugSnapshot:
    filename: str
    line: int
    function_name: str
    variables: list[tuple[str, str, str]]  # [(name, formatted_val, type_name), ...]
    call_stack: list[str]


@dataclass
class IDEEvent:
    kind: str  # "stdout" | "stderr" | "ask" | "paused" | "resumed" | "finished" | "runtime_error"
    payload: Any = None


class InterruptibleVM(VirtualMachine):
    """VirtualMachine subclass that checks `stop_event` on loop back-edges & calls."""

    def __init__(self, stop_event: threading.Event, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._stop_event = stop_event
        self.stop_check = stop_event.is_set

    def _run_frame(self, frame: VMFrame) -> Any:
        if self._stop_event.is_set():
            raise ExecutionStopped()
        try:
            return super()._run_frame(frame)
        except RuntimeError as exc:
            if str(exc) == "__KIDDO_VM_STOPPED__":
                raise ExecutionStopped() from exc
            raise

    def call_value(self, callee: Any, pos_args: list[Any], kw_args: dict[str, Any], span: SourceSpan) -> Any:
        if self._stop_event.is_set():
            raise ExecutionStopped()
        return super().call_value(callee, pos_args, kw_args, span)


class IDERunner:
    """Manages background execution, Stop interrupts, `ask()` input, and GUI Step Debugging."""

    def __init__(self) -> None:
        self.events: "queue.Queue[IDEEvent]" = queue.Queue()
        self._stop_event = threading.Event()
        self._input_event = threading.Event()
        self._debug_resume_event = threading.Event()
        self._pending_input: str = ""

        self._worker: Optional[threading.Thread] = None
        self.is_running: bool = False
        self.is_paused: bool = False

        # Visual Debugger State
        self._debug_enabled: bool = False
        self._debug_action: str = "step"  # "step" | "next" | "out" | "continue"
        self._target_depth: int = 0
        self._breakpoints: set[int] = set()
        self._last_paused_line: Optional[int] = None
        self._paused_env: Optional[Environment] = None
        self._paused_interp: Optional[Interpreter] = None

    def set_breakpoints(self, lines: set[int]) -> None:
        self._breakpoints = set(lines)

    def start(
        self,
        source: str,
        filename: str,
        base_dir: Path,
        use_vm: bool = False,
        debug_mode: bool = False,
        breakpoints: Optional[set[int]] = None,
    ) -> None:
        if self.is_running:
            self.stop()
            if self._worker is not None:
                self._worker.join(timeout=1.0)

        # Drain stale events
        while not self.events.empty():
            try:
                self.events.get_nowait()
            except queue.Empty:
                break

        self._stop_event.clear()
        self._input_event.clear()
        self._debug_resume_event.clear()

        self.is_running = True
        self.is_paused = False
        self._debug_enabled = debug_mode
        self._breakpoints = set(breakpoints or set())
        self._debug_action = "continue" if (debug_mode and self._breakpoints) else "step"
        self._last_paused_line = None
        self._paused_env = None
        self._paused_interp = None

        self._worker = threading.Thread(
            target=self._thread_main,
            args=(source, filename, base_dir, use_vm, debug_mode),
            daemon=True,
        )
        self._worker.start()

    def stop(self) -> None:
        """Signal the running or paused script to terminate immediately."""
        self._stop_event.set()
        self._input_event.set()
        self._debug_resume_event.set()

    def submit_input(self, text: str) -> None:
        """Deliver user input typed in the IDE console to a waiting `ask()` call."""
        self._pending_input = text
        self._input_event.set()

    def debug_command(self, action: str) -> None:
        """Resume from a paused state with `step`, `next`, `out`, or `continue`."""
        if not self.is_paused:
            return
        self._debug_action = action
        if self._paused_interp is not None:
            self._target_depth = len(self._paused_interp._call_stack)
        self.is_paused = False
        self.events.put(IDEEvent("resumed"))
        self._debug_resume_event.set()

    def evaluate_in_paused_scope(self, expr_src: str) -> str:
        """Evaluate an arbitrary KIDDO expression while paused in the visual debugger."""
        if not self.is_paused or self._paused_interp is None or self._paused_env is None:
            return "<Not paused in debugger>"
        try:
            expr_node = Parser.from_source(expr_src, "<watch>").parse_expression()
            val = self._paused_interp._eval(expr_node, self._paused_env)
            return f"{format_value(val, quote_strings=True)} ({kiddo_type_name(val)})"
        except KiddoError as err:
            return f"[{err.kind}] {err.message}"
        except Exception as exc:
            return f"[Error] {exc}"

    # ========================================================================
    # Worker Thread Internals
    # ========================================================================

    def _emit_output(self, text: str) -> None:
        if self._stop_event.is_set():
            raise ExecutionStopped()
        self.events.put(IDEEvent("stdout", text))

    def _request_input(self, prompt: str) -> str:
        if self._stop_event.is_set():
            raise ExecutionStopped()
        self._input_event.clear()
        self.events.put(IDEEvent("ask", prompt))
        self._input_event.wait()
        if self._stop_event.is_set():
            raise ExecutionStopped()
        return self._pending_input

    def _statement_hook(self, stmt: ast.Stmt, env: Environment, interp: Interpreter) -> None:
        if self._stop_event.is_set():
            raise ExecutionStopped()

        if not self._debug_enabled:
            return

        line = stmt.span.line
        cur_depth = len(interp._call_stack)
        should_pause = False

        if line in self._breakpoints and self._last_paused_line != line:
            should_pause = True
        elif self._debug_action == "step" and self._last_paused_line != line:
            should_pause = True
        elif self._debug_action == "next" and cur_depth <= self._target_depth and self._last_paused_line != line:
            should_pause = True
        elif self._debug_action == "out" and cur_depth < self._target_depth:
            should_pause = True

        if not should_pause:
            return

        self._last_paused_line = line
        self._paused_env = env
        self._paused_interp = interp
        self.is_paused = True
        self._debug_resume_event.clear()

        snapshot = self._build_snapshot(stmt, env, interp)
        self.events.put(IDEEvent("paused", snapshot))

        self._debug_resume_event.wait()
        self.is_paused = False
        if self._stop_event.is_set():
            raise ExecutionStopped()

    @staticmethod
    def _build_snapshot(stmt: ast.Stmt, env: Environment, interp: Interpreter) -> DebugSnapshot:
        fn_name = interp._call_stack[-1].function_name if interp._call_stack else "<module>"
        vars_out: list[tuple[str, str, str]] = []

        if interp._current_stack:
            cv = interp._current_stack[-1]
            vars_out.append(("current", format_value(cv, quote_strings=True), kiddo_type_name(cv)))
        if interp._me_stack:
            mv = interp._me_stack[-1]
            vars_out.append(("me", format_value(mv, quote_strings=True), kiddo_type_name(mv)))

        seen: set[str] = set()
        cur: Optional[Environment] = env
        while cur is not None:
            for k in sorted(cur.values.keys()):
                v = cur.values[k]
                if k not in seen and not k.startswith("$") and not isinstance(v, (KiddoBuiltin, KiddoType)):
                    seen.add(k)
                    vars_out.append((k, format_value(v, quote_strings=True), kiddo_type_name(v)))
            cur = cur.parent

        stack_frames = [f"{fn_name} (line {stmt.span.line})"]
        for fr in reversed(interp._call_stack[:-1]):
            stack_frames.append(f"{fr.function_name} (line {fr.span.line})")
        if interp._call_stack:
            outer = interp._call_stack[0]
            stack_frames.append(f"<module> (line {outer.span.line})")

        return DebugSnapshot(
            filename=stmt.span.filename,
            line=stmt.span.line,
            function_name=fn_name,
            variables=vars_out,
            call_stack=stack_frames,
        )

    def _thread_main(
        self,
        source: str,
        filename: str,
        base_dir: Path,
        use_vm: bool,
        debug_mode: bool,
    ) -> None:
        t0 = time.perf_counter()
        engine: Optional[Interpreter] = None
        try:
            if use_vm and not debug_mode:
                vm = InterruptibleVM(
                    stop_event=self._stop_event,
                    output_fn=self._emit_output,
                    input_fn=self._request_input,
                    base_dir=base_dir,
                )
                engine = vm
                vm.sources[filename] = source
                chunk, _, _ = compile_source(source, filename=filename, optimize=True)
                # Inject periodic stop check on backward jumps in VM loop by running chunk
                vm.execute_chunk(chunk)
            else:
                interp = Interpreter(
                    output_fn=self._emit_output,
                    input_fn=self._request_input,
                    base_dir=base_dir,
                )
                engine = interp
                interp.debug_hook = self._statement_hook
                interp.run_source(source, filename=filename)

            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            mode_lbl = "Bytecode VM" if (use_vm and not debug_mode) else ("Debugger" if debug_mode else "Interpreter")
            self.events.put(IDEEvent("finished", f"[Finished in {elapsed_ms:.1f} ms — {mode_lbl}]"))
        except ExecutionStopped:
            self.events.put(IDEEvent("stderr", "\n[Execution stopped by user]"))
            self.events.put(IDEEvent("finished", "[Stopped]"))
        except KiddoError as err:
            sources_map = engine.sources if engine is not None else {filename: source}
            report = err.format_report(sources_map, color=False, context_lines=1)
            self.events.put(IDEEvent("runtime_error", (err, report)))
            self.events.put(IDEEvent("finished", f"[{err.kind}]"))
        except Exception as exc:
            self.events.put(IDEEvent("stderr", f"[Internal IDE Runner Error] {exc}"))
            self.events.put(IDEEvent("finished", "[Failed]"))
        finally:
            self.is_running = False
            self.is_paused = False

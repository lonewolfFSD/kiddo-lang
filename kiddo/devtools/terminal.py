"""Interactive KIDDO Developer Terminal & Enhanced REPL (`kiddo` / `kiddo terminal`)."""

from __future__ import annotations

import json
import os
import shlex
from pathlib import Path
from typing import Callable, Optional

from kiddo import __version__
from kiddo.ast_nodes import ExprStmt, format_ast
from kiddo.compiler.bytecode import disassemble
from kiddo.compiler.codegen import compile_source
from kiddo.compiler.ir import format_ir
from kiddo.compiler.packager import build_standalone
from kiddo.compiler.vm import VirtualMachine
from kiddo.devtools.debugger import KiddoDebugger, KiddoDebuggerQuit
from kiddo.devtools.highlighter import (
    BOLD,
    FG_ACTIVE,
    FG_GUTTER,
    FG_HINT,
    FG_KEYWORD,
    RESET,
    highlight_kiddo,
    supports_color,
)
from kiddo.devtools.pkg import MANIFEST_FILE, PackageManager
from kiddo.errors import KiddoError
from kiddo.interpreter import Interpreter
from kiddo.lexer import Lexer
from kiddo.parser import Parser
from kiddo.runtime import KiddoBuiltin, KiddoType, format_value, kiddo_type_name

TERMINAL_HELP = """KIDDO Developer Terminal & REPL Commands:
  Code Execution & Files:
    <kiddo code>         Evaluate KIDDO expressions, functions, loops, or blueprints live
    :run <file.kid>      Run a .kid or .kidc file
    :vm <file.kid>       Compile & execute <file.kid> on the Bytecode VM
    :load <file.kid>     Load definitions from <file.kid> into the current REPL session
    :cat <file.kid>      View <file.kid> with syntax highlighting & line numbers
    :save <out.kid>      Export your REPL session code history to a .kid file

  Debugger & Compiler Tools:
    :debug <file.kid>    Launch the interactive Step Debugger on <file.kid>
    :vars                Inspect all variables currently in memory
    :trace               Toggle live execution tracing ON / OFF
    :tokens <code>       Inspect Lexer tokens for <code>
    :ast <code>          Inspect Abstract Syntax Tree (AST) for <code>
    :ir <code>           Inspect optimized Linear IR for <code>
    :disasm <code>       Inspect compiled Bytecode instructions for <code>
    :build <file.kid>    Build standalone .exe / .pyz / .kidc from <file.kid>

  Packages & Workspace:
    :pkg <args...>       Run package manager (e.g. ':pkg search', ':pkg install algorithms')
    :ls [dir]            List files in directory (.kid files highlighted)
    :cd <dir>            Change working directory
    :pwd                 Show current working directory
    :history             Show executed REPL snippets
    :clear               Reset REPL memory
    :help                Show this command reference
    :quit                Exit KIDDO Terminal"""


class KiddoTerminal:
    """Unified interactive shell combining the KIDDO REPL, File Runner, Debugger, Compiler & Package Manager."""

    def __init__(
        self,
        cwd: Optional[Path] = None,
        trace: bool = False,
        input_fn: Optional[Callable[[str], str]] = None,
        output_fn: Optional[Callable[[str], None]] = None,
        color: Optional[bool] = None,
    ) -> None:
        self.cwd = (cwd or Path.cwd()).resolve()
        self.input_fn: Callable[[str], str] = input_fn if input_fn is not None else input
        self.output_fn: Callable[[str], None] = output_fn if output_fn is not None else print
        self.use_color = supports_color() if color is None else color

        self.interp = Interpreter(
            output_fn=self.output_fn,
            input_fn=self.input_fn,
            trace=trace,
            base_dir=self.cwd,
        )
        self.history: list[str] = []
        self._chunk_id = 1

    def _banner(self) -> str:
        proj_tag = ""
        mpath = self.cwd / MANIFEST_FILE
        if mpath.exists():
            try:
                meta = json.loads(mpath.read_text(encoding="utf-8"))
                proj_tag = f" | Project: {meta.get('name', '')} v{meta.get('version', '')}"
            except Exception:
                pass

        title = f"KIDDO Developer Terminal v{__version__}{proj_tag}"
        sub = f"Workspace: {self.cwd}  •  Type KIDDO code, ':help' for tools, or ':quit' to exit."
        if self.use_color:
            border = f"{FG_HINT}{'=' * max(len(title) + 4, 62)}{RESET}"
            return f"{border}\n  {FG_KEYWORD}{BOLD}{title}{RESET}\n  {FG_GUTTER}{sub}{RESET}\n{border}"
        return f"{title}\n{sub}"

    def run(self) -> int:
        self.output_fn(self._banner())

        while True:
            prompt = f"{FG_ACTIVE}{BOLD}kiddo>{RESET} " if self.use_color else "kiddo> "
            try:
                first_line = self.input_fn(prompt)
            except (EOFError, KeyboardInterrupt):
                self.output_fn("\nGoodbye!")
                return 0

            stripped = first_line.strip()
            if not stripped:
                continue

            if stripped.startswith(":"):
                should_exit = self._handle_meta_command(stripped)
                if should_exit:
                    return 0
                continue

            # Collect multi-line block if header ends with ':'
            lines = [first_line]
            if stripped.endswith(":"):
                cont_prompt = f"{FG_GUTTER}  ... {RESET}" if self.use_color else "  ... "
                while True:
                    try:
                        nxt = self.input_fn(cont_prompt)
                    except (EOFError, KeyboardInterrupt):
                        self.output_fn("")
                        break
                    if nxt == "":
                        break
                    lines.append(nxt)

            snippet = "\n".join(lines)
            self._eval_snippet(snippet)

    def _eval_snippet(self, snippet: str) -> None:
        chunk_name = f"<terminal:{self._chunk_id}>"
        self._chunk_id += 1
        self.interp.sources[chunk_name] = snippet

        try:
            prog = Parser.from_source(snippet, chunk_name).parse_program()
            result = self.interp.execute_program(prog)
            self.history.append(snippet)
            if len(prog.statements) == 1 and isinstance(prog.statements[0], ExprStmt) and result is not None:
                formatted = format_value(result, quote_strings=True)
                tname = kiddo_type_name(result)
                if self.use_color:
                    self.output_fn(f"{FG_HINT}{formatted}{RESET} {FG_GUTTER}({tname}){RESET}")
                else:
                    self.output_fn(formatted)
        except KiddoError as err:
            self.output_fn(err.format_report(self.interp.sources, color=self.use_color))

    def _resolve_path(self, raw_path: str) -> Path:
        p = Path(raw_path.strip().strip('"').strip("'"))
        if not p.is_absolute():
            p = self.cwd / p
        if not p.exists() and not p.suffix:
            alt = p.with_suffix(".kid")
            if alt.exists():
                return alt.resolve()
        return p.resolve()

    def _handle_meta_command(self, raw_cmd: str) -> bool:
        parts = raw_cmd.split(" ", 1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""

        if cmd in (":quit", ":exit", ":q"):
            self.output_fn("Goodbye!")
            return True

        if cmd in (":help", ":h", ":?"):
            self.output_fn(TERMINAL_HELP)
            return False

        if cmd == ":pwd":
            self.output_fn(str(self.cwd))
            return False

        if cmd == ":cd":
            if not arg:
                self.output_fn(str(self.cwd))
                return False
            dest = self._resolve_path(arg)
            if not dest.is_dir():
                self.output_fn(f"Directory not found: {dest}")
                return False
            self.cwd = dest
            self.interp.base_dir = dest
            try:
                os.chdir(dest)
            except OSError:
                pass
            self.output_fn(f"Workspace -> {self.cwd}")
            return False

        if cmd == ":ls":
            target = self._resolve_path(arg) if arg else self.cwd
            if not target.is_dir():
                self.output_fn(f"Not a directory: {target}")
                return False
            entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            for e in entries:
                suffix = "/" if e.is_dir() else ""
                if self.use_color and e.suffix == ".kid":
                    self.output_fn(f"  {FG_ACTIVE}{e.name}{RESET}")
                elif self.use_color and e.is_dir():
                    self.output_fn(f"  {FG_HINT}{e.name}/{RESET}")
                else:
                    self.output_fn(f"  {e.name}{suffix}")
            return False

        if cmd in (":cat", ":view"):
            if not arg:
                self.output_fn("Usage: :cat <file.kid>")
                return False
            fp = self._resolve_path(arg)
            if not fp.is_file():
                self.output_fn(f"File not found: {fp}")
                return False
            src = fp.read_text(encoding="utf-8")
            self.output_fn(highlight_kiddo(src, color=self.use_color, line_numbers=True))
            return False

        if cmd == ":run":
            if not arg:
                self.output_fn("Usage: :run <file.kid>")
                return False
            fp = self._resolve_path(arg)
            if not fp.is_file():
                self.output_fn(f"File not found: {fp}")
                return False
            runner = Interpreter(output_fn=self.output_fn, input_fn=self.input_fn, base_dir=fp.parent)
            try:
                runner.run_source(fp.read_text(encoding="utf-8"), str(fp))
            except KiddoError as err:
                self.output_fn(err.format_report(runner.sources, color=self.use_color))
            return False

        if cmd == ":vm":
            if not arg:
                self.output_fn("Usage: :vm <file.kid>")
                return False
            fp = self._resolve_path(arg)
            if not fp.is_file():
                self.output_fn(f"File not found: {fp}")
                return False
            vm = VirtualMachine(output_fn=self.output_fn, input_fn=self.input_fn, base_dir=fp.parent)
            try:
                vm.run_source(fp.read_text(encoding="utf-8"), str(fp))
            except KiddoError as err:
                self.output_fn(err.format_report(vm.sources, color=self.use_color))
            return False

        if cmd == ":load":
            if not arg:
                self.output_fn("Usage: :load <file.kid>")
                return False
            fp = self._resolve_path(arg)
            if not fp.is_file():
                self.output_fn(f"File not found: {fp}")
                return False
            try:
                src = fp.read_text(encoding="utf-8")
                self.interp.run_source(src, str(fp))
                self.output_fn(f"Loaded '{fp.name}' into current session.")
            except KiddoError as err:
                self.output_fn(err.format_report(self.interp.sources, color=self.use_color))
            return False

        if cmd == ":debug":
            if not arg:
                self.output_fn("Usage: :debug <file.kid>")
                return False
            fp = self._resolve_path(arg)
            if not fp.is_file():
                self.output_fn(f"File not found: {fp}")
                return False
            dbg_interp = Interpreter(output_fn=self.output_fn, input_fn=self.input_fn, base_dir=fp.parent)
            dbg = KiddoDebugger(
                dbg_interp,
                cmd_input=self.input_fn,
                cmd_output=self.output_fn,
                start_paused=True,
                color=self.use_color,
            )
            dbg.attach()
            try:
                dbg_interp.run_source(fp.read_text(encoding="utf-8"), str(fp))
                self.output_fn("[Debugger] Program finished.")
            except KiddoDebuggerQuit:
                self.output_fn("[Debugger] Exited.")
            except KiddoError as err:
                self.output_fn(err.format_report(dbg_interp.sources, color=self.use_color))
            finally:
                dbg.detach()
            return False

        if cmd == ":build":
            if not arg:
                self.output_fn("Usage: :build <file.kid>")
                return False
            fp = self._resolve_path(arg)
            if not fp.is_file():
                self.output_fn(f"File not found: {fp}")
                return False
            try:
                arts = build_standalone(fp)
                self.output_fn(f"Built: {arts.exe_path or arts.pyz_path}")
            except Exception as exc:
                self.output_fn(f"[Build Error] {exc}")
            return False

        if cmd == ":pkg":
            self._handle_pkg_inline(arg)
            return False

        if cmd == ":trace":
            self.interp.trace = not self.interp.trace
            self.output_fn(f"Execution tracing is now {'ON' if self.interp.trace else 'OFF'}.")
            return False

        if cmd == ":clear":
            self.interp = Interpreter(
                output_fn=self.output_fn,
                input_fn=self.input_fn,
                trace=self.interp.trace,
                base_dir=self.cwd,
            )
            self.history.clear()
            self.output_fn("Session variables and history cleared.")
            return False

        if cmd == ":vars":
            user_vars = {
                k: v
                for k, v in self.interp.globals.values.items()
                if not isinstance(v, (KiddoBuiltin, KiddoType))
            }
            if not user_vars:
                self.output_fn("  (No variables defined yet)")
            else:
                for name, val in user_vars.items():
                    self.output_fn(f"  {name} = {format_value(val, quote_strings=True)}  ({kiddo_type_name(val)})")
            return False

        if cmd == ":history":
            if not self.history:
                self.output_fn("  (History is empty)")
            else:
                joined = "\n\n".join(self.history)
                self.output_fn(highlight_kiddo(joined, color=self.use_color, line_numbers=True))
            return False

        if cmd == ":save":
            if not arg:
                self.output_fn("Usage: :save <output.kid>")
                return False
            dest = self._resolve_path(arg)
            if dest.suffix != ".kid":
                dest = dest.with_suffix(".kid")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text("\n".join(self.history) + "\n", encoding="utf-8")
            self.output_fn(f"Saved {len(self.history)} snippet(s) to {dest}")
            return False

        if cmd == ":tokens":
            if not arg:
                self.output_fn("Usage: :tokens <kiddo code>")
                return False
            try:
                for tok in Lexer(arg, "<terminal>").tokenize():
                    self.output_fn(f"  {tok}")
            except KiddoError as err:
                self.output_fn(err.format_report(arg, color=self.use_color))
            return False

        if cmd == ":ast":
            if not arg:
                self.output_fn("Usage: :ast <kiddo code>")
                return False
            try:
                self.output_fn(format_ast(Parser.from_source(arg, "<terminal>").parse_program()))
            except KiddoError as err:
                self.output_fn(err.format_report(arg, color=self.use_color))
            return False

        if cmd == ":ir":
            if not arg:
                self.output_fn("Usage: :ir <kiddo code>")
                return False
            try:
                _, ir_mod, _ = compile_source(arg, "<terminal>", optimize=True)
                self.output_fn(format_ir(ir_mod))
            except KiddoError as err:
                self.output_fn(err.format_report(arg, color=self.use_color))
            return False

        if cmd == ":disasm":
            if not arg:
                self.output_fn("Usage: :disasm <kiddo code>")
                return False
            try:
                chunk, _, _ = compile_source(arg, "<terminal>", optimize=True)
                self.output_fn(disassemble(chunk))
            except KiddoError as err:
                self.output_fn(err.format_report(arg, color=self.use_color))
            return False

        self.output_fn(f"Unknown command '{cmd}'. Type ':help' for KIDDO Terminal commands.")
        return False

    def _handle_pkg_inline(self, arg_str: str) -> None:
        tokens = shlex.split(arg_str) if arg_str else ["list"]
        sub = tokens[0].lower()
        rest = tokens[1:]
        pm = PackageManager(project_dir=self.cwd, out_fn=self.output_fn)
        try:
            if sub == "init":
                pm.init_project(rest[0] if rest else None)
            elif sub == "search":
                pm.search(rest[0] if rest else "")
            elif sub in ("install", "add", "i"):
                g = "-g" in rest or "--global" in rest
                pkgs = [r for r in rest if r not in ("-g", "--global")]
                pm.install(pkgs[0] if pkgs else None, global_install=g)
            elif sub in ("remove", "uninstall", "rm"):
                if not rest:
                    self.output_fn("Usage: :pkg remove <name>")
                    return
                pm.remove(rest[0], global_install=("-g" in rest or "--global" in rest))
            elif sub == "list":
                pm.list_installed(global_install=("-g" in rest or "--global" in rest))
            elif sub == "info":
                if not rest:
                    self.output_fn("Usage: :pkg info <name>")
                    return
                pm.info(rest[0])
            elif sub == "publish":
                pm.publish(self._resolve_path(rest[0]) if rest else self.cwd)
            else:
                self.output_fn("Usage: :pkg <init | search | install | remove | list | info | publish>")
        except Exception as exc:
            self.output_fn(f"[pkg error] {exc}")

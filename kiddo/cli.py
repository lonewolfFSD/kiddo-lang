"""Command-line interface for KIDDO: Runner, Terminal/REPL, Compiler, VM, Debugger & Package Manager."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

from kiddo import __version__
from kiddo.ast_nodes import format_ast
from kiddo.compiler.bytecode import KIDC_MAGIC, disassemble, load_kidc, save_kidc
from kiddo.compiler.codegen import compile_source
from kiddo.compiler.ir import IRLowerer, format_ir
from kiddo.compiler.native_explorer import emit_c99, emit_x86_64_asm
from kiddo.compiler.optimizer import optimize_ir
from kiddo.compiler.packager import build_standalone
from kiddo.compiler.vm import VirtualMachine
from kiddo.devtools.debugger import KiddoDebugger, KiddoDebuggerQuit
from kiddo.devtools.highlighter import highlight_kiddo, supports_color
from kiddo.devtools.pkg import PackageManager
from kiddo.devtools.terminal import KiddoTerminal
from kiddo.errors import KiddoError
from kiddo.interpreter import Interpreter
from kiddo.lexer import Lexer
from kiddo.parser import Parser

CLI_SUBCOMMANDS = (
    "run",
    "ide",
    "studio",
    "repl",
    "terminal",
    "debug",
    "fmt",
    "format",
    "lsp",
    "install",
    "uninstall",
    "pip",
    "highlight",
    "pkg",
    "upgrade",
    "tokens",
    "ast",
    "ir",
    "compile",
    "disasm",
    "build",
    "native",
    "test",
)


def _resolve_input_path(filepath: str) -> Optional[Path]:
    p = Path(filepath)
    if p.exists():
        return p
    for ext in (".kid", ".kidc"):
        alt = Path(f"{filepath}{ext}")
        if alt.exists():
            return alt
    return None


def _is_kidc_file(path: Path) -> bool:
    if path.suffix.lower() == ".kidc":
        return True
    try:
        with path.open("rb") as fh:
            return fh.read(4) == KIDC_MAGIC
    except OSError:
        return False


def run_file(
    filepath: str,
    use_vm: bool = False,
    optimize: bool = True,
    show_tokens: bool = False,
    show_ast: bool = False,
    show_ir: bool = False,
    show_disasm: bool = False,
    trace: bool = False,
    script_args: Optional[list[str]] = None,
) -> int:
    path = _resolve_input_path(filepath)
    if path is None:
        print(f"[File Error] Could not find '{filepath}'.", file=sys.stderr)
        return 1

    err_color = supports_color(sys.stderr)
    display_name = str(path)
    if script_args is not None:
        sys.argv = [sys.argv[0], display_name, *script_args]

    if _is_kidc_file(path):
        vm = VirtualMachine(trace=trace, base_dir=path.parent.resolve(), optimize=optimize)
        try:
            chunk = load_kidc(path)
            if show_disasm:
                print(disassemble(chunk))
                print()
            vm.execute_chunk(chunk)
            return 0
        except KiddoError as err:
            print(err.format_report(vm.sources, color=err_color), file=sys.stderr)
            return 1

    source = path.read_text(encoding="utf-8")
    engine = (
        VirtualMachine(trace=trace, base_dir=path.parent.resolve(), optimize=optimize)
        if use_vm
        else Interpreter(trace=trace, base_dir=path.parent.resolve())
    )
    engine.sources[display_name] = source

    try:
        tokens = Lexer(source, display_name).tokenize()
        if show_tokens:
            print("=== LEXER TOKENS ===")
            for tok in tokens:
                print(f"  {tok}")
            print()

        program = Parser(tokens, display_name).parse_program()
        if show_ast:
            print("=== ABSTRACT SYNTAX TREE (AST) ===")
            print(format_ast(program))
            print()

        if use_vm or show_ir or show_disasm:
            chunk, ir_mod, _ = compile_source(source, display_name, optimize=optimize)
            if show_ir:
                print(format_ir(ir_mod))
                print()
            if show_disasm:
                print(disassemble(chunk))
                print()
            if use_vm:
                assert isinstance(engine, VirtualMachine)
                engine.execute_chunk(chunk)
                return 0

        engine.execute_program(program)
        return 0
    except KiddoError as err:
        print(err.format_report(engine.sources, color=err_color), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n[Stopped by user]", file=sys.stderr)
        return 130


def run_inline(
    code: str,
    use_vm: bool = False,
    optimize: bool = True,
    show_tokens: bool = False,
    show_ast: bool = False,
    trace: bool = False,
) -> int:
    err_color = supports_color(sys.stderr)
    engine = VirtualMachine(trace=trace, optimize=optimize) if use_vm else Interpreter(trace=trace)
    engine.sources["<inline>"] = code
    try:
        if show_tokens:
            for tok in Lexer(code, "<inline>").tokenize():
                print(f"  {tok}")
        if show_ast:
            print(format_ast(Parser.from_source(code, "<inline>").parse_program()))
        engine.run_source(code, "<inline>")
        return 0
    except KiddoError as err:
        print(err.format_report(engine.sources, color=err_color), file=sys.stderr)
        return 1


def cmd_debug(filepath: str, breakpoints: list[int]) -> int:
    path = _resolve_input_path(filepath)
    if path is None or _is_kidc_file(path):
        print(f"[Debugger Error] Could not find '.kid' source file '{filepath}'.", file=sys.stderr)
        return 1

    source = path.read_text(encoding="utf-8")
    display_name = str(path)
    interp = Interpreter(base_dir=path.parent.resolve())
    interp.sources[display_name] = source

    start_paused = len(breakpoints) == 0
    dbg = KiddoDebugger(interp, start_paused=start_paused)
    for bp_line in breakpoints:
        dbg.add_breakpoint(display_name, bp_line)
    dbg.attach()

    print(f"KIDDO Interactive Debugger — {display_name} (Type 'help' for commands)")
    try:
        interp.run_source(source, display_name)
        print("\n[Program finished normally]")
        return 0
    except KiddoDebuggerQuit:
        print("\n[Debugger session ended]")
        return 0
    except KiddoError as err:
        print(err.format_report(interp.sources, color=supports_color(sys.stderr)), file=sys.stderr)
        return 1
    finally:
        dbg.detach()


def cmd_highlight(filepath: str, no_lines: bool = False) -> int:
    path = _resolve_input_path(filepath)
    if path is None:
        print(f"[File Error] Could not find '{filepath}'.", file=sys.stderr)
        return 1
    src = path.read_text(encoding="utf-8")
    # Force ANSI highlighting when user explicitly runs `kiddo highlight` unless NO_COLOR is set
    use_col = supports_color(sys.stdout) or ("NO_COLOR" not in __import__("os").environ)
    if use_col:
        from kiddo.devtools.highlighter import enable_windows_ansi
        enable_windows_ansi()
    print(highlight_kiddo(src, color=use_col, line_numbers=not no_lines))
    return 0


def cmd_pkg(parsed: argparse.Namespace) -> int:
    pm = PackageManager()
    action = parsed.pkg_action or "list"
    global_flag = bool(getattr(parsed, "global_pkg", False))
    try:
        if action == "init":
            pm.init_project(getattr(parsed, "name", None))
        elif action == "search":
            pm.search(getattr(parsed, "query", "") or "")
        elif action in ("install", "add"):
            pm.install(getattr(parsed, "package", None), global_install=global_flag)
        elif action in ("remove", "uninstall"):
            pm.remove(parsed.package, global_install=global_flag)
        elif action == "list":
            pm.list_installed(global_install=global_flag)
        elif action == "info":
            pm.info(parsed.package)
        elif action == "publish":
            src_dir = Path(parsed.dir) if getattr(parsed, "dir", None) else None
            pm.publish(src_dir)
        elif action == "run":
            entry = pm.resolve_entry_script()
            return run_file(str(entry), use_vm=getattr(parsed, "vm", False))
        return 0
    except Exception as exc:
        print(f"[Package Error] {exc}", file=sys.stderr)
        return 1


def cmd_compile(filepath: str, out_file: Optional[str], optimize: bool) -> int:
    path = _resolve_input_path(filepath)
    if path is None:
        print(f"[File Error] Could not find '{filepath}'.", file=sys.stderr)
        return 1
    source = path.read_text(encoding="utf-8")
    try:
        chunk, _, stats = compile_source(source, str(path), optimize=optimize)
        dest = Path(out_file) if out_file else path.with_suffix(".kidc")
        saved = save_kidc(chunk, dest)
        size_b = saved.stat().st_size
        opt_label = f"optimized ({stats.total_changes} pass improvements)" if optimize else "unoptimized (-O0)"
        print(f"Compiled '{path.name}' -> '{saved}' ({size_b} bytes, {opt_label}).")
        return 0
    except KiddoError as err:
        print(err.format_report(source, color=supports_color(sys.stderr)), file=sys.stderr)
        return 1


def cmd_ir(filepath: str, optimize: bool) -> int:
    path = _resolve_input_path(filepath)
    if path is None:
        print(f"[File Error] Could not find '{filepath}'.", file=sys.stderr)
        return 1
    source = path.read_text(encoding="utf-8")
    try:
        program = Parser.from_source(source, str(path)).parse_program()
        ir_mod = IRLowerer(str(path)).lower_program(program)
        if optimize:
            stats = optimize_ir(ir_mod)
            print(
                f"# Optimizer: folded={stats.constants_folded}, branches={stats.branches_simplified}, "
                f"peepholes={stats.peepholes_applied}, dead_removed={stats.dead_instructions_removed}, "
                f"jumps_threaded={stats.jumps_threaded}"
            )
        print(format_ir(ir_mod))
        return 0
    except KiddoError as err:
        print(err.format_report(source, color=supports_color(sys.stderr)), file=sys.stderr)
        return 1


def cmd_disasm(filepath: str, optimize: bool) -> int:
    path = _resolve_input_path(filepath)
    if path is None:
        print(f"[File Error] Could not find '{filepath}'.", file=sys.stderr)
        return 1
    try:
        if _is_kidc_file(path):
            chunk = load_kidc(path)
        else:
            src = path.read_text(encoding="utf-8")
            chunk, _, _ = compile_source(src, str(path), optimize=optimize)
        print(disassemble(chunk))
        return 0
    except KiddoError as err:
        src_txt = path.read_text(encoding="utf-8") if not _is_kidc_file(path) else None
        print(err.format_report(src_txt, color=supports_color(sys.stderr)), file=sys.stderr)
        return 1


def cmd_build(filepath: str, out_path: Optional[str], optimize: bool, standalone: bool = True) -> int:
    path = _resolve_input_path(filepath)
    if path is None or _is_kidc_file(path):
        print(f"[Build Error] Could not find '.kid' source file '{filepath}'.", file=sys.stderr)
        return 1
    source = path.read_text(encoding="utf-8")
    try:
        artifacts = build_standalone(path, output_path=out_path, optimize=optimize, standalone=standalone)
        print(f"Built KIDDO standalone artifacts for '{path.name}':")
        print(f"  Bytecode (.kidc) : {artifacts.kidc_path}")
        print(f"  Portable (.pyz)  : {artifacts.pyz_path}")
        if artifacts.exe_path is not None:
            mode_tag = "Zero-Python Self-Contained .exe" if artifacts.bundled_runtime else "Lightweight Launcher .exe"
            size_mb = artifacts.exe_path.stat().st_size / (1024 * 1024)
            print(f"  Windows (.exe)   : {artifacts.exe_path} ({size_mb:.2f} MB — {mode_tag})")
        return 0
    except KiddoError as err:
        print(err.format_report(source, color=supports_color(sys.stderr)), file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"[Build Error] {exc}", file=sys.stderr)
        return 1


def cmd_fmt(targets: list[str], check_only: bool = False, to_stdout: bool = False) -> int:
    from kiddo.devtools.formatter import format_kiddo_source, format_path

    if to_stdout:
        if not targets:
            src = sys.stdin.read()
            print(format_kiddo_source(src, "<stdin>"), end="")
            return 0
        p = _resolve_input_path(targets[0])
        if p is None:
            print(f"[Format Error] File not found: '{targets[0]}'.", file=sys.stderr)
            return 1
        src = p.read_text(encoding="utf-8")
        try:
            print(format_kiddo_source(src, str(p)), end="")
            return 0
        except KiddoError as err:
            print(err.format_report(src, color=supports_color(sys.stderr)), file=sys.stderr)
            return 1

    paths = [Path(t) for t in targets] if targets else [Path.cwd()]
    total_changed = 0
    total_files = 0
    for p in paths:
        if not p.exists():
            alt = _resolve_input_path(str(p))
            if alt is None:
                print(f"[Format Error] Path not found: '{p}'.", file=sys.stderr)
                return 1
            p = alt
        try:
            changed, checked = format_path(p, check_only=check_only)
            total_changed += changed
            total_files += checked
        except KiddoError as err:
            src = p.read_text(encoding="utf-8") if p.is_file() else None
            print(err.format_report(src, color=supports_color(sys.stderr)), file=sys.stderr)
            return 1

    if check_only:
        if total_changed > 0:
            print(f"{total_changed} of {total_files} file(s) would be reformatted.", file=sys.stderr)
            return 1
        print(f"All {total_files} file(s) already formatted cleanly.")
        return 0

    print(f"Formatted {total_changed} file(s) ({total_files - total_changed} unchanged).")
    return 0


def _is_kiddo_package_spec(spec: str) -> bool:
    from kiddo.devtools.pkg import local_registry_dir
    from kiddo.devtools.registry_packages import OFFICIAL_PACKAGES

    if spec in OFFICIAL_PACKAGES:
        return True
    if spec.endswith(".kid") or (spec.startswith(("http://", "https://")) and spec.endswith(".kid")):
        return True
    p = Path(spec)
    if p.exists() and ((p.is_dir() and (p / "kiddo.json").exists()) or p.suffix == ".kid"):
        return True
    if (local_registry_dir() / spec / "kiddo.json").exists():
        return True
    return False


def cmd_install(raw_args: list[str]) -> int:
    """Install KIDDO packages OR Python libraries (`kid install opencv-python`, `kid install algorithms`)."""
    import subprocess

    if not raw_args:
        pm = PackageManager()
        if pm.manifest_path.exists():
            pm.install()
            return 0
        req_txt = Path.cwd() / "requirements.txt"
        if req_txt.is_file():
            return subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(req_txt)]).returncode
        print("Usage: kid install <package-name> [more-packages...]", file=sys.stderr)
        print("Examples: kid install opencv-python   |   kid install algorithms   |   kid install \"opencv-python<5\"", file=sys.stderr)
        return 1

    # Pass pip flags (e.g. -r, -U, --upgrade) or versioned specs straight to pip
    if any(a.startswith("-") or any(op in a for op in ("==", "<", ">", "~=", "!=")) for a in raw_args):
        return subprocess.run([sys.executable, "-m", "pip", "install", *raw_args]).returncode

    kiddo_specs = [a for a in raw_args if _is_kiddo_package_spec(a)]
    py_specs = [a for a in raw_args if not _is_kiddo_package_spec(a)]

    rc = 0
    if kiddo_specs:
        pm = PackageManager()
        for spec in kiddo_specs:
            pm.install(spec)
    if py_specs:
        rc = subprocess.run([sys.executable, "-m", "pip", "install", *py_specs]).returncode
    return rc


def cmd_uninstall(raw_args: list[str]) -> int:
    import subprocess

    if not raw_args:
        print("Usage: kid uninstall <package-name>", file=sys.stderr)
        return 1

    pm = PackageManager()
    installed_kiddo = {p["name"] for p in pm.list_installed()}
    kiddo_specs = [a for a in raw_args if a in installed_kiddo]
    py_specs = [a for a in raw_args if a not in installed_kiddo]

    for spec in kiddo_specs:
        pm.remove(spec)
    if py_specs:
        return subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", *py_specs]).returncode
    return 0


def cmd_pip(raw_args: list[str]) -> int:
    import subprocess

    return subprocess.run([sys.executable, "-m", "pip", *raw_args]).returncode


def cmd_native(filepath: str, emit_c: bool, emit_asm: bool) -> int:
    path = _resolve_input_path(filepath)
    if path is None or _is_kidc_file(path):
        print(f"[File Error] Could not find '.kid' source file '{filepath}'.", file=sys.stderr)
        return 1
    source = path.read_text(encoding="utf-8")
    try:
        if emit_c:
            print(emit_c99(source, str(path)))
        if emit_asm or not emit_c:
            print(emit_x86_64_asm(source, str(path)))
        return 0
    except KiddoError as err:
        print(err.format_report(source, color=supports_color(sys.stderr)), file=sys.stderr)
        return 1


def main(argv: Optional[list[str]] = None) -> int:
    args_list = list(argv if argv is not None else sys.argv[1:])

    if args_list:
        if args_list[0] == "install":
            return cmd_install(args_list[1:])
        if args_list[0] == "uninstall":
            return cmd_uninstall(args_list[1:])
        if args_list[0] == "pip":
            return cmd_pip(args_list[1:])

    if args_list and not args_list[0].startswith("-") and args_list[0] not in CLI_SUBCOMMANDS:
        if args_list[0].endswith((".kid", ".kidc")) or Path(args_list[0]).exists():
            args_list = ["run", *args_list]

    parser = argparse.ArgumentParser(
        prog="kiddo",
        description="KIDDO Programming Language — Runner, Developer Terminal, Compiler, VM, Debugger & Package Manager",
    )
    parser.add_argument("-v", "--version", action="version", version=f"KIDDO {__version__}")
    parser.add_argument("-c", "--code", help="Execute an inline KIDDO code snippet")
    parser.add_argument("--vm", action="store_true", help="Compile to bytecode and run on the KIDDO VM")
    parser.add_argument("--no-opt", action="store_true", help="Disable IR & bytecode optimizations (-O0)")
    parser.add_argument("--tokens", action="store_true", help="Print lexer tokens before running")
    parser.add_argument("--ast", action="store_true", help="Print parsed AST before running")
    parser.add_argument("--trace", action="store_true", help="Enable live step-by-step execution tracing")

    subparsers = parser.add_subparsers(dest="command")

    # run
    run_p = subparsers.add_parser("run", help="Run a .kid source file or compiled .kidc bytecode file")
    run_p.add_argument("file", help="Path to .kid or .kidc file")
    run_p.add_argument("--vm", action="store_true", help="Compile .kid and execute on the Bytecode VM")
    run_p.add_argument("--no-opt", action="store_true", help="Disable optimizations (-O0)")
    run_p.add_argument("--tokens", action="store_true", help="Print lexer tokens")
    run_p.add_argument("--ast", action="store_true", help="Print parsed AST")
    run_p.add_argument("--ir", action="store_true", help="Print Linear IR")
    run_p.add_argument("--disasm", action="store_true", help="Print Bytecode disassembly")
    run_p.add_argument("--trace", action="store_true", help="Enable live execution tracing")
    run_p.add_argument("script_args", nargs="*", help="Arguments exposed via system.args")

    # ide / studio
    ide_p = subparsers.add_parser("ide", aliases=["studio"], help="Launch KIDDO Studio (dedicated standalone IDE)")
    ide_p.add_argument("path", nargs="?", help="Optional workspace folder or .kid file to open")

    # terminal & repl
    term_p = subparsers.add_parser("terminal", help="Launch the interactive KIDDO Developer Terminal")
    term_p.add_argument("--trace", action="store_true", help="Start with trace mode enabled")

    repl_p = subparsers.add_parser("repl", help="Launch the interactive KIDDO REPL shell")
    repl_p.add_argument("--trace", action="store_true", help="Start REPL with trace mode enabled")

    # debug
    dbg_p = subparsers.add_parser("debug", help="Launch the interactive Step Debugger on a .kid file")
    dbg_p.add_argument("file", help="Path to .kid source file")
    dbg_p.add_argument("-b", "--break", dest="breakpoints", type=int, action="append", default=[], help="Initial breakpoint line number")

    # fmt / format
    fmt_p = subparsers.add_parser("fmt", aliases=["format"], help="Auto-format .kid source files or directories")
    fmt_p.add_argument("targets", nargs="*", help="Files or directories to format (defaults to current folder)")
    fmt_p.add_argument("--check", action="store_true", help="Exit with code 1 if any file needs formatting")
    fmt_p.add_argument("--stdout", action="store_true", help="Print formatted output to stdout without modifying file")

    # lsp
    subparsers.add_parser("lsp", help="Start the KIDDO Language Server (JSON-RPC 2.0 over stdio)")

    # highlight
    hl_p = subparsers.add_parser("highlight", help="Syntax-highlight a .kid file in the terminal")
    hl_p.add_argument("file", help="Path to .kid source file")
    hl_p.add_argument("--no-lines", action="store_true", help="Omit line numbers")

    # pkg (Package & Library Manager)
    pkg_p = subparsers.add_parser("pkg", help="Manage KIDDO projects, packages, and libraries")
    pkg_sub = pkg_p.add_subparsers(dest="pkg_action")

    p_init = pkg_sub.add_parser("init", help="Initialize a new kiddo.json project")
    p_init.add_argument("name", nargs="?", help="Optional project name")

    p_search = pkg_sub.add_parser("search", help="Search available KIDDO packages")
    p_search.add_argument("query", nargs="?", default="", help="Search keyword")

    p_inst = pkg_sub.add_parser("install", aliases=["add"], help="Install a KIDDO package (or all kiddo.json dependencies)")
    p_inst.add_argument("package", nargs="?", help="Package name, local path, or .kid URL")
    p_inst.add_argument("-g", "--global", dest="global_pkg", action="store_true", help="Install into ~/.kiddo/packages")

    p_rem = pkg_sub.add_parser("remove", aliases=["uninstall"], help="Remove an installed KIDDO package")
    p_rem.add_argument("package", help="Package name to remove")
    p_rem.add_argument("-g", "--global", dest="global_pkg", action="store_true", help="Remove from ~/.kiddo/packages")

    p_list = pkg_sub.add_parser("list", help="List installed KIDDO packages")
    p_list.add_argument("-g", "--global", dest="global_pkg", action="store_true", help="List global packages")

    p_info = pkg_sub.add_parser("info", help="Show metadata for a KIDDO package")
    p_info.add_argument("package", help="Package name")

    p_pub = pkg_sub.add_parser("publish", help="Publish a local project directory to ~/.kiddo/registry")
    p_pub.add_argument("dir", nargs="?", help="Package directory containing kiddo.json")

    p_run = pkg_sub.add_parser("run", help="Run the entry script configured in kiddo.json")
    p_run.add_argument("--vm", action="store_true", help="Run entry script on the Bytecode VM")

    # compile / ir / disasm / build / native / tokens / ast / test
    comp_p = subparsers.add_parser("compile", help="Compile a .kid file into a binary .kidc bytecode file")
    comp_p.add_argument("file", help="Path to .kid source file")
    comp_p.add_argument("-o", "--output", help="Output .kidc path")
    comp_p.add_argument("--no-opt", action="store_true", help="Disable optimizations (-O0)")

    ir_p = subparsers.add_parser("ir", help="Inspect Linear Intermediate Representation (IR)")
    ir_p.add_argument("file", help="Path to .kid source file")
    ir_p.add_argument("--no-opt", action="store_true", help="Show unoptimized IR (-O0)")

    dis_p = subparsers.add_parser("disasm", help="Disassemble a .kid or .kidc file")
    dis_p.add_argument("file", help="Path to .kid or .kidc file")
    dis_p.add_argument("--no-opt", action="store_true", help="Disable optimizations (-O0)")

    bld_p = subparsers.add_parser("build", help="Generate Zero-Python standalone executable (.exe / .pyz / .kidc)")
    bld_p.add_argument("file", help="Path to .kid source file")
    bld_p.add_argument("-o", "--output", help="Output executable path")
    bld_p.add_argument("--no-opt", action="store_true", help="Disable optimizations (-O0)")
    bld_p.add_argument("--light", action="store_true", help="Emit lightweight .exe stub without bundling embedded Python runtime")

    nat_p = subparsers.add_parser("native", help="Experimental native machine-code explorer (C99 & x86-64 ASM)")
    nat_p.add_argument("file", help="Path to .kid source file")
    nat_p.add_argument("--emit-c", action="store_true", help="Emit portable C99 source")
    nat_p.add_argument("--emit-asm", action="store_true", help="Emit commented x86-64 Intel assembly")

    tok_p = subparsers.add_parser("tokens", help="Inspect lexer tokens of a .kid file")
    tok_p.add_argument("file", help="Path to .kid source file")

    ast_p = subparsers.add_parser("ast", help="Inspect the parsed AST of a .kid file")
    ast_p.add_argument("file", help="Path to .kid source file")

    subparsers.add_parser("test", help="Run the KIDDO automated test suite")

    upg_p = subparsers.add_parser("upgrade", help="Check for and install new KIDDO language updates")
    upg_p.add_argument("--check", action="store_true", help="Only check whether a newer version exists")
    upg_p.add_argument("--from", dest="upgrade_src", help="Path or URL to a KIDDO-Installer.exe, .zip, or version.json")

    parsed = parser.parse_args(args_list)
    optimize = not getattr(parsed, "no_opt", False)

    if parsed.code is not None:
        return run_inline(
            parsed.code,
            use_vm=parsed.vm,
            optimize=optimize,
            show_tokens=parsed.tokens,
            show_ast=parsed.ast,
            trace=parsed.trace,
        )

    if parsed.command == "run":
        return run_file(
            parsed.file,
            use_vm=parsed.vm,
            optimize=optimize,
            show_tokens=parsed.tokens,
            show_ast=parsed.ast,
            show_ir=parsed.ir,
            show_disasm=parsed.disasm,
            trace=parsed.trace,
            script_args=parsed.script_args,
        )

    if parsed.command in ("ide", "studio"):
        from kiddo.ide import launch_ide
        return launch_ide(getattr(parsed, "path", None))

    if parsed.command == "debug":
        return cmd_debug(parsed.file, parsed.breakpoints)

    if parsed.command in ("fmt", "format"):
        return cmd_fmt(parsed.targets, check_only=parsed.check, to_stdout=parsed.stdout)

    if parsed.command == "lsp":
        from kiddo.devtools.lsp import KiddoLanguageServer
        return KiddoLanguageServer().serve_forever()

    if parsed.command == "highlight":
        return cmd_highlight(parsed.file, no_lines=parsed.no_lines)

    if parsed.command == "pkg":
        return cmd_pkg(parsed)

    if parsed.command == "upgrade":
        from kiddo.devtools.updater import run_upgrade
        return run_upgrade(source=getattr(parsed, "upgrade_src", None), check_only=getattr(parsed, "check", False))

    if parsed.command == "compile":
        return cmd_compile(parsed.file, parsed.output, optimize=optimize)

    if parsed.command == "ir":
        return cmd_ir(parsed.file, optimize=optimize)

    if parsed.command == "disasm":
        return cmd_disasm(parsed.file, optimize=optimize)

    if parsed.command == "build":
        return cmd_build(parsed.file, parsed.output, optimize=optimize, standalone=not getattr(parsed, "light", False))

    if parsed.command == "native":
        return cmd_native(parsed.file, emit_c=parsed.emit_c, emit_asm=parsed.emit_asm)

    if parsed.command == "tokens":
        path = _resolve_input_path(parsed.file)
        if path is None:
            print(f"[File Error] Could not find '{filepath if (filepath := parsed.file) else ''}'.", file=sys.stderr)
            return 1
        src = path.read_text(encoding="utf-8")
        try:
            for tok in Lexer(src, str(path)).tokenize():
                print(f"  {tok}")
            return 0
        except KiddoError as err:
            print(err.format_report(src, color=supports_color(sys.stderr)), file=sys.stderr)
            return 1

    if parsed.command == "ast":
        path = _resolve_input_path(parsed.file)
        if path is None:
            print(f"[File Error] Could not find '{parsed.file}'.", file=sys.stderr)
            return 1
        src = path.read_text(encoding="utf-8")
        try:
            print(format_ast(Parser.from_source(src, str(path)).parse_program()))
            return 0
        except KiddoError as err:
            print(err.format_report(src, color=supports_color(sys.stderr)), file=sys.stderr)
            return 1

    if parsed.command == "test":
        import unittest
        repo_root = Path(__file__).resolve().parent.parent
        suite = unittest.defaultTestLoader.discover(str(repo_root / "tests"), top_level_dir=str(repo_root))
        runner = unittest.TextTestRunner(verbosity=2)
        result = runner.run(suite)
        return 0 if result.wasSuccessful() else 1

    return KiddoTerminal(trace=getattr(parsed, "trace", False)).run()

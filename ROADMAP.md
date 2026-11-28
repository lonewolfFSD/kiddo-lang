# KIDDO Engineering Roadmap (v1.0 — Complete Language, Compiler, DevTools & IDE)

## Phase 1 — Complete Language Design ✅
- [x] Finalize language name (`KIDDO`), identity (*"Read it like English. Run anything for real."*), and `.kid` / `.kidc` extensions
- [x] Lock in plain-English keywords, `#` / `###` comments, and 4-space indentation rules
- [x] Define variables, data types, math/logic operators, `if`/`choose`, unified `repeat` loops, `define` functions, `blueprint` OOP, `try`/`catch`/`always`, and `use` modules

## Phase 2 — Build the Interpreter (The Language Engine) ✅
- [x] Project structure (`kiddo/`, `kiddo.py`, `kiddo.bat`, `pyproject.toml`, `tests/`)
- [x] Indentation-aware Lexer (`INDENT`/`DEDENT`, `{...}` string interpolation, source spans)
- [x] Recursive-Descent Parser & typed Abstract Syntax Tree (AST)
- [x] Tree-Walking Interpreter (`show`/`ask`, scoping, loops, functions, OOP, friendly diagnostics)

## Phase 3 — Core Language Features ("Make It Useful") ✅
- [x] Hex/binary/scientific numbers, `{...}` interpolation, and fluent `.method()` chaining on `Text`, `List`, and `Map`
- [x] Rich Lists & Dictionaries (`[0] * 5`, `map1 + map2`, `flat`, `zip`, `reduce`, `unique`, `sort`)
- [x] Full String Manipulation, Math/Trig/Stats, and File/JSON/CSV handling
- [x] Selective `from ... use ...` import system, variadic `*args`, closures, deep recursion, and `last_error()`

## Phase 4 — Build Our Compiler (Compilation & Virtual Machine) ✅
- [x] Compiler architecture (`COMPILER_ARCHITECTURE.md`) distinguishing Bytecode VM vs. Native AOT milestone
- [x] AST → Linear Intermediate Representation (`kiddo/compiler/ir.py`) & Multi-Pass Optimizer (`optimizer.py`)
- [x] Bytecode generator, `.kidc` binary format, disassembler (`bytecode.py`, `codegen.py`), and Stack VM (`vm.py`)
- [x] Experimental Native C99 & x86-64 Assembly Explorer (`native_explorer.py`)
- [x] Standalone executable packager (`packager.py` generating `.kidc`, `.pyz`, and Windows `.exe`)

## Phase 5 — Developer Tools (Developer Experience) ✅
- [x] Interactive KIDDO Developer Terminal & REPL (`kiddo/devtools/terminal.py`)
- [x] Global `kiddo.exe` CLI + VS Code `.kid` Extension (`vscode-kiddo/` & `dist/kiddo-lang-1.0.0.vsix`)
- [x] ANSI Terminal Syntax Highlighter (`kiddo/devtools/highlighter.py`) & multi-line error context locations
- [x] Package & Project Manager (`kiddo/devtools/pkg.py`) + 5 official `.kid` libraries (`colors`, `algorithms`, `geometry`, `testing`, `ascii_art`)
- [x] Interactive Source-Level Step Debugger (`kiddo/devtools/debugger.py`)

## Phase 6 — KIDDO IDE ("KIDDO Studio" — Our Own Editor) ✅
- [x] **Code Editor:** Multi-tab `.kid` editor (`kiddo/ide/editor.py`) with synchronized line-number & clickable `●` breakpoint gutter, smart `:` auto-indent, 4-space Tab/Shift-Tab, auto-pairs, and `Ctrl+/` comment toggling
- [x] **Syntax Highlighting:** Real-time dark-theme highlighting for keywords, declarations, `{...}` string interpolations, numbers, comments, and built-ins
- [x] **Autocomplete:** Context-aware popup suggesting user functions/variables, built-ins, keywords, `.methods()`, and modules (`Ctrl+Space` or automatic)
- [x] **Error Highlighting:** Live background syntax linter + runtime error highlighting with red line banner, token underline squiggles, and clickable status-bar jump
- [x] **Run & Stop Buttons:** Non-blocking background execution (`kiddo/ide/runner.py`) for both **▶ Run (Interpreter)** and **⚡ Run VM (Bytecode)** plus instant **■ Stop** interrupt for infinite loops and `ask()`
- [x] **Integrated Terminal:** Dual-tab bottom console (`kiddo/ide/panels.py`) with interactive `ask()` input bar + embedded live `kiddo>` REPL & Package Terminal
- [x] **Project Explorer:** Workspace folder/file tree browser with `+ .kid`, `Open Folder`, `Refresh`, and one-click `Packages` installer
- [x] **Debugging Interface:** Visual Step Debugger (`Step Into`, `Step Over`, `Step Out`, `Continue`), live green active-line pointer, **Live Variables Table**, **Call Stack**, **Live Expression Evaluator**, and **Bytecode Disassembly Inspector**, packaged as `kiddo ide` and standalone `dist/KiddoStudio.exe`

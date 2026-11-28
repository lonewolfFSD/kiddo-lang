# Contributing to KIDDO

Thank you for your interest in contributing to the **KIDDO Programming Language**, its Bytecode Compiler/VM, Developer Tools, VS Code Extension, and **KIDDO Studio IDE**!

---

## 1. Development Setup

1. **Prerequisites:** Python **3.10+** (zero third-party runtime packages are required; optional `Pillow` is used only when regenerating icon bitmaps).
2. **Clone & Install CLI Locally:**
   ```bash
   git clone https://github.com/lonewolfFSD/kiddo-lang.git
   cd kiddo-lang
   python scripts/install_cli.py
   ```
3. **Run the Full Automated Test Suite (36 Tests):**
   ```bash
   kiddo test
   # or directly via Python:
   python -m unittest discover -s tests -v
   ```

---

## 2. Repository Structure

| Path | Responsibility |
| :--- | :--- |
| `kiddo/tokens.py` & `lexer.py` | Token definitions, `INDENT`/`DEDENT` tracking, `#`/`###` comments, `{...}` string interpolation |
| `kiddo/ast_nodes.py` & `parser.py` | Typed AST nodes and LL/recursive-descent parser |
| `kiddo/interpreter.py` & `runtime.py` | Tree-walking AST evaluator, lexical scopes, `blueprint` OOP, `.method()` dispatch |
| `kiddo/builtins.py` & `stdlib.py` | Core prelude (`show`, smart `ask`, list/map/text helpers) and built-in `use` modules |
| `kiddo/compiler/` | Phase 4 Compiler: `ir.py`, `optimizer.py`, `bytecode.py`, `codegen.py`, `vm.py`, `packager.py`, `native_explorer.py` |
| `kiddo/devtools/` | Phase 5 DevTools: `terminal.py` (REPL), `debugger.py`, `pkg.py` & `registry_packages.py`, `highlighter.py`, `updater.py` |
| `kiddo/ide/` | Phase 6 **KIDDO Studio** desktop IDE (`server.py`, `runner.py`, `web/index.html`, `studio.css`, `studio.js`) |
| `vscode-kiddo/` | Official Visual Studio Code extension (`ItzAjx.kiddo-lang`) |
| `scripts/` | Build, icon generation, VSIX packager, Setup Wizard builder, and release automation (`release.py`) |
| `tests/` | Automated unit and integration tests covering Phases 2–6 |

---

## 3. Guidelines for Changes

1. **Keep KIDDO Readable:** Every new syntax construct or built-in function should follow KIDDO's core law — *plain English, zero boilerplate, one consistent rule*. Update [`SPEC.md`](SPEC.md) whenever syntax or built-ins change.
2. **Maintain Interpreter ↔ Bytecode VM Parity:** Any language feature added to `kiddo/interpreter.py` **must** also lower cleanly in `kiddo/compiler/ir.py` and execute identically in `kiddo/compiler/vm.py`.
3. **Beginner-Friendly Errors:** Use `KiddoSyntaxError`, `KiddoTypeError`, `KiddoNameError`, etc. from `kiddo/errors.py` with a clear `SourceSpan` and an actionable `hint="..."`.
4. **Tests Required:** Add unit tests in `tests/` for every new feature or bug fix, and verify `kiddo test` passes with zero warnings or errors before opening a Pull Request.

---

## 4. Submitting a Pull Request

1. Fork the repository and create a feature branch:
   ```bash
   git checkout -b feat/your-feature-name
   ```
2. Make your changes and add tests.
3. Run `kiddo test` to ensure all tests pass.
4. Commit with a clear message (e.g., `feat(stdlib): add matrix helpers to math module`) and open a Pull Request against `main`.

---

## 5. Cutting a New Release (Maintainers)

```bash
python scripts/release.py --bump minor -m "Summary of new features"
```
This bumps semantic versions across the engine, `pyproject.toml`, `vscode-kiddo/package.json`, and `CHANGELOG.md`, runs the full test suite, and rebuilds `dist/kiddo-lang-<ver>.vsix` + `dist/releases/KIDDO-Setup-v<ver>.exe` + `dist/releases/version.json`.

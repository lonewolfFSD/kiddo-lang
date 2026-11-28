<p align="center">
  <img src="https://raw.githubusercontent.com/lonewolfFSD/kiddo-lang/main/assets/kiddo-128.png" width="110" height="110" alt="KIDDO Logo">
</p>

<h1 align="center">KIDDO Programming Language</h1>

<p align="center">
  <strong>Read it like English. Run anything for real.</strong><br>
  A human-first programming language with its own Lexer, Parser, Tree-Walk Interpreter, Optimizing Bytecode Compiler, Stack Virtual Machine, Package Manager, Interactive Debugger, VS Code Extension, and Standalone Desktop IDE (<strong>KIDDO Studio</strong>).
</p>

<p align="center">
  <a href="https://github.com/lonewolfFSD/kiddo-lang/releases/latest"><img src="https://img.shields.io/badge/Windows%20Setup-v1.1.0%20(.exe)-2ea043?logo=windows" alt="Windows Setup Wizard"></a>
  <a href="https://pypi.org/project/kiddo-lang/"><img src="https://img.shields.io/badge/PyPI-pip%20install%20kiddo--lang-3775a9?logo=pypi&logoColor=white" alt="PyPI"></a>
  <a href="https://marketplace.visualstudio.com/items?itemName=ItzAjx.kiddo-lang"><img src="https://img.shields.io/badge/VS%20Code%20Marketplace-ItzAjx.kiddo--lang-7c3aed?logo=visualstudiocode" alt="VS Code Marketplace"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="MIT License"></a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/lonewolfFSD/kiddo-lang/main/assets/kiddo-demo.gif" width="880" alt="KIDDO Studio & Optimizing Bytecode VM Demo">
</p>

---

## Why KIDDO?

Most languages force beginners to memorize cryptic ceremony before writing their first loop. **KIDDO** reads like natural English on Day 1 — yet scales all the way to **object-oriented blueprints, closures, JSON & CSV automation, HTTP servers, graphics, bytecode compilation (`.kidc`), and standalone Windows `.exe` binaries**.

| Python | KIDDO (`.kid`) |
| :--- | :--- |
| <pre lang="python">num = int(input("Enter number: "))<br>ans = 1<br>for i in range(1, num + 1):<br>    ans = ans * i<br>print(ans)</pre> | <pre>num = ask("Enter number: ")<br>answer = 1<br><br>repeat 1 to num:<br>    answer = answer * current<br><br>show(answer)</pre> |

---

## Installation

### Option 1 — Windows Graphical Setup Wizard (Recommended)
1. Download **[`KIDDO-Setup-v1.1.0.exe`](https://github.com/lonewolfFSD/kiddo-lang/releases/download/v1.1.0/KIDDO-Setup-v1.1.0.exe)** from [GitHub Releases](https://github.com/lonewolfFSD/kiddo-lang/releases/latest).
2. Run the wizard — it installs the `kiddo` compiler & CLI onto your `PATH`, associates `.kid` files with the KIDDO purple **`K`** icon, creates a **KIDDO Studio** desktop shortcut, and installs the VS Code extension automatically.

### Option 2 — Install via `pip` (Windows / macOS / Linux)
```bash
pip install kiddo-lang
```

### Option 3 — Visual Studio Code Extension
Search **`KIDDO`** (or `ItzAjx.kiddo-lang`) in the VS Code Extensions tab, or install from the [Visual Studio Marketplace](https://marketplace.visualstudio.com/items?itemName=ItzAjx.kiddo-lang).

### Option 4 — Install from Source
Requires **Python 3.10+**:
```bash
git clone https://github.com/lonewolfFSD/kiddo-lang.git
cd kiddo-lang
python scripts/install_cli.py
```

---

## Quick Language Tour

### 1. Variables, Smart `ask()` & String Interpolation
```python
name = ask("What is your name? ")
age = ask("How old are you? ")   # Automatically parsed as a Number!

show("Hello {name}, next year you turn {age + 1}!")
```

### 2. Conditions & `choose` Pattern Matching
```python
if age >= 18:
    show("Adult")
else if age >= 13:
    show("Teenager")
else:
    show("Child")

choose grade.upper():
    when "A":
        show("Outstanding!")
    when "B", "C":
        show("Good job!")
    otherwise:
        show("Keep practicing!")
```

### 3. Unified `repeat` Loops
Every loop in KIDDO starts with `repeat`:
```python
repeat 5 times:
    show("Hello #{current}")

repeat 10 to 2 step -2 as count:
    show(count)

repeat each key, val in {"lang": "KIDDO", "version": 1}:
    show("{key} = {val}")

repeat forever:
    if ask("Type quit: ") == "quit":
        stop
```

### 4. Functions, Closures & Variadics
```python
define summarize(student, *scores):
    return "{student}: avg {format_num(average(scores), 1)}"

show(summarize("Alex", 92, 96, 88))
```

### 5. Effortless OOP with `blueprint` & `me`
No `__init__` or `self` parameter clutter — `me` is bound automatically inside methods:
```python
blueprint Character:
    define setup(name, hp = 100):
        me.name = name
        me.hp = hp

blueprint Wizard from Character:
    define fireball(target):
        target.hp -= 35
        show("{me.name} hits {target.name}! ({target.hp} HP left)")

merlin = Wizard("Merlin")
goblin = Character("Goblin", hp = 60)
merlin.fireball(goblin)
```

### 6. Friendly Error Handling & Built-in Modules
```python
from math use sqrt, is_prime
use files

try:
    files.write_json("stats.json", {"root": sqrt(144), "prime": is_prime(97)})
    data = files.read_json("stats.json")
    show("Saved:", data)
catch err:
    show("Error: {err}")
always:
    show("Done!")
```

---

## CLI, Compiler, Debugger & KIDDO Studio IDE

```bash
# Run any .kid source file (or compiled .kidc bytecode file)
kiddo hello.kid

# Compile & execute on the Phase 4 Stack Bytecode Virtual Machine
kiddo run hello.kid --vm

# Compile to binary .kidc or Zero-Python Self-Contained Windows .exe!
kiddo compile hello.kid -o hello.kidc
kiddo build hello.kid

# Auto-format .kid files & start Language Server (LSP)
kiddo fmt .
kiddo lsp

# Inspect Lexer Tokens, AST, Linear IR, Bytecode, C99, or x86-64 Assembly
kiddo tokens hello.kid
kiddo ast hello.kid
kiddo ir hello.kid
kiddo disasm hello.kid
kiddo native hello.kid --emit-asm

# Launch the Interactive Source-Level Step Debugger
kiddo debug examples/factorial.kid

# Manage KIDDO Packages (colors, algorithms, geometry, testing, ascii_art)
kiddo pkg search
kiddo pkg install algorithms

# Launch KIDDO Studio (Dedicated Dark Modern Desktop IDE)
kiddo ide

# Check for & install new KIDDO language releases
kiddo upgrade
```

---

## Architecture Overview

```text
.kid Source ─► Lexer (INDENT/DEDENT & {expr} Interpolation)
            ─► Recursive-Descent Parser ─► Typed AST
                  ├──► Tree-Walk Interpreter & Interactive Step Debugger
                  └──► Linear IR ─► Multi-Pass Optimizer (-O1)
                                 ├──► Bytecode Codegen (.kidc) ─► KIDDO Stack VM ─► Standalone .exe
                                 └──► Experimental Native C99 / x86-64 ASM Explorer
```

- Language Grammar & Specification: [`SPEC.md`](SPEC.md)
- Compiler & VM Design: [`COMPILER_ARCHITECTURE.md`](COMPILER_ARCHITECTURE.md)
- Engineering Roadmap: [`ROADMAP.md`](ROADMAP.md)
- Contributing Guide: [`CONTRIBUTING.md`](CONTRIBUTING.md)

---

## License & Code Signing

Released under the [MIT License](LICENSE). Created by **Arijit Chakraborty** ([@lonewolfFSD](https://github.com/lonewolfFSD)).

Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

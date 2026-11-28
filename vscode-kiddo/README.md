# KIDDO Language Support (`.kid`)

Official Visual Studio Code extension for the **KIDDO Programming Language** — *Read it like English. Run anything for real.*

## Features
- **Custom File Icons** for `.kid` source files and `.kidc` compiled bytecode files.
- **Full Syntax Highlighting** for KIDDO keywords, `{...}` string interpolation, `#` & `###` comments, `define` functions, and `blueprint` OOP classes.
- **One-Click Toolbar Actions** in the top-right editor bar:
  - **▶ Run KIDDO File (`F5`)** — executes your `.kid` script in the integrated terminal.
  - **⚡ Run on Bytecode VM** — compiles and executes on the KIDDO Stack Virtual Machine.
  - **🐛 Debug KIDDO File** — launches the interactive source-level Step Debugger.
- **Smart Auto-Indentation & Snippets** (`repeat`, `repeatto`, `repeateach`, `define`, `blueprint`, `choose`, `try`).
- **Context-Aware Autocomplete** for keywords, 55+ built-in functions, and standard library modules (`math`, `files`, `json`, `time`, `web`, `system`, `turtle`, `game`).

## Quick Example (`hello.kid`)

```kiddo
name = ask("Enter your name: ")

repeat 1 to 3:
    show("Hello {name} #{current}!")
```

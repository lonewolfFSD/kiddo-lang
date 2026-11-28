# KIDDO Compiler Architecture (Phase 4)

KIDDO separates **Bytecode Compilation** (production execution of the full dynamic language) from **Native Machine-Code Compilation** (an ahead-of-time exploration milestone).

---

## 1. End-to-End Compilation Pipeline

```text
                       ┌───────────────────────────────────────────────────────────┐
                       │             PRODUCTION BYTECODE PIPELINE                  │
  .kid Source ──► Lexer ──► Parser (AST) ──► Linear IR ──► IR Optimizer (-O1)      │
                                                                 │                 │
                       ┌─────────────────────────────────────────┘                 │
                       ▼                                                           │
               Bytecode Codegen ──► .kidc Binary ──► KIDDO Stack VM ──► Execution  │
                       │                                                           │
                       └──► Standalone Packager (`kiddo build`) ──► Windows .exe   │
                       └───────────────────────────────────────────────────────────┘

                       ┌───────────────────────────────────────────────────────────┐
                       │       EXPERIMENTAL NATIVE AOT MILESTONE (EXPLORATION)     │
               Linear IR (Numeric / Static Subset) ──► C99 / x86-64 ASM Backend    │
                       └───────────────────────────────────────────────────────────┘
```

---

## 2. Bytecode Compiler vs. Native Compiler

| Dimension | KIDDO Bytecode Compiler (`.kidc` + VM) | Native Machine-Code Compiler (Future Milestone) |
| :--- | :--- | :--- |
| **Status** | **Production-ready (100% KIDDO v1.0)** | **Experimental Explorer (`--emit-c`, `--emit-asm`)** |
| **Target** | Portable KIDDO Stack VM ISA (`.kidc`) | Host CPU ISA (x86-64 / ARM64) or C99 AOT |
| **Typing** | Full dynamic typing (`Number`, `Text`, `List`, `Map`, `Blueprint`) | Static numeric subset today; requires type inference / NaN-boxing for full language |
| **Memory** | Managed by host VM heap & lexical environments | Requires native Garbage Collector / Reference Counting runtime |
| **Portability** | Compile once to `.kidc`, run anywhere KIDDO VM runs | OS & CPU architecture specific (Windows PE, Linux ELF, macOS Mach-O) |
| **Distribution** | `.kidc` bytecode files **or** bundled standalone `.exe` / `.pyz` | Direct OS-native binary without embedded VM |

---

## 3. Compiler Modules (`kiddo/compiler/`)

1. **`ir.py` (AST → Linear Intermediate Representation)**
   - Lowers nested expressions, `{...}` string interpolation, short-circuit logic, inclusive slicing, all 5 `repeat` loops, `choose`/`when`, functions, `blueprint` classes, and `try`/`catch`/`always` into flat linear basic-block instructions with symbolic labels (`L_loop_start`, `L_else`, etc.).
2. **`optimizer.py` (Multi-Pass IR Optimizer)**
   - **Constant Folding:** Pre-computes constant math (`2 + 3 * 4` → `14`, `2 ^ 10` → `1024`), string concatenations, boolean logic, and comparisons at compile time while preserving runtime traps like `10 / 0`.
   - **Algebraic Identities:** Simplifies numeric-safe identities (`x - 0` → `x`, `x / 1` → `x`, `x ^ 1` → `x`) without breaking dynamic `Text + Number` coercions.
   - **Dead Branch & Unreachable Code Elimination:** Folds `if true:` / `if false:` branches and strips dead instructions after `RETURN`, `FAIL`, and unconditional `JUMP`s.
   - **Peephole & Jump Threading:** Fuses `UNARY not` + `JUMP_IF_FALSE` → `JUMP_IF_TRUE`, removes `CONST; POP` no-ops, Thread-chains `JUMP L1 -> L2`, and strips fallthrough jumps.
3. **`bytecode.py` & `codegen.py` (Bytecode ISA & `.kidc` Binary Format)**
   - Resolves symbolic IR labels into integer instruction offsets, builds deduplicated constant pools, attaches source line tables for accurate runtime error carets, and serializes `.kidc` files (`KIDC\x01` binary header + zlib-compressed payload).
4. **`vm.py` (KIDDO Stack Virtual Machine)**
   - Executes `CodeChunk` bytecode using an operand stack, call frame stack (`VMFrame`), per-frame `current` loop stacks, and structured exception handler tables.
5. **`packager.py` (Standalone Executable Builder)**
   - Compiles `.kid` → optimized `.kidc`, bundles the VM runtime + bytecode payload, and builds standalone executables (`.exe` on Windows via `csc.exe`, plus portable `.pyz` archives).
6. **`native_explorer.py` (Native Machine-Code Exploration)**
   - Translates KIDDO IR for numeric/function/loop workloads into human-readable **x86-64 assembly** (`--emit-asm`) and **portable C99** (`--emit-c`, auto-compiling via `gcc`/`clang` when installed).

"""
Experimental Native Machine-Code Compilation Explorer (Future Milestone Preview).

Distinguishes KIDDO's production Bytecode Compiler + VM (which supports 100% of dynamic
KIDDO v1.0) from ahead-of-time Native Machine-Code compilation by lowering numeric/control
workloads to portable C99 and commented x86-64 Intel-syntax assembly.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Optional

from kiddo import ast_nodes as ast
from kiddo.compiler.ir import IRFunction, IRLowerer, IRModule
from kiddo.compiler.optimizer import optimize_ir
from kiddo.parser import Parser
from kiddo.runtime import is_number


# ============================================================================
# 1. Experimental x86-64 Assembly Projection (from Optimized KIDDO IR)
# ============================================================================

DYNAMIC_ONLY_IR_OPS = {
    "BUILD_LIST",
    "BUILD_MAP",
    "INDEX_GET",
    "INDEX_SET",
    "SLICE_GET",
    "MEMBER_GET",
    "MEMBER_SET",
    "MAKE_BLUEPRINT",
    "LOAD_ME",
    "SETUP_TRY",
    "IMPORT_USE",
    "IMPORT_FROM",
}


def emit_x86_64_asm(source: str, filename: str = "<stdin>") -> str:
    """Project optimized KIDDO IR into educational x86-64 Intel-syntax assembly."""
    program = Parser.from_source(source, filename).parse_program()
    ir_mod = IRLowerer(filename).lower_program(program)
    optimize_ir(ir_mod)

    unsupported: set[str] = set()
    for fn in [ir_mod.entry, *ir_mod.functions]:
        for ins in fn.instructions:
            if ins.op in DYNAMIC_ONLY_IR_OPS:
                unsupported.add(ins.op)

    lines: list[str] = [
        "; =============================================================================",
        f"; KIDDO EXPERIMENTAL NATIVE x86-64 CODEGEN EXPLORER ({filename})",
        "; Note: Production KIDDO runs via the Bytecode Compiler (.kidc) + Stack VM.",
        "; Full native AOT compilation is a future milestone requiring NaN-boxing & GC.",
        "; =============================================================================",
        "default rel",
        "extern kiddo_rt_show_int, kiddo_rt_show_str, kiddo_rt_ask_int",
        "",
        "section .text",
        "global kiddo_main",
    ]

    if unsupported:
        lines.append(
            f"; [Native Milestone Note] Dynamic ops requiring future runtime box/GC: {', '.join(sorted(unsupported))}"
        )

    _emit_fn_asm(ir_mod.entry, "kiddo_main", lines)
    for idx, fn in enumerate(ir_mod.functions):
        safe_name = f"kiddo_fn_{idx}_{_sanitize_sym(fn.name)}"
        _emit_fn_asm(fn, safe_name, lines)

    return "\n".join(lines) + "\n"


def _emit_fn_asm(fn: IRFunction, sym_name: str, out: list[str]) -> None:
    # Collect local variable slots (8 bytes each on RBP stack frame)
    var_slots: dict[str, int] = {}
    for p in fn.params:
        if p.name not in var_slots:
            var_slots[p.name] = (len(var_slots) + 1) * 8
    for ins in fn.instructions:
        if ins.op in ("LOAD_VAR", "STORE_VAR") and isinstance(ins.arg, str):
            if ins.arg not in var_slots:
                var_slots[ins.arg] = (len(var_slots) + 1) * 8

    # Keep 16-byte stack alignment
    frame_bytes = ((len(var_slots) + 2) * 8 + 15) & ~15

    out.append("")
    out.append(f"{sym_name}:")
    out.append("    push rbp")
    out.append("    mov rbp, rsp")
    if frame_bytes > 0:
        out.append(f"    sub rsp, {frame_bytes}")

    # Spill up to 4 Win64 / SysV register args into local slots
    arg_regs = ["rcx", "rdx", "r8", "r9"]
    for idx, p in enumerate(fn.params[:4]):
        out.append(f"    mov [rbp - {var_slots[p.name]}], {arg_regs[idx]}  ; param {p.name}")

    for ins in fn.instructions:
        op, arg = ins.op, ins.arg
        if op == "LABEL":
            out.append(f".{arg}:")
        elif op == "CONST":
            if is_number(arg) and isinstance(arg, int):
                out.append(f"    push {arg}")
            elif arg is True:
                out.append("    push 1  ; true")
            elif arg is False or arg is None:
                out.append("    push 0  ; false/nothing")
            else:
                out.append(f"    ; const {arg!r} (boxed literal)")
                out.append("    push 0")
        elif op == "POP":
            out.append("    add rsp, 8")
        elif op == "LOAD_VAR":
            slot = var_slots.get(str(arg))
            if slot is not None:
                out.append(f"    push qword [rbp - {slot}]  ; load {arg}")
            else:
                out.append(f"    ; builtin symbol '{arg}'")
                out.append("    push 0")
        elif op == "STORE_VAR":
            slot = var_slots[str(arg)]
            out.append("    pop rax")
            out.append(f"    mov [rbp - {slot}], rax  ; store {arg}")
        elif op in ("PUSH_CURRENT", "SET_CURRENT"):
            out.append("    pop r12  ; current loop register")
        elif op == "LOAD_CURRENT":
            out.append("    push r12  ; load current")
        elif op == "POP_CURRENT":
            out.append("    ; end current scope")
        elif op == "BINARY":
            out.append("    pop rbx")
            out.append("    pop rax")
            if arg == "+":
                out.append("    add rax, rbx")
            elif arg == "-":
                out.append("    sub rax, rbx")
            elif arg == "*":
                out.append("    imul rax, rbx")
            elif arg in ("/", "//"):
                out.append("    cqo")
                out.append("    idiv rbx")
            elif arg == "%":
                out.append("    cqo")
                out.append("    idiv rbx")
                out.append("    mov rax, rdx")
            elif arg in ("==", "!=", "<", "<=", ">", ">="):
                cc = {"==": "sete", "!=": "setne", "<": "setl", "<=": "setle", ">": "setg", ">=": "setge"}[arg]
                out.append("    cmp rax, rbx")
                out.append(f"    {cc} al")
                out.append("    movzx rax, al")
            else:
                out.append(f"    ; runtime helper for binary '{arg}'")
            out.append("    push rax")
        elif op == "UNARY":
            out.append("    pop rax")
            if arg == "-":
                out.append("    neg rax")
            elif arg == "not":
                out.append("    test rax, rax")
                out.append("    sete al")
                out.append("    movzx rax, al")
            out.append("    push rax")
        elif op == "JUMP":
            out.append(f"    jmp .{arg}")
        elif op == "JUMP_IF_FALSE":
            out.append("    pop rax")
            out.append("    test rax, rax")
            out.append(f"    jz .{arg}")
        elif op == "JUMP_IF_TRUE":
            out.append("    pop rax")
            out.append("    test rax, rax")
            out.append(f"    jnz .{arg}")
        elif op == "CALL":
            pos_count, _ = arg
            for r_idx in range(min(pos_count, 4) - 1, -1, -1):
                out.append(f"    pop {arg_regs[r_idx]}")
            if pos_count > 4:
                out.append(f"    add rsp, {(pos_count - 4) * 8}")
            out.append("    pop rax  ; callee")
            out.append("    call kiddo_rt_show_int  ; (or resolved target)")
            out.append("    push rax")
        elif op == "RETURN":
            out.append("    pop rax")
            out.append("    mov rsp, rbp")
            out.append("    pop rbp")
            out.append("    ret")
        else:
            out.append(f"    ; [IR] {op} {arg if arg is not None else ''}".rstrip())


# ============================================================================
# 2. Experimental C99 AOT Transpiler (Numeric & Control-Flow Subset)
# ============================================================================

class C99Transpiler:
    """Translates KIDDO's numeric/loop/function subset to standalone portable C99."""

    def __init__(self) -> None:
        self.func_defs: list[str] = []
        self._loop_id = 0

    def transpile(self, source: str, filename: str = "<stdin>") -> str:
        program = Parser.from_source(source, filename).parse_program()
        main_vars: set[str] = set()
        body_lines: list[str] = []

        for stmt in program.statements:
            if isinstance(stmt, ast.FuncDefStmt):
                self._emit_func(stmt)
            else:
                self._emit_stmt(stmt, body_lines, main_vars, indent=1)

        header = [
            "/* Experimental KIDDO -> C99 Native Exploration Output */",
            "#include <stdio.h>",
            "#include <stdint.h>",
            "#include <math.h>",
            "",
            "static int64_t kiddo_ask_int(const char* prompt) {",
            "    int64_t val = 0;",
            '    if (prompt && *prompt) { printf("%s", prompt); fflush(stdout); }',
            '    if (scanf("%lld", &val) != 1) { return 0; }',
            "    return val;",
            "}",
            "",
            "static int64_t kiddo_ipow(int64_t base, int64_t exp) {",
            "    int64_t res = 1;",
            "    while (exp > 0) { if (exp & 1) res *= base; base *= base; exp >>= 1; }",
            "    return res;",
            "}",
            "",
        ]
        header.extend(self.func_defs)
        header.append("int main(void) {")
        if main_vars:
            decls = ", ".join(f"{v} = 0" for v in sorted(main_vars))
            header.append(f"    int64_t {decls};")
        header.extend(body_lines)
        header.append("    return 0;")
        header.append("}")
        return "\n".join(header) + "\n"

    def _emit_func(self, fn: ast.FuncDefStmt) -> None:
        local_vars: set[str] = set()
        param_names = {p.name for p in fn.params}
        lines: list[str] = []
        for s in fn.body:
            self._emit_stmt(s, lines, local_vars, indent=1, param_names=param_names)
        params_c = ", ".join(f"int64_t {_sanitize_sym(p.name)}" for p in fn.params) or "void"
        out = [f"static int64_t {_sanitize_sym(fn.name)}({params_c}) {{"]
        extra_locals = local_vars - param_names
        if extra_locals:
            decls = ", ".join(f"{v} = 0" for v in sorted(extra_locals))
            out.append(f"    int64_t {decls};")
        out.extend(lines)
        out.append("    return 0;")
        out.append("}\n")
        self.func_defs.append("\n".join(out))

    def _emit_stmt(
        self,
        stmt: ast.Stmt,
        out: list[str],
        declared: set[str],
        indent: int,
        param_names: Optional[set[str]] = None,
        cur_var: str = "_current",
    ) -> None:
        pad = "    " * indent
        pnames = param_names or set()

        if isinstance(stmt, ast.AssignStmt) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Identifier):
            vname = _sanitize_sym(stmt.targets[0].name)
            if vname not in pnames:
                declared.add(vname)
            rhs = self._emit_expr(stmt.value, cur_var)
            c_op = "=" if stmt.op == "=" else stmt.op
            out.append(f"{pad}{vname} {c_op} {rhs};")
            return

        if isinstance(stmt, ast.ExprStmt) and isinstance(stmt.expr, ast.CallExpr) and isinstance(stmt.expr.callee, ast.Identifier) and stmt.expr.callee.name == "show":
            fmt_parts: list[str] = []
            c_args: list[str] = []
            for arg in stmt.expr.args:
                if isinstance(arg.value, ast.Literal) and isinstance(arg.value.value, str):
                    escaped = arg.value.value.replace("\\", "\\\\").replace('"', '\\"')
                    fmt_parts.append("%s")
                    c_args.append(f'"{escaped}"')
                else:
                    fmt_parts.append("%lld")
                    c_args.append(f"(long long)({self._emit_expr(arg.value, cur_var)})")
            fmt_str = " ".join(fmt_parts) + "\\n"
            args_joined = (", " + ", ".join(c_args)) if c_args else ""
            out.append(f'{pad}printf("{fmt_str}"{args_joined});')
            return

        if isinstance(stmt, ast.ExprStmt):
            out.append(f"{pad}(void)({self._emit_expr(stmt.expr, cur_var)});")
            return

        if isinstance(stmt, ast.IfStmt):
            for idx, br in enumerate(stmt.branches):
                kw = "if" if idx == 0 else "else if"
                out.append(f"{pad}{kw} ({self._emit_expr(br.condition, cur_var)}) {{")
                for sub in br.body:
                    self._emit_stmt(sub, out, declared, indent + 1, pnames, cur_var)
                out.append(f"{pad}}}")
            if stmt.else_body is not None:
                out.append(f"{pad}else {{")
                for sub in stmt.else_body:
                    self._emit_stmt(sub, out, declared, indent + 1, pnames, cur_var)
                out.append(f"{pad}}}")
            return

        if isinstance(stmt, ast.RepeatTimesStmt):
            self._loop_id += 1
            lv = _sanitize_sym(stmt.alias) if stmt.alias else f"_cur_{self._loop_id}"
            cnt = self._emit_expr(stmt.count, cur_var)
            out.append(f"{pad}for (int64_t {lv} = 1, _lim_{self._loop_id} = ({cnt}); {lv} <= _lim_{self._loop_id}; ++{lv}) {{")
            for sub in stmt.body:
                self._emit_stmt(sub, out, declared, indent + 1, pnames | {lv}, lv)
            out.append(f"{pad}}}")
            return

        if isinstance(stmt, ast.RepeatRangeStmt):
            self._loop_id += 1
            lid = self._loop_id
            lv = _sanitize_sym(stmt.alias) if stmt.alias else f"_cur_{lid}"
            s_c = self._emit_expr(stmt.start, cur_var)
            e_c = self._emit_expr(stmt.end, cur_var)
            st_c = self._emit_expr(stmt.step, cur_var) if stmt.step else "1"
            out.append(
                f"{pad}for (int64_t {lv} = ({s_c}), _end_{lid} = ({e_c}), _stp_{lid} = ({st_c}); "
                f"(_stp_{lid} > 0 ? {lv} <= _end_{lid} : {lv} >= _end_{lid}); {lv} += _stp_{lid}) {{"
            )
            for sub in stmt.body:
                self._emit_stmt(sub, out, declared, indent + 1, pnames | {lv}, lv)
            out.append(f"{pad}}}")
            return

        if isinstance(stmt, ast.RepeatWhileStmt):
            out.append(f"{pad}while ({self._emit_expr(stmt.condition, cur_var)}) {{")
            for sub in stmt.body:
                self._emit_stmt(sub, out, declared, indent + 1, pnames, cur_var)
            out.append(f"{pad}}}")
            return

        if isinstance(stmt, ast.RepeatForeverStmt):
            out.append(f"{pad}while (1) {{")
            for sub in stmt.body:
                self._emit_stmt(sub, out, declared, indent + 1, pnames, cur_var)
            out.append(f"{pad}}}")
            return

        if isinstance(stmt, ast.StopStmt):
            out.append(f"{pad}break;")
            return

        if isinstance(stmt, ast.SkipStmt):
            out.append(f"{pad}continue;")
            return

        if isinstance(stmt, ast.ReturnStmt):
            val_c = self._emit_expr(stmt.value, cur_var) if stmt.value is not None else "0"
            out.append(f"{pad}return {val_c};")
            return

        out.append(f"{pad}/* [Unsupported in numeric C99 subset: {type(stmt).__name__}] */")

    def _emit_expr(self, expr: ast.Expr, cur_var: str) -> str:
        if isinstance(expr, ast.Literal):
            if expr.value is True:
                return "1"
            if expr.value is False or expr.value is None:
                return "0"
            if is_number(expr.value):
                return str(int(expr.value)) if isinstance(expr.value, int) else str(expr.value)
            if isinstance(expr.value, str):
                esc = expr.value.replace("\\", "\\\\").replace('"', '\\"')
                return f'"{esc}"'
        if isinstance(expr, ast.Identifier):
            return _sanitize_sym(expr.name)
        if isinstance(expr, ast.CurrentExpr):
            return cur_var
        if isinstance(expr, ast.UnaryOp):
            c_op = "!" if expr.op == "not" else "-"
            return f"({c_op}{self._emit_expr(expr.operand, cur_var)})"
        if isinstance(expr, ast.BinaryOp):
            l_c = self._emit_expr(expr.left, cur_var)
            r_c = self._emit_expr(expr.right, cur_var)
            if expr.op == "^":
                return f"kiddo_ipow({l_c}, {r_c})"
            if expr.op == "//":
                return f"({l_c} / {r_c})"
            op_map = {"and": "&&", "or": "||"}
            c_op = op_map.get(expr.op, expr.op)
            return f"({l_c} {c_op} {r_c})"
        if isinstance(expr, ast.CallExpr) and isinstance(expr.callee, ast.Identifier):
            if expr.callee.name == "ask":
                prompt_c = self._emit_expr(expr.args[0].value, cur_var) if expr.args else '""'
                return f"kiddo_ask_int({prompt_c})"
            args_c = ", ".join(self._emit_expr(a.value, cur_var) for a in expr.args)
            return f"{_sanitize_sym(expr.callee.name)}({args_c})"
        return "0 /* dynamic expr */"


def emit_c99(source: str, filename: str = "<stdin>") -> str:
    return C99Transpiler().transpile(source, filename)


def find_native_c_compiler() -> Optional[str]:
    for cand in ("gcc", "clang", "cl"):
        found = shutil.which(cand)
        if found:
            return found
    return None


def try_compile_c99(c_source: str, out_exe: Path) -> tuple[bool, str]:
    cc = find_native_c_compiler()
    if cc is None:
        return False, "No native C compiler (gcc/clang/cl) detected on PATH."
    c_file = out_exe.with_suffix(".c")
    c_file.write_text(c_source, encoding="utf-8")
    cmd = [cc, str(c_file), "-O2", "-o", str(out_exe)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    return (res.returncode == 0), (res.stdout + res.stderr).strip()


def _sanitize_sym(name: str) -> str:
    cleaned = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in name)
    if cleaned in ("main", "int", "float", "double", "return", "for", "while", "switch"):
        return f"k_{cleaned}"
    return cleaned

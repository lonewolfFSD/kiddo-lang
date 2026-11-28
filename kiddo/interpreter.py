"""Tree-Walking AST Interpreter for KIDDO v1.0 (Phase 3 Full Feature Set)."""

from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Any, Callable, Optional

from kiddo import ast_nodes as ast
from kiddo.environment import Environment
from kiddo.errors import (
    KiddoArgumentError,
    KiddoError,
    KiddoIndexError,
    KiddoMathError,
    KiddoNameError,
    KiddoRuntimeError,
    KiddoTypeError,
    StackFrame,
    suggest_identifier,
)
from kiddo.parser import Parser
from kiddo.py_bridge import (
    KiddoPyCallable,
    KiddoPyObject,
    get_py_member,
    invoke_py_callable,
    is_python_module_available,
    kiddo_to_py,
    load_python_module,
    py_to_kiddo,
    set_py_member,
)
from kiddo.runtime import (
    KiddoBlueprint,
    KiddoBuiltin,
    KiddoFunction,
    KiddoInstance,
    KiddoModule,
    KiddoType,
    _ReturnSignal,
    _SkipSignal,
    _StopSignal,
    format_value,
    is_number,
    is_truthy,
    kiddo_equals,
    kiddo_type_name,
    normalize_number,
)
from kiddo.tokens import SourceSpan

MAX_CALL_DEPTH = 800
# Ensure Python's C stack never overflows before KIDDO's friendly MAX_CALL_DEPTH triggers
if sys.getrecursionlimit() < 6500:
    sys.setrecursionlimit(6500)


class Interpreter:
    """Executes KIDDO AST programs with lexical scoping, OOP, methods, modules, and tracing."""

    def __init__(
        self,
        output_fn: Optional[Callable[[str], None]] = None,
        input_fn: Optional[Callable[[str], str]] = None,
        trace: bool = False,
        base_dir: Optional[Path] = None,
    ) -> None:
        self.output_fn: Callable[[str], None] = output_fn if output_fn is not None else print
        self.input_fn: Callable[[str], str] = input_fn if input_fn is not None else input
        self.trace = trace
        self.base_dir = base_dir or Path.cwd()

        self.sources: dict[str, str] = {}
        self.globals = Environment(is_root=True)
        self._current_stack: list[Any] = []
        self._me_stack: list[KiddoInstance] = []
        self._call_stack: list[StackFrame] = []
        self._loop_depth: int = 0
        self._module_cache: dict[str, KiddoModule] = {}
        self._loading_modules: set[str] = set()
        self.last_error_info: Optional[dict[str, Any]] = None
        self.debug_hook: Optional[Callable[[ast.Stmt, Environment, "Interpreter"], None]] = None
        self.debugger: Any = None

        from kiddo.builtins import install_prelude
        install_prelude(self.globals, self)

    def run_source(self, source: str, filename: str = "<stdin>") -> Any:
        self.sources[filename] = source
        program = Parser.from_source(source, filename).parse_program()
        return self.execute_program(program)

    def execute_program(self, program: ast.Program, env: Optional[Environment] = None) -> Any:
        target_env = env if env is not None else self.globals
        last_val: Any = None
        try:
            for stmt in program.statements:
                last_val = self._exec_stmt(stmt, target_env)
        except _ReturnSignal as sig:
            raise KiddoRuntimeError(
                "'return' can only be used inside a 'define' function.",
                span=program.span,
                hint="Put 'return' inside a function body.",
            ) from sig
        except _StopSignal as sig:
            raise KiddoRuntimeError(
                "'stop' can only be used inside a 'repeat' loop.",
                span=program.span,
                hint="Use 'stop' inside a 'repeat' block to exit the loop.",
            ) from sig
        except _SkipSignal as sig:
            raise KiddoRuntimeError(
                "'skip' can only be used inside a 'repeat' loop.",
                span=program.span,
                hint="Use 'skip' inside a 'repeat' block to jump to the next iteration.",
            ) from sig
        return last_val

    def _trace_log(self, span: SourceSpan, detail: str) -> None:
        if self.trace:
            self.output_fn(f"[TRACE {span.filename}:{span.line}] {detail}")

    def _attach_stack(self, err: KiddoError) -> KiddoError:
        if not err.stack and self._call_stack:
            err.stack = list(self._call_stack)
        return err

    # ========================================================================
    # Statement Execution
    # ========================================================================

    def _exec_block(self, stmts: list[ast.Stmt], env: Environment) -> None:
        for stmt in stmts:
            self._exec_stmt(stmt, env)

    def _exec_stmt(self, stmt: ast.Stmt, env: Environment) -> Any:
        if self.debug_hook is not None:
            self.debug_hook(stmt, env, self)
        try:
            if isinstance(stmt, ast.ExprStmt):
                self._trace_log(stmt.span, f"eval {type(stmt.expr).__name__}")
                return self._eval(stmt.expr, env)

            if isinstance(stmt, ast.AssignStmt):
                self._exec_assign(stmt, env)
                return None

            if isinstance(stmt, ast.IfStmt):
                for branch in stmt.branches:
                    cond_val = self._eval(branch.condition, env)
                    self._trace_log(branch.span, f"if -> {is_truthy(cond_val)}")
                    if is_truthy(cond_val):
                        self._exec_block(branch.body, env)
                        return None
                if stmt.else_body is not None:
                    self._trace_log(stmt.span, "else branch")
                    self._exec_block(stmt.else_body, env)
                return None

            if isinstance(stmt, ast.ChooseStmt):
                subj = self._eval(stmt.subject, env)
                self._trace_log(stmt.span, f"choose {format_value(subj, quote_strings=True)}")
                for branch in stmt.branches:
                    for opt_expr in branch.values:
                        if kiddo_equals(subj, self._eval(opt_expr, env)):
                            self._exec_block(branch.body, env)
                            return None
                if stmt.otherwise_body is not None:
                    self._exec_block(stmt.otherwise_body, env)
                return None

            if isinstance(stmt, ast.RepeatTimesStmt):
                self._exec_repeat_times(stmt, env)
                return None

            if isinstance(stmt, ast.RepeatRangeStmt):
                self._exec_repeat_range(stmt, env)
                return None

            if isinstance(stmt, ast.RepeatWhileStmt):
                self._exec_repeat_while(stmt, env)
                return None

            if isinstance(stmt, ast.RepeatForeverStmt):
                self._exec_repeat_forever(stmt, env)
                return None

            if isinstance(stmt, ast.RepeatEachStmt):
                self._exec_repeat_each(stmt, env)
                return None

            if isinstance(stmt, ast.StopStmt):
                if self._loop_depth == 0:
                    raise KiddoRuntimeError(
                        "'stop' can only be used inside a 'repeat' loop.",
                        span=stmt.span,
                        hint="Move 'stop' inside a 'repeat' block.",
                    )
                self._trace_log(stmt.span, "stop loop")
                raise _StopSignal()

            if isinstance(stmt, ast.SkipStmt):
                if self._loop_depth == 0:
                    raise KiddoRuntimeError(
                        "'skip' can only be used inside a 'repeat' loop.",
                        span=stmt.span,
                        hint="Move 'skip' inside a 'repeat' block.",
                    )
                self._trace_log(stmt.span, "skip iteration")
                raise _SkipSignal()

            if isinstance(stmt, ast.FuncDefStmt):
                fn = KiddoFunction(
                    name=stmt.name,
                    params=stmt.params,
                    body=stmt.body,
                    closure=env,
                )
                env.define(stmt.name, fn)
                self._trace_log(stmt.span, f"defined function '{stmt.name}'")
                return fn

            if isinstance(stmt, ast.BlueprintDefStmt):
                return self._exec_blueprint_def(stmt, env)

            if isinstance(stmt, ast.ReturnStmt):
                val = self._eval(stmt.value, env) if stmt.value is not None else None
                self._trace_log(stmt.span, f"return {format_value(val, quote_strings=True)}")
                raise _ReturnSignal(val)

            if isinstance(stmt, ast.FailStmt):
                msg_val = self._eval(stmt.message, env)
                raise KiddoRuntimeError(format_value(msg_val), span=stmt.span)

            if isinstance(stmt, ast.TryStmt):
                self._exec_try(stmt, env)
                return None

            if isinstance(stmt, ast.UseStmt):
                self._exec_use(stmt, env)
                return None

            if isinstance(stmt, ast.FromUseStmt):
                self._exec_from_use(stmt, env)
                return None

            raise KiddoRuntimeError(f"Unsupported statement node: {type(stmt).__name__}", span=stmt.span)
        except KiddoError as err:
            raise self._attach_stack(err)

    def _exec_assign(self, stmt: ast.AssignStmt, env: Environment) -> None:
        rhs = self._eval(stmt.value, env)

        if len(stmt.targets) > 1:
            if not isinstance(rhs, (list, str)):
                raise KiddoTypeError(
                    f"Cannot unpack {kiddo_type_name(rhs)} into {len(stmt.targets)} variables.",
                    span=stmt.span,
                    hint="Right side of 'a, b = ...' must be a List (or Text) with matching length.",
                )
            if len(rhs) != len(stmt.targets):
                raise KiddoRuntimeError(
                    f"Expected {len(stmt.targets)} values to unpack, but got {len(rhs)}.",
                    span=stmt.span,
                )
            for target, item in zip(stmt.targets, rhs):
                self._assign_single_target(target, "=", item, env, stmt.span)
            return

        self._assign_single_target(stmt.targets[0], stmt.op, rhs, env, stmt.span)

    def _assign_single_target(
        self,
        target: ast.Expr,
        op: str,
        rhs: Any,
        env: Environment,
        span: SourceSpan,
    ) -> None:
        if isinstance(target, ast.Identifier):
            if op == "=":
                final_val = rhs
            else:
                cur_val = env.get(target.name, target.span)
                final_val = self._apply_binary_op(op[:-1], cur_val, rhs, span)
            env.assign(target.name, final_val)
            self._trace_log(span, f"{target.name} = {format_value(final_val, quote_strings=True)}")
            return

        if isinstance(target, ast.IndexExpr):
            container = self._eval(target.target, env)
            idx = self._eval(target.index, env)
            if isinstance(container, list):
                i = self._resolve_list_index(container, idx, target.index.span)
                final_val = rhs if op == "=" else self._apply_binary_op(op[:-1], container[i], rhs, span)
                container[i] = final_val
                self._trace_log(span, f"[{i}] = {format_value(final_val, quote_strings=True)}")
                return
            if isinstance(container, dict):
                self._validate_map_key(idx, target.index.span)
                if op != "=" and idx not in container:
                    raise KiddoIndexError(f"Key {format_value(idx, quote_strings=True)} not found in Map.", span=target.index.span)
                final_val = rhs if op == "=" else self._apply_binary_op(op[:-1], container[idx], rhs, span)
                container[idx] = final_val
                return
            if isinstance(container, KiddoPyObject):
                py_idx = kiddo_to_py(idx, runtime=self, span=target.index.span)
                try:
                    final_val = rhs if op == "=" else self._apply_binary_op(op[:-1], py_to_kiddo(container.obj[py_idx]), rhs, span)
                    container.obj[py_idx] = kiddo_to_py(final_val, runtime=self, span=span)
                except Exception as exc:
                    raise KiddoRuntimeError(f"Python index assignment failed: {exc}", span=span) from exc
                return
            raise KiddoTypeError(
                f"Cannot assign by index on {kiddo_type_name(container)} (Note: Text is immutable).",
                span=target.span,
            )

        if isinstance(target, ast.MemberExpr):
            obj = self._eval(target.target, env)
            if isinstance(obj, KiddoInstance):
                if op != "=" and target.member not in obj.fields:
                    raise KiddoNameError(f"'{obj.blueprint.name}' has no property '{target.member}' yet.", span=target.span)
                final_val = rhs if op == "=" else self._apply_binary_op(op[:-1], obj.fields[target.member], rhs, span)
                obj.fields[target.member] = final_val
                self._trace_log(span, f"{obj.blueprint.name}.{target.member} = {format_value(final_val, quote_strings=True)}")
                return
            if isinstance(obj, dict):
                if op != "=" and target.member not in obj:
                    raise KiddoIndexError(f"Map has no key '{target.member}'.", span=target.span)
                final_val = rhs if op == "=" else self._apply_binary_op(op[:-1], obj[target.member], rhs, span)
                obj[target.member] = final_val
                return
            if isinstance(obj, KiddoPyObject):
                final_val = rhs if op == "=" else self._apply_binary_op(op[:-1], get_py_member(obj, target.member, target.span), rhs, span)
                set_py_member(obj, target.member, final_val, self, target.span)
                return
            raise KiddoTypeError(
                f"Cannot set property '.{target.member}' on {kiddo_type_name(obj)}.",
                span=target.span,
            )

        raise KiddoRuntimeError("Invalid assignment target.", span=span)

    # ========================================================================
    # Loops
    # ========================================================================

    def _exec_repeat_times(self, stmt: ast.RepeatTimesStmt, env: Environment) -> None:
        cnt_val = self._eval(stmt.count, env)
        if not is_number(cnt_val) or (isinstance(cnt_val, float) and not cnt_val.is_integer()):
            raise KiddoTypeError(
                f"'repeat ... times' requires a whole Number, got {kiddo_type_name(cnt_val)} ({format_value(cnt_val)}).",
                span=stmt.count.span,
            )
        total = int(cnt_val)
        if total <= 0:
            return

        self._loop_depth += 1
        self._current_stack.append(1)
        try:
            for i in range(1, total + 1):
                self._current_stack[-1] = i
                if stmt.alias:
                    env.assign(stmt.alias, i)
                self._trace_log(stmt.span, f"repeat times current={i}/{total}")
                try:
                    self._exec_block(stmt.body, env)
                except _SkipSignal:
                    continue
                except _StopSignal:
                    break
        finally:
            self._current_stack.pop()
            self._loop_depth -= 1

    def _exec_repeat_range(self, stmt: ast.RepeatRangeStmt, env: Environment) -> None:
        start_val = self._eval(stmt.start, env)
        end_val = self._eval(stmt.end, env)
        step_val = self._eval(stmt.step, env) if stmt.step is not None else 1

        for label, val, sp in (
            ("start", start_val, stmt.start.span),
            ("end", end_val, stmt.end.span),
            ("step", step_val, stmt.step.span if stmt.step else stmt.span),
        ):
            if not is_number(val):
                raise KiddoTypeError(
                    f"Range {label} must be a Number, got {kiddo_type_name(val)}.",
                    span=sp,
                )

        if step_val == 0:
            raise KiddoMathError(
                "Loop 'step' cannot be 0 (the loop would never move!).",
                span=stmt.step.span if stmt.step else stmt.span,
                hint="Use a positive step (like 2) to count up, or a negative step (like -1) to count down.",
            )

        cur = normalize_number(start_val)
        end_n = normalize_number(end_val)
        step_n = normalize_number(step_val)

        self._loop_depth += 1
        self._current_stack.append(cur)
        try:
            while (cur <= end_n) if step_n > 0 else (cur >= end_n):
                self._current_stack[-1] = cur
                if stmt.alias:
                    env.assign(stmt.alias, cur)
                self._trace_log(stmt.span, f"repeat range current={cur}")
                try:
                    self._exec_block(stmt.body, env)
                except _SkipSignal:
                    pass
                except _StopSignal:
                    break
                cur = normalize_number(cur + step_n)
        finally:
            self._current_stack.pop()
            self._loop_depth -= 1

    def _exec_repeat_while(self, stmt: ast.RepeatWhileStmt, env: Environment) -> None:
        self._loop_depth += 1
        try:
            while is_truthy(self._eval(stmt.condition, env)):
                self._trace_log(stmt.span, "repeat while -> true")
                try:
                    self._exec_block(stmt.body, env)
                except _SkipSignal:
                    continue
                except _StopSignal:
                    break
        finally:
            self._loop_depth -= 1

    def _exec_repeat_forever(self, stmt: ast.RepeatForeverStmt, env: Environment) -> None:
        self._loop_depth += 1
        try:
            while True:
                self._trace_log(stmt.span, "repeat forever")
                try:
                    self._exec_block(stmt.body, env)
                except _SkipSignal:
                    continue
                except _StopSignal:
                    break
        finally:
            self._loop_depth -= 1

    def _exec_repeat_each(self, stmt: ast.RepeatEachStmt, env: Environment) -> None:
        col = self._eval(stmt.iterable, env)
        if isinstance(col, dict):
            items = list(col.items())
            is_map = True
        elif isinstance(col, (list, str)):
            items = list(col)
            is_map = False
        elif isinstance(col, KiddoPyObject):
            try:
                items = [py_to_kiddo(el) for el in col.obj]
                is_map = False
            except TypeError as exc:
                raise KiddoTypeError(
                    f"Python object '{col.py_type_name}' is not iterable in 'repeat each'.",
                    span=stmt.iterable.span,
                ) from exc
        else:
            raise KiddoTypeError(
                f"Cannot iterate over {kiddo_type_name(col)} in 'repeat each'.",
                span=stmt.iterable.span,
                hint="'repeat each' works on Lists, Maps, and Text.",
            )

        self._loop_depth += 1
        self._current_stack.append(1)
        try:
            for idx, entry in enumerate(items, start=1):
                self._current_stack[-1] = idx
                if stmt.var2 is not None:
                    if is_map:
                        k, v = entry
                        env.assign(stmt.var1, k)
                        env.assign(stmt.var2, v)
                    else:
                        env.assign(stmt.var1, idx - 1)
                        env.assign(stmt.var2, entry)
                else:
                    env.assign(stmt.var1, entry[0] if is_map else entry)
                try:
                    self._exec_block(stmt.body, env)
                except _SkipSignal:
                    continue
                except _StopSignal:
                    break
        finally:
            self._current_stack.pop()
            self._loop_depth -= 1

    # ========================================================================
    # Blueprints (OOP), Error Handling & Import System (`use` / `from ... use`)
    # ========================================================================

    def _exec_blueprint_def(self, stmt: ast.BlueprintDefStmt, env: Environment) -> KiddoBlueprint:
        parent_bp: Optional[KiddoBlueprint] = None
        if stmt.parent is not None:
            parent_val = env.get(stmt.parent, stmt.span)
            if not isinstance(parent_val, KiddoBlueprint):
                raise KiddoTypeError(
                    f"'{stmt.parent}' is not a blueprint (got {kiddo_type_name(parent_val)}).",
                    span=stmt.span,
                )
            parent_bp = parent_val

        methods: dict[str, KiddoFunction] = {}
        for m in stmt.methods:
            methods[m.name] = KiddoFunction(
                name=m.name,
                params=m.params,
                body=m.body,
                closure=env,
            )

        bp = KiddoBlueprint(name=stmt.name, parent=parent_bp, methods=methods)
        env.define(stmt.name, bp)
        self._trace_log(stmt.span, f"defined blueprint '{stmt.name}'")
        return bp

    def _exec_try(self, stmt: ast.TryStmt, env: Environment) -> None:
        try:
            self._exec_block(stmt.try_body, env)
        except KiddoError as err:
            self.last_error_info = {
                "kind": err.kind,
                "message": err.message,
                "line": err.span.line if err.span else 0,
                "file": err.span.filename if err.span else "<unknown>",
            }
            if stmt.catch_body is not None:
                if stmt.error_name:
                    env.assign(stmt.error_name, err.message)
                self._trace_log(stmt.span, f"caught error: {err.message}")
                self._exec_block(stmt.catch_body, env)
            else:
                raise
        finally:
            if stmt.always_body is not None:
                self._exec_block(stmt.always_body, env)

    def _resolve_module(self, module_spec: str, is_path: bool, span: SourceSpan) -> tuple[KiddoModule, str]:
        from kiddo.stdlib import AVAILABLE_MODULES, load_builtin_module

        # Explicit Python import: `use "py:datetime" as dt` or `from "py:re" use search`
        if module_spec.startswith("py:"):
            return load_python_module(module_spec, span)

        # Check built-in module first when bare identifier
        if not is_path and module_spec in AVAILABLE_MODULES:
            mod = load_builtin_module(module_spec, self, span)
            return mod, module_spec

        cur_file = Path(span.filename)
        cur_dir = cur_file.parent if cur_file.exists() else self.base_dir
        search_dirs = [cur_dir, self.base_dir, self.base_dir / "lib", self.base_dir / "packages"]

        candidates: list[Path] = []
        for d in search_dirs:
            candidates.append(d / module_spec)
            if not module_spec.endswith(".kid"):
                candidates.append(d / f"{module_spec}.kid")

        target_path: Optional[Path] = None
        for cand in candidates:
            if cand.exists() and cand.is_file():
                target_path = cand.resolve()
                break

        if target_path is None:
            from kiddo.devtools.pkg import find_installed_package_entry
            target_path = find_installed_package_entry(module_spec, [cur_dir, self.base_dir])

        if target_path is None:
            if is_python_module_available(module_spec):
                return load_python_module(module_spec, span)
            if not is_path:
                # Raise unknown built-in module error with stdlib suggestions
                load_builtin_module(module_spec, self, span)
            raise KiddoRuntimeError(
                f"Cannot find KIDDO module file '{module_spec}'.",
                span=span,
                hint=f"Checked '{cur_dir}' and '{self.base_dir}'. Make sure the '.kid' file exists, or use 'py:<module>' for a Python library.",
            )

        cache_key = str(target_path)
        if cache_key in self._loading_modules:
            raise KiddoRuntimeError(
                f"Circular import detected while loading '{target_path.name}'.",
                span=span,
                hint="Avoid having two '.kid' files import each other at the top level.",
            )

        if cache_key not in self._module_cache:
            self._loading_modules.add(cache_key)
            try:
                src = target_path.read_text(encoding="utf-8")
                self.sources[cache_key] = src
                mod_env = Environment(parent=self.globals, is_root=True)
                prog = Parser.from_source(src, cache_key).parse_program()
                self.execute_program(prog, env=mod_env)
                self._module_cache[cache_key] = KiddoModule(name=target_path.stem, exports=dict(mod_env.values))
            finally:
                self._loading_modules.discard(cache_key)

        return self._module_cache[cache_key], target_path.stem

    def _exec_use(self, stmt: ast.UseStmt, env: Environment) -> None:
        mod, default_name = self._resolve_module(stmt.module, stmt.is_path, stmt.span)
        bind_name = stmt.alias or default_name
        env.define(bind_name, mod)
        self._trace_log(stmt.span, f"use '{stmt.module}' as '{bind_name}'")

    def _exec_from_use(self, stmt: ast.FromUseStmt, env: Environment) -> None:
        mod, _ = self._resolve_module(stmt.module, stmt.is_path, stmt.span)
        if stmt.import_all:
            for k, v in mod.exports.items():
                if not k.startswith("_"):
                    env.define(k, v)
            self._trace_log(stmt.span, f"from '{stmt.module}' use *")
            return

        for sym_name, alias in stmt.items:
            if sym_name not in mod.exports:
                raise KiddoNameError(
                    f"Module '{mod.name}' has no export named '{sym_name}'.",
                    span=stmt.span,
                    hint=suggest_identifier(sym_name, mod.exports.keys()),
                )
            env.define(alias or sym_name, mod.exports[sym_name])
        self._trace_log(stmt.span, f"from '{stmt.module}' use {[s for s, _ in stmt.items]}")

    # ========================================================================
    # Expression Evaluation
    # ========================================================================

    def _eval(self, expr: ast.Expr, env: Environment) -> Any:
        if isinstance(expr, ast.Literal):
            return normalize_number(expr.value) if is_number(expr.value) else expr.value

        if isinstance(expr, ast.InterpolatedString):
            pieces = [format_value(self._eval(p, env)) for p in expr.parts]
            return "".join(pieces)

        if isinstance(expr, ast.Identifier):
            return env.get(expr.name, expr.span)

        if isinstance(expr, ast.CurrentExpr):
            if not self._current_stack:
                raise KiddoNameError(
                    "'current' can only be used inside a 'repeat' loop.",
                    span=expr.span,
                    hint="Use 'current' inside 'repeat 5 times:' or 'repeat 1 to 10:'.",
                )
            return self._current_stack[-1]

        if isinstance(expr, ast.MeExpr):
            if not self._me_stack:
                raise KiddoNameError(
                    "'me' can only be used inside a 'blueprint' method.",
                    span=expr.span,
                    hint="Define methods inside 'blueprint Name:' to access 'me'.",
                )
            return self._me_stack[-1]

        if isinstance(expr, ast.ListLiteral):
            return [self._eval(e, env) for e in expr.elements]

        if isinstance(expr, ast.MapLiteral):
            out: dict[Any, Any] = {}
            for k_expr, v_expr in expr.entries:
                k = self._eval(k_expr, env)
                self._validate_map_key(k, k_expr.span)
                out[k] = self._eval(v_expr, env)
            return out

        if isinstance(expr, ast.LambdaExpr):
            return KiddoFunction(
                name="<inline function>",
                params=expr.params,
                body=expr.body,
                closure=env,
            )

        if isinstance(expr, ast.InlineIf):
            cond = self._eval(expr.condition, env)
            return self._eval(expr.true_expr, env) if is_truthy(cond) else self._eval(expr.false_expr, env)

        if isinstance(expr, ast.UnaryOp):
            val = self._eval(expr.operand, env)
            if expr.op == "not":
                return not is_truthy(val)
            if expr.op == "-":
                if not is_number(val):
                    raise KiddoTypeError(
                        f"Unary '-' requires a Number, got {kiddo_type_name(val)}.",
                        span=expr.span,
                    )
                return normalize_number(-val, expr.span)

        if isinstance(expr, ast.BinaryOp):
            if expr.op == "and":
                left_val = self._eval(expr.left, env)
                return self._eval(expr.right, env) if is_truthy(left_val) else False
            if expr.op == "or":
                left_val = self._eval(expr.left, env)
                return True if is_truthy(left_val) else is_truthy(self._eval(expr.right, env))

            left_val = self._eval(expr.left, env)
            right_val = self._eval(expr.right, env)
            return self._apply_binary_op(expr.op, left_val, right_val, expr.span)

        if isinstance(expr, ast.IndexExpr):
            target = self._eval(expr.target, env)
            idx = self._eval(expr.index, env)
            return self._eval_index(target, idx, expr.index.span)

        if isinstance(expr, ast.SliceExpr):
            target = self._eval(expr.target, env)
            s = self._eval(expr.start, env)
            e = self._eval(expr.end, env)
            return self._eval_slice(target, s, e, expr.span)

        if isinstance(expr, ast.MemberExpr):
            target = self._eval(expr.target, env)
            return self._eval_member(target, expr.member, expr.span)

        if isinstance(expr, ast.CallExpr):
            callee = self._eval(expr.callee, env)
            pos_args: list[Any] = []
            kw_args: dict[str, Any] = {}
            for arg in expr.args:
                val = self._eval(arg.value, env)
                if arg.name is None:
                    pos_args.append(val)
                else:
                    if arg.name in kw_args:
                        raise KiddoArgumentError(
                            f"Duplicate named argument '{arg.name}'.",
                            span=arg.span,
                        )
                    kw_args[arg.name] = val
            return self.call_value(callee, pos_args, kw_args, expr.span)

        raise KiddoRuntimeError(f"Unsupported expression node: {type(expr).__name__}", span=expr.span)

    # ========================================================================
    # Operators, Indexing, Methods & Function Calls
    # ========================================================================

    def _apply_binary_op(self, op: str, left: Any, right: Any, span: SourceSpan) -> Any:
        if op == "==":
            return kiddo_equals(left, right)
        if op == "!=":
            return not kiddo_equals(left, right)

        if op in ("in", "not in"):
            res = self._check_membership(left, right, span)
            return res if op == "in" else (not res)

        if op in ("is", "is not"):
            res = self._check_is(left, right, span)
            return res if op == "is" else (not res)

        if isinstance(left, KiddoPyObject) or isinstance(right, KiddoPyObject):
            py_l = kiddo_to_py(left, runtime=self, span=span)
            py_r = kiddo_to_py(right, runtime=self, span=span)
            try:
                if op == "+":
                    return py_to_kiddo(py_l + py_r)
                if op == "-":
                    return py_to_kiddo(py_l - py_r)
                if op == "*":
                    return py_to_kiddo(py_l * py_r)
                if op == "/":
                    return py_to_kiddo(py_l / py_r)
                if op == "//":
                    return py_to_kiddo(py_l // py_r)
                if op == "%":
                    return py_to_kiddo(py_l % py_r)
                if op == "^":
                    return py_to_kiddo(py_l ** py_r)
                if op in ("<", "<=", ">", ">="):
                    return bool(self._compare_ordered(op, py_l, py_r))
            except Exception as exc:
                raise KiddoRuntimeError(
                    f"Python operator '{op}' failed between {kiddo_type_name(left)} and {kiddo_type_name(right)}: {exc}",
                    span=span,
                ) from exc

        if op == "+":
            if isinstance(left, str) or isinstance(right, str):
                return format_value(left) + format_value(right)
            if isinstance(left, list) and isinstance(right, list):
                return left + right
            if isinstance(left, dict) and isinstance(right, dict):
                return {**left, **right}
            if is_number(left) and is_number(right):
                return normalize_number(left + right, span)
            raise KiddoTypeError(
                f"Cannot add {kiddo_type_name(left)} and {kiddo_type_name(right)}.",
                span=span,
                hint="Use '+' with Numbers, Lists, Maps, or Text.",
            )

        if op == "*":
            if isinstance(left, str) and is_number(right) and int(right) == right:
                return left * max(0, int(right))
            if is_number(left) and int(left) == left and isinstance(right, str):
                return right * max(0, int(left))
            if isinstance(left, list) and is_number(right) and int(right) == right:
                return [copy.deepcopy(el) for _ in range(max(0, int(right))) for el in left]
            if is_number(left) and int(left) == left and isinstance(right, list):
                return [copy.deepcopy(el) for _ in range(max(0, int(left))) for el in right]
            if is_number(left) and is_number(right):
                return normalize_number(left * right, span)
            raise KiddoTypeError(
                f"Cannot multiply {kiddo_type_name(left)} and {kiddo_type_name(right)}.",
                span=span,
            )

        if op in ("-", "/", "//", "%", "^"):
            if not (is_number(left) and is_number(right)):
                raise KiddoTypeError(
                    f"Operator '{op}' requires Numbers, got {kiddo_type_name(left)} and {kiddo_type_name(right)}.",
                    span=span,
                    hint="Convert Text to a Number with number(x) if needed.",
                )
            if op == "-":
                return normalize_number(left - right, span)
            if op in ("/", "//", "%") and right == 0:
                raise KiddoMathError(
                    "Cannot divide by zero!",
                    span=span,
                    hint="Check that your divisor is not 0 before dividing.",
                )
            if op == "/":
                return normalize_number(left / right, span)
            if op == "//":
                return normalize_number(left // right, span)
            if op == "%":
                return normalize_number(left % right, span)
            if op == "^":
                try:
                    res = left ** right
                except ZeroDivisionError as exc:
                    raise KiddoMathError("Cannot raise 0 to a negative power.", span=span) from exc
                except OverflowError as exc:
                    raise KiddoMathError("Exponent result is too large.", span=span) from exc
                if isinstance(res, complex):
                    raise KiddoMathError(
                        "Negative base with fractional exponent produces an imaginary number.",
                        span=span,
                    )
                return normalize_number(res, span)

        if op in ("<", "<=", ">", ">="):
            if is_number(left) and is_number(right):
                return self._compare_ordered(op, left, right)
            if isinstance(left, str) and isinstance(right, str):
                return self._compare_ordered(op, left, right)
            raise KiddoTypeError(
                f"Cannot compare {kiddo_type_name(left)} and {kiddo_type_name(right)} with '{op}'.",
                span=span,
                hint=f"Both sides of '{op}' must be Numbers or both must be Text.",
            )

        raise KiddoRuntimeError(f"Unknown operator '{op}'.", span=span)

    @staticmethod
    def _compare_ordered(op: str, a: Any, b: Any) -> bool:
        if op == "<":
            return a < b
        if op == "<=":
            return a <= b
        if op == ">":
            return a > b
        return a >= b

    def _check_membership(self, item: Any, container: Any, span: SourceSpan) -> bool:
        if isinstance(container, KiddoPyObject):
            try:
                return bool(kiddo_to_py(item, runtime=self, span=span) in container.obj)
            except Exception as exc:
                raise KiddoRuntimeError(f"Python 'in' check failed: {exc}", span=span) from exc
        if isinstance(container, list):
            return any(kiddo_equals(item, el) for el in container)
        if isinstance(container, dict):
            return any(kiddo_equals(item, k) for k in container.keys())
        if isinstance(container, str):
            if not isinstance(item, str):
                raise KiddoTypeError(
                    f"'in' with Text requires a Text substring on the left, got {kiddo_type_name(item)}.",
                    span=span,
                )
            return item in container
        raise KiddoTypeError(
            f"'in' requires a List, Map, or Text on the right side, got {kiddo_type_name(container)}.",
            span=span,
        )

    def _check_is(self, value: Any, target: Any, span: SourceSpan) -> bool:
        if target is None:
            return value is None
        if isinstance(target, KiddoType):
            return target.checker(value)
        if isinstance(target, KiddoBlueprint):
            return isinstance(value, KiddoInstance) and value.blueprint.is_subclass_of(target)
        return kiddo_equals(value, target)

    def _resolve_list_index(self, seq: list | str, idx: Any, span: SourceSpan) -> int:
        if not is_number(idx) or (isinstance(idx, float) and not idx.is_integer()):
            raise KiddoTypeError(
                f"Index must be a whole Number, got {kiddo_type_name(idx)}.",
                span=span,
            )
        n = len(seq)
        i = int(idx)
        actual = n + i if i < 0 else i
        if actual < 0 or actual >= n:
            raise KiddoIndexError(
                f"Index {i} is out of range for {kiddo_type_name(seq)} of length {n}.",
                span=span,
                hint=f"Valid indices are 0 to {n - 1}" if n > 0 else "This sequence is currently empty.",
            )
        return actual

    @staticmethod
    def _validate_map_key(key: Any, span: SourceSpan) -> None:
        if isinstance(key, (list, dict, KiddoInstance)):
            raise KiddoTypeError(
                f"{kiddo_type_name(key)} cannot be used as a Map key.",
                span=span,
                hint="Use Text or Number as Map keys (e.g., {\"name\": \"Alex\"}).",
            )

    def _eval_index(self, target: Any, idx: Any, span: SourceSpan) -> Any:
        if isinstance(target, KiddoPyObject):
            try:
                return py_to_kiddo(target.obj[kiddo_to_py(idx, runtime=self, span=span)])
            except Exception as exc:
                raise KiddoIndexError(f"Python index error on '{target.py_type_name}': {exc}", span=span) from exc
        if isinstance(target, (list, str)):
            i = self._resolve_list_index(target, idx, span)
            return target[i]
        if isinstance(target, dict):
            self._validate_map_key(idx, span)
            if idx not in target:
                hint = suggest_identifier(str(idx), [str(k) for k in target.keys()])
                raise KiddoIndexError(
                    f"Key {format_value(idx, quote_strings=True)} not found in Map.",
                    span=span,
                    hint=hint or "Use map.get(key, default) if the key might be missing.",
                )
            return target[idx]
        raise KiddoTypeError(
            f"Cannot index into {kiddo_type_name(target)} with '[...]'.",
            span=span,
        )

    def _eval_slice(self, target: Any, start: Any, end: Any, span: SourceSpan) -> Any:
        if not isinstance(target, (list, str)):
            raise KiddoTypeError(
                f"Slicing '[start to end]' works on Lists and Text, got {kiddo_type_name(target)}.",
                span=span,
            )
        if not (is_number(start) and is_number(end)):
            raise KiddoTypeError("Slice bounds in '[start to end]' must be Numbers.", span=span)
        n = len(target)
        if n == 0:
            return [] if isinstance(target, list) else ""
        s = int(start)
        e = int(end)
        if s < 0:
            s = n + s
        if e < 0:
            e = n + e
        s = max(0, s)
        e = min(n - 1, e)
        if e < s:
            return [] if isinstance(target, list) else ""
        return target[s : e + 1]

    def _eval_member(self, target: Any, member: str, span: SourceSpan) -> Any:
        if isinstance(target, KiddoInstance):
            if member in target.fields:
                return target.fields[member]
            method = target.blueprint.find_method(member)
            if method is not None:
                return method.bind(target)
            candidates = list(target.fields.keys()) + list(target.blueprint.methods.keys())
            raise KiddoNameError(
                f"'{target.blueprint.name}' has no property or method '{member}'.",
                span=span,
                hint=suggest_identifier(member, candidates),
            )

        if isinstance(target, dict):
            # Map data keys always take priority over built-in Map methods
            if member in target:
                return target[member]
            map_method = self._get_map_method(target, member)
            if map_method is not None:
                return map_method
            raise KiddoIndexError(
                f"Map has no key '{member}'.",
                span=span,
                hint=suggest_identifier(member, [*[str(k) for k in target.keys()], "get", "has", "keys", "values", "entries"]),
            )

        if isinstance(target, str):
            str_method = self._get_text_method(target, member)
            if str_method is not None:
                return str_method
            raise KiddoNameError(
                f"Text has no method '.{member}()'.",
                span=span,
                hint=suggest_identifier(
                    member,
                    ("upper", "lower", "title", "trim", "split", "lines", "replace", "starts_with", "ends_with", "contains", "find", "count", "chars", "reverse", "length"),
                ),
            )

        if isinstance(target, list):
            list_method = self._get_list_method(target, member)
            if list_method is not None:
                return list_method
            raise KiddoNameError(
                f"List has no method '.{member}()'.",
                span=span,
                hint=suggest_identifier(
                    member,
                    ("push", "pop", "insert", "remove", "remove_at", "contains", "index_of", "count", "sort", "reverse", "unique", "copy", "clear", "join", "length"),
                ),
            )

        if isinstance(target, KiddoModule):
            if member in target.exports:
                return target.exports[member]
            raise KiddoNameError(
                f"Module '{target.name}' has no function or value '{member}'.",
                span=span,
                hint=suggest_identifier(member, target.exports.keys()),
            )

        if isinstance(target, KiddoPyObject):
            return get_py_member(target, member, span)

        if isinstance(target, KiddoPyCallable):
            return get_py_member(KiddoPyObject(target.func), member, span)

        raise KiddoTypeError(
            f"Cannot access '.{member}' on {kiddo_type_name(target)}.",
            span=span,
        )

    @staticmethod
    def _get_text_method(s: str, member: str) -> Optional[KiddoBuiltin]:
        methods: dict[str, Callable[..., Any]] = {
            "upper": lambda: s.upper(),
            "lower": lambda: s.lower(),
            "title": lambda: s.title(),
            "trim": lambda: s.strip(),
            "trim_left": lambda: s.lstrip(),
            "trim_right": lambda: s.rstrip(),
            "split": lambda sep=" ": list(s) if sep == "" else s.split(str(sep)),
            "lines": lambda: s.splitlines(),
            "replace": lambda old, new: s.replace(format_value(old), format_value(new)),
            "starts_with": lambda p: s.startswith(format_value(p)),
            "ends_with": lambda suf: s.endswith(format_value(suf)),
            "contains": lambda sub: format_value(sub) in s,
            "find": lambda sub: s.find(format_value(sub)),
            "count": lambda sub: s.count(format_value(sub)),
            "chars": lambda: list(s),
            "reverse": lambda: s[::-1],
            "pad_left": lambda width, ch=" ": s.rjust(int(width), str(ch)[0] if str(ch) else " "),
            "pad_right": lambda width, ch=" ": s.ljust(int(width), str(ch)[0] if str(ch) else " "),
            "is_digit": lambda: s.isdigit(),
            "is_alpha": lambda: s.isalpha(),
            "encode": lambda enc="utf-8": KiddoPyObject(s.encode(str(enc))),
            "length": lambda: len(s),
        }
        if member in methods:
            return KiddoBuiltin(name=f"Text.{member}", func=methods[member])
        return None

    def _get_list_method(self, lst: list[Any], member: str) -> Optional[KiddoBuiltin]:
        def _pop() -> Any:
            if not lst:
                raise KiddoIndexError("Cannot 'pop()' from an empty List.")
            return lst.pop()

        def _remove(val: Any) -> bool:
            for idx, el in enumerate(lst):
                if kiddo_equals(el, val):
                    lst.pop(idx)
                    return True
            return False

        def _remove_at(idx: Any) -> Any:
            i = self._resolve_list_index(lst, idx, SourceSpan("<method>", 0, 0))
            return lst.pop(i)

        def _index_of(val: Any) -> int:
            for idx, el in enumerate(lst):
                if kiddo_equals(el, val):
                    return idx
            return -1

        def _unique() -> list[Any]:
            out: list[Any] = []
            for el in lst:
                if not any(kiddo_equals(el, seen) for seen in out):
                    out.append(el)
            return out

        def _sort() -> list[Any]:
            try:
                return sorted(lst)
            except TypeError as exc:
                raise KiddoTypeError("Cannot sort List containing mixed, incomparable types.") from exc

        methods: dict[str, Callable[..., Any]] = {
            "push": lambda item: (lst.append(item), len(lst))[1],
            "pop": _pop,
            "insert": lambda idx, item: lst.insert(int(idx), item),
            "remove": _remove,
            "remove_at": _remove_at,
            "contains": lambda val: any(kiddo_equals(val, el) for el in lst),
            "index_of": _index_of,
            "count": lambda val: sum(1 for el in lst if kiddo_equals(val, el)),
            "sort": _sort,
            "reverse": lambda: list(reversed(lst)),
            "unique": _unique,
            "copy": lambda: list(lst),
            "clear": lambda: lst.clear(),
            "join": lambda sep="": str(sep).join(format_value(el) for el in lst),
            "length": lambda: len(lst),
        }
        if member in methods:
            return KiddoBuiltin(name=f"List.{member}", func=methods[member])
        return None

    @staticmethod
    def _get_map_method(mp: dict[Any, Any], member: str) -> Optional[KiddoBuiltin]:
        def _remove(key: Any, default: Any = None) -> Any:
            return mp.pop(key, default)

        def _merge(other: Any) -> dict[Any, Any]:
            if not isinstance(other, dict):
                raise KiddoTypeError("'Map.merge()' expects another Map.")
            return {**mp, **other}

        methods: dict[str, Callable[..., Any]] = {
            "get": lambda key, default=None: mp.get(key, default),
            "has": lambda key: key in mp,
            "keys": lambda: list(mp.keys()),
            "values": lambda: list(mp.values()),
            "entries": lambda: [[k, v] for k, v in mp.items()],
            "remove": _remove,
            "merge": _merge,
            "copy": lambda: dict(mp),
            "clear": lambda: mp.clear(),
            "length": lambda: len(mp),
        }
        if member in methods:
            return KiddoBuiltin(name=f"Map.{member}", func=methods[member])
        return None

    # ========================================================================
    # Function & Blueprint Invocation
    # ========================================================================

    def call_value(
        self,
        callee: Any,
        pos_args: list[Any],
        kw_args: dict[str, Any],
        span: SourceSpan,
    ) -> Any:
        if len(self._call_stack) >= MAX_CALL_DEPTH:
            raise KiddoRuntimeError(
                f"Maximum recursion depth ({MAX_CALL_DEPTH}) exceeded.",
                span=span,
                hint="Make sure your recursive function has a base case that stops calling itself!",
            )

        if isinstance(callee, KiddoBuiltin):
            self._call_stack.append(StackFrame(callee.name, span))
            try:
                if callee.needs_interpreter:
                    return callee.func(self, span, *pos_args, **kw_args)
                return callee.func(*pos_args, **kw_args)
            except KiddoError as err:
                if err.span is None:
                    err.span = span
                raise self._attach_stack(err)
            except RecursionError as exc:
                raise self._attach_stack(
                    KiddoRuntimeError("Maximum recursion depth exceeded.", span=span)
                ) from exc
            except TypeError as exc:
                raise self._attach_stack(
                    KiddoArgumentError(f"Invalid arguments passed to '{callee.name}()': {exc}", span=span)
                ) from exc
            finally:
                self._call_stack.pop()

        if isinstance(callee, KiddoPyCallable):
            self._call_stack.append(StackFrame(callee.name, span))
            try:
                return invoke_py_callable(callee, pos_args, kw_args, self, span)
            finally:
                self._call_stack.pop()

        if isinstance(callee, KiddoFunction):
            return self._invoke_kiddo_function(callee, pos_args, kw_args, span)

        if isinstance(callee, KiddoBlueprint):
            instance = KiddoInstance(blueprint=callee)
            setup_fn = callee.find_method("setup")
            if setup_fn is not None:
                self._invoke_kiddo_function(setup_fn.bind(instance), pos_args, kw_args, span)
            elif pos_args or kw_args:
                raise KiddoArgumentError(
                    f"Blueprint '{callee.name}' takes no setup arguments (no 'define setup(...):' method found).",
                    span=span,
                )
            return instance

        raise KiddoTypeError(
            f"'{format_value(callee)}' ({kiddo_type_name(callee)}) is not a callable function or blueprint.",
            span=span,
            hint="Check for missing operators like '*' (e.g., write '2 * (x + 1)' instead of '2(x + 1)').",
        )

    def _invoke_kiddo_function(
        self,
        fn: KiddoFunction,
        pos_args: list[Any],
        kw_args: dict[str, Any],
        span: SourceSpan,
    ) -> Any:
        has_variadic = bool(fn.params and fn.params[-1].variadic)
        fixed_params = fn.params[:-1] if has_variadic else fn.params
        var_param = fn.params[-1] if has_variadic else None

        if not has_variadic and len(pos_args) > len(fixed_params):
            raise KiddoArgumentError(
                f"Function '{fn.name}' expects at most {len(fixed_params)} argument(s), but got {len(pos_args)}.",
                span=span,
            )

        call_env = Environment(parent=fn.closure)
        bound_params: dict[str, Any] = {}

        for idx, val in enumerate(pos_args[: len(fixed_params)]):
            bound_params[fixed_params[idx].name] = val

        extra_variadic = list(pos_args[len(fixed_params) :]) if has_variadic else []

        fixed_names = [p.name for p in fixed_params]
        for k, v in kw_args.items():
            if k not in fixed_names:
                raise KiddoArgumentError(
                    f"Function '{fn.name}' has no parameter named '{k}'.",
                    span=span,
                    hint=suggest_identifier(k, fixed_names),
                )
            if k in bound_params:
                raise KiddoArgumentError(
                    f"Parameter '{k}' in '{fn.name}' received both positional and named values.",
                    span=span,
                )
            bound_params[k] = v

        missing: list[str] = []
        for p in fixed_params:
            if p.name in bound_params:
                call_env.define(p.name, bound_params[p.name])
            elif p.default is not None:
                call_env.define(p.name, self._eval(p.default, fn.closure))
            else:
                missing.append(p.name)

        if var_param is not None:
            call_env.define(var_param.name, extra_variadic)

        if missing:
            missing_list = ", ".join(f"'{m}'" for m in missing)
            raise KiddoArgumentError(
                f"Function '{fn.name}' is missing required argument(s): {missing_list}.",
                span=span,
            )

        self._call_stack.append(StackFrame(fn.name, span))
        if fn.bound_me is not None:
            self._me_stack.append(fn.bound_me)

        saved_loop_depth = self._loop_depth
        self._loop_depth = 0
        try:
            if isinstance(fn.body, list):
                try:
                    self._exec_block(fn.body, call_env)
                except _ReturnSignal as ret:
                    return ret.value
                return None
            else:
                return self._eval(fn.body, call_env)
        except RecursionError as exc:
            raise self._attach_stack(
                KiddoRuntimeError(
                    "Maximum recursion depth exceeded.",
                    span=span,
                    hint="Make sure your recursive function has a base case!",
                )
            ) from exc
        except KiddoError as err:
            raise self._attach_stack(err)
        finally:
            self._loop_depth = saved_loop_depth
            if fn.bound_me is not None:
                self._me_stack.pop()
            self._call_stack.pop()

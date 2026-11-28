"""AST-to-Linear Intermediate Representation (IR) lowering for the KIDDO compiler."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from kiddo import ast_nodes as ast
from kiddo.errors import KiddoSyntaxError


@dataclass
class IRInstr:
    """Single linear IR instruction or symbolic label (`op == 'LABEL'`)."""
    op: str
    arg: Any = None
    line: int = 1


@dataclass
class IRParam:
    name: str
    has_default: bool
    variadic: bool = False


@dataclass
class IRFunction:
    name: str
    filename: str
    params: list[IRParam]
    instructions: list[IRInstr] = field(default_factory=list)


@dataclass
class IRModule:
    filename: str
    entry: IRFunction
    functions: list[IRFunction] = field(default_factory=list)


@dataclass
class _LoopContext:
    skip_label: str
    stop_label: str
    pushes_current: bool


class IRLowerer:
    """Lowers a parsed KIDDO `Program` AST into a flat, label-based `IRModule`."""

    def __init__(self, filename: str = "<stdin>") -> None:
        self.filename = filename
        self.functions: list[IRFunction] = []
        self._label_counter = 0
        self._temp_counter = 0

    def _new_label(self, prefix: str = "L") -> str:
        self._label_counter += 1
        return f"{prefix}_{self._label_counter}"

    def _new_temp(self, prefix: str = "$tmp") -> str:
        self._temp_counter += 1
        return f"{prefix}_{self._temp_counter}"

    def lower_program(self, program: ast.Program) -> IRModule:
        entry = IRFunction(name="<module>", filename=self.filename, params=[])
        ctx_loops: list[_LoopContext] = []
        for stmt in program.statements:
            self._lower_stmt(stmt, entry.instructions, ctx_loops, in_function=False)
        entry.instructions.append(IRInstr("CONST", None, program.span.line))
        entry.instructions.append(IRInstr("RETURN", None, program.span.line))
        return IRModule(filename=self.filename, entry=entry, functions=self.functions)

    def _emit(self, out: list[IRInstr], op: str, arg: Any = None, line: int = 1) -> None:
        out.append(IRInstr(op=op, arg=arg, line=line))

    # ========================================================================
    # Statement Lowering
    # ========================================================================

    def _lower_block(
        self,
        stmts: list[ast.Stmt],
        out: list[IRInstr],
        loops: list[_LoopContext],
        in_function: bool,
    ) -> None:
        for s in stmts:
            self._lower_stmt(s, out, loops, in_function)

    def _lower_stmt(
        self,
        stmt: ast.Stmt,
        out: list[IRInstr],
        loops: list[_LoopContext],
        in_function: bool,
    ) -> None:
        line = stmt.span.line

        if isinstance(stmt, ast.ExprStmt):
            self._lower_expr(stmt.expr, out)
            self._emit(out, "POP", None, line)
            return

        if isinstance(stmt, ast.AssignStmt):
            self._lower_assign(stmt, out)
            return

        if isinstance(stmt, ast.IfStmt):
            end_label = self._new_label("L_if_end")
            for branch in stmt.branches:
                next_label = self._new_label("L_if_next")
                self._lower_expr(branch.condition, out)
                self._emit(out, "JUMP_IF_FALSE", next_label, branch.span.line)
                self._lower_block(branch.body, out, loops, in_function)
                self._emit(out, "JUMP", end_label, branch.span.line)
                self._emit(out, "LABEL", next_label, branch.span.line)
            if stmt.else_body is not None:
                self._lower_block(stmt.else_body, out, loops, in_function)
            self._emit(out, "LABEL", end_label, line)
            return

        if isinstance(stmt, ast.ChooseStmt):
            subj_tmp = self._new_temp("$choose")
            end_label = self._new_label("L_choose_end")
            self._lower_expr(stmt.subject, out)
            self._emit(out, "STORE_VAR", subj_tmp, line)

            for branch in stmt.branches:
                match_label = self._new_label("L_when_match")
                next_label = self._new_label("L_when_next")
                for opt_expr in branch.values:
                    self._emit(out, "LOAD_VAR", subj_tmp, branch.span.line)
                    self._lower_expr(opt_expr, out)
                    self._emit(out, "BINARY", "==", branch.span.line)
                    self._emit(out, "JUMP_IF_TRUE", match_label, branch.span.line)
                self._emit(out, "JUMP", next_label, branch.span.line)
                self._emit(out, "LABEL", match_label, branch.span.line)
                self._lower_block(branch.body, out, loops, in_function)
                self._emit(out, "JUMP", end_label, branch.span.line)
                self._emit(out, "LABEL", next_label, branch.span.line)

            if stmt.otherwise_body is not None:
                self._lower_block(stmt.otherwise_body, out, loops, in_function)
            self._emit(out, "LABEL", end_label, line)
            return

        if isinstance(stmt, ast.RepeatTimesStmt):
            self._lower_repeat_times(stmt, out, loops, in_function)
            return

        if isinstance(stmt, ast.RepeatRangeStmt):
            self._lower_repeat_range(stmt, out, loops, in_function)
            return

        if isinstance(stmt, ast.RepeatWhileStmt):
            start_lbl = self._new_label("L_while_start")
            end_lbl = self._new_label("L_while_end")
            self._emit(out, "LABEL", start_lbl, line)
            self._lower_expr(stmt.condition, out)
            self._emit(out, "JUMP_IF_FALSE", end_lbl, line)
            loops.append(_LoopContext(skip_label=start_lbl, stop_label=end_lbl, pushes_current=False))
            self._lower_block(stmt.body, out, loops, in_function)
            loops.pop()
            self._emit(out, "JUMP", start_lbl, line)
            self._emit(out, "LABEL", end_lbl, line)
            return

        if isinstance(stmt, ast.RepeatForeverStmt):
            start_lbl = self._new_label("L_forever_start")
            end_lbl = self._new_label("L_forever_end")
            self._emit(out, "LABEL", start_lbl, line)
            loops.append(_LoopContext(skip_label=start_lbl, stop_label=end_lbl, pushes_current=False))
            self._lower_block(stmt.body, out, loops, in_function)
            loops.pop()
            self._emit(out, "JUMP", start_lbl, line)
            self._emit(out, "LABEL", end_lbl, line)
            return

        if isinstance(stmt, ast.RepeatEachStmt):
            self._lower_repeat_each(stmt, out, loops, in_function)
            return

        if isinstance(stmt, ast.StopStmt):
            if not loops:
                raise KiddoSyntaxError(
                    "'stop' can only be used inside a 'repeat' loop.",
                    stmt.span,
                    hint="Move 'stop' inside a 'repeat' block.",
                )
            self._emit(out, "JUMP", loops[-1].stop_label, line)
            return

        if isinstance(stmt, ast.SkipStmt):
            if not loops:
                raise KiddoSyntaxError(
                    "'skip' can only be used inside a 'repeat' loop.",
                    stmt.span,
                    hint="Move 'skip' inside a 'repeat' block.",
                )
            self._emit(out, "JUMP", loops[-1].skip_label, line)
            return

        if isinstance(stmt, ast.FuncDefStmt):
            fn_idx, default_count = self._compile_func_def(stmt.name, stmt.params, stmt.body, out, line)
            self._emit(out, "MAKE_FUNC", (fn_idx, default_count), line)
            self._emit(out, "STORE_VAR", stmt.name, line)
            return

        if isinstance(stmt, ast.BlueprintDefStmt):
            if stmt.parent is not None:
                self._emit(out, "LOAD_VAR", stmt.parent, line)
            else:
                self._emit(out, "CONST", None, line)

            method_names: list[str] = []
            for m in stmt.methods:
                fn_idx, default_count = self._compile_func_def(m.name, m.params, m.body, out, m.span.line)
                self._emit(out, "MAKE_FUNC", (fn_idx, default_count), m.span.line)
                method_names.append(m.name)

            self._emit(out, "MAKE_BLUEPRINT", (stmt.name, stmt.parent is not None, tuple(method_names)), line)
            self._emit(out, "STORE_VAR", stmt.name, line)
            return

        if isinstance(stmt, ast.ReturnStmt):
            if not in_function:
                raise KiddoSyntaxError(
                    "'return' can only be used inside a 'define' function.",
                    stmt.span,
                    hint="Put 'return' inside a function body.",
                )
            if stmt.value is not None:
                self._lower_expr(stmt.value, out)
            else:
                self._emit(out, "CONST", None, line)
            self._emit(out, "RETURN", None, line)
            return

        if isinstance(stmt, ast.FailStmt):
            self._lower_expr(stmt.message, out)
            self._emit(out, "FAIL", None, line)
            return

        if isinstance(stmt, ast.TryStmt):
            self._lower_try(stmt, out, loops, in_function)
            return

        if isinstance(stmt, ast.UseStmt):
            self._emit(out, "IMPORT_USE", (stmt.module, stmt.is_path, stmt.alias), line)
            return

        if isinstance(stmt, ast.FromUseStmt):
            items_tuple = tuple((s, a) for s, a in stmt.items)
            self._emit(out, "IMPORT_FROM", (stmt.module, stmt.is_path, items_tuple, stmt.import_all), line)
            return

        raise RuntimeError(f"Unhandled AST statement in IRLowerer: {type(stmt).__name__}")

    def _compile_func_def(
        self,
        name: str,
        params: list[ast.Param],
        body: list[ast.Stmt] | ast.Expr,
        parent_out: list[IRInstr],
        line: int,
    ) -> tuple[int, int]:
        ir_params: list[IRParam] = []
        default_count = 0
        for p in params:
            has_def = p.default is not None
            if p.default is not None:
                self._lower_expr(p.default, parent_out)
                default_count += 1
            ir_params.append(IRParam(name=p.name, has_default=has_def, variadic=p.variadic))

        ir_fn = IRFunction(name=name, filename=self.filename, params=ir_params)
        fn_idx = len(self.functions)
        self.functions.append(ir_fn)

        if isinstance(body, list):
            fn_loops: list[_LoopContext] = []
            self._lower_block(body, ir_fn.instructions, fn_loops, in_function=True)
            self._emit(ir_fn.instructions, "CONST", None, line)
            self._emit(ir_fn.instructions, "RETURN", None, line)
        else:
            self._lower_expr(body, ir_fn.instructions)
            self._emit(ir_fn.instructions, "RETURN", None, line)

        return fn_idx, default_count

    def _lower_assign(self, stmt: ast.AssignStmt, out: list[IRInstr]) -> None:
        line = stmt.span.line
        if len(stmt.targets) > 1:
            self._lower_expr(stmt.value, out)
            self._emit(out, "UNPACK_SEQ", len(stmt.targets), line)
            for target in stmt.targets:
                self._store_simple_target(target, out, line)
            return

        target = stmt.targets[0]
        if stmt.op == "=":
            if isinstance(target, ast.Identifier):
                self._lower_expr(stmt.value, out)
                self._emit(out, "STORE_VAR", target.name, line)
            elif isinstance(target, ast.IndexExpr):
                self._lower_expr(target.target, out)
                self._lower_expr(target.index, out)
                self._lower_expr(stmt.value, out)
                self._emit(out, "INDEX_SET", None, line)
            elif isinstance(target, ast.MemberExpr):
                self._lower_expr(target.target, out)
                self._lower_expr(stmt.value, out)
                self._emit(out, "MEMBER_SET", target.member, line)
            return

        # Compound assignment: +=, -=, *=, /=, //=, %=
        base_op = stmt.op[:-1]
        if isinstance(target, ast.Identifier):
            self._emit(out, "LOAD_VAR", target.name, line)
            self._lower_expr(stmt.value, out)
            self._emit(out, "BINARY", base_op, line)
            self._emit(out, "STORE_VAR", target.name, line)
        elif isinstance(target, ast.IndexExpr):
            self._lower_expr(target.target, out)
            self._lower_expr(target.index, out)
            self._emit(out, "DUP2", None, line)
            self._emit(out, "INDEX_GET", None, line)
            self._lower_expr(stmt.value, out)
            self._emit(out, "BINARY", base_op, line)
            self._emit(out, "INDEX_SET", None, line)
        elif isinstance(target, ast.MemberExpr):
            self._lower_expr(target.target, out)
            self._emit(out, "DUP", None, line)
            self._emit(out, "MEMBER_GET", target.member, line)
            self._lower_expr(stmt.value, out)
            self._emit(out, "BINARY", base_op, line)
            self._emit(out, "MEMBER_SET", target.member, line)

    def _store_simple_target(self, target: ast.Expr, out: list[IRInstr], line: int) -> None:
        # Expects value to store on top of stack
        if isinstance(target, ast.Identifier):
            self._emit(out, "STORE_VAR", target.name, line)
        elif isinstance(target, ast.IndexExpr):
            tmp = self._new_temp("$unpack_val")
            self._emit(out, "STORE_VAR", tmp, line)
            self._lower_expr(target.target, out)
            self._lower_expr(target.index, out)
            self._emit(out, "LOAD_VAR", tmp, line)
            self._emit(out, "INDEX_SET", None, line)
        elif isinstance(target, ast.MemberExpr):
            tmp = self._new_temp("$unpack_val")
            self._emit(out, "STORE_VAR", tmp, line)
            self._lower_expr(target.target, out)
            self._emit(out, "LOAD_VAR", tmp, line)
            self._emit(out, "MEMBER_SET", target.member, line)

    def _lower_repeat_times(
        self,
        stmt: ast.RepeatTimesStmt,
        out: list[IRInstr],
        loops: list[_LoopContext],
        in_function: bool,
    ) -> None:
        line = stmt.span.line
        total_tmp = self._new_temp("$times_total")
        cur_tmp = self._new_temp("$times_cur")
        check_lbl = self._new_label("L_times_check")
        step_lbl = self._new_label("L_times_step")
        cleanup_lbl = self._new_label("L_times_cleanup")
        done_lbl = self._new_label("L_times_done")

        self._lower_expr(stmt.count, out)
        self._emit(out, "VALIDATE_TIMES", None, stmt.count.span.line)
        self._emit(out, "STORE_VAR", total_tmp, line)

        self._emit(out, "LOAD_VAR", total_tmp, line)
        self._emit(out, "CONST", 0, line)
        self._emit(out, "BINARY", "<=", line)
        self._emit(out, "JUMP_IF_TRUE", done_lbl, line)

        self._emit(out, "CONST", 1, line)
        self._emit(out, "STORE_VAR", cur_tmp, line)
        self._emit(out, "CONST", 1, line)
        self._emit(out, "PUSH_CURRENT", None, line)

        self._emit(out, "LABEL", check_lbl, line)
        self._emit(out, "LOAD_VAR", cur_tmp, line)
        self._emit(out, "LOAD_VAR", total_tmp, line)
        self._emit(out, "BINARY", "<=", line)
        self._emit(out, "JUMP_IF_FALSE", cleanup_lbl, line)

        self._emit(out, "LOAD_VAR", cur_tmp, line)
        self._emit(out, "SET_CURRENT", None, line)
        if stmt.alias:
            self._emit(out, "LOAD_VAR", cur_tmp, line)
            self._emit(out, "STORE_VAR", stmt.alias, line)

        loops.append(_LoopContext(skip_label=step_lbl, stop_label=cleanup_lbl, pushes_current=True))
        self._lower_block(stmt.body, out, loops, in_function)
        loops.pop()

        self._emit(out, "LABEL", step_lbl, line)
        self._emit(out, "LOAD_VAR", cur_tmp, line)
        self._emit(out, "CONST", 1, line)
        self._emit(out, "BINARY", "+", line)
        self._emit(out, "STORE_VAR", cur_tmp, line)
        self._emit(out, "JUMP", check_lbl, line)

        self._emit(out, "LABEL", cleanup_lbl, line)
        self._emit(out, "POP_CURRENT", None, line)
        self._emit(out, "LABEL", done_lbl, line)

    def _lower_repeat_range(
        self,
        stmt: ast.RepeatRangeStmt,
        out: list[IRInstr],
        loops: list[_LoopContext],
        in_function: bool,
    ) -> None:
        line = stmt.span.line
        cur_tmp = self._new_temp("$rng_cur")
        end_tmp = self._new_temp("$rng_end")
        step_tmp = self._new_temp("$rng_step")
        check_lbl = self._new_label("L_rng_check")
        step_lbl = self._new_label("L_rng_step")
        cleanup_lbl = self._new_label("L_rng_cleanup")

        self._lower_expr(stmt.start, out)
        self._lower_expr(stmt.end, out)
        if stmt.step is not None:
            self._lower_expr(stmt.step, out)
        else:
            self._emit(out, "CONST", 1, line)
        # Validates start, end, step are Numbers & step != 0; pushes normalized (step, end, start) so top is start
        self._emit(out, "PREPARE_RANGE", None, line)
        self._emit(out, "STORE_VAR", cur_tmp, line)
        self._emit(out, "STORE_VAR", end_tmp, line)
        self._emit(out, "STORE_VAR", step_tmp, line)

        self._emit(out, "LOAD_VAR", cur_tmp, line)
        self._emit(out, "PUSH_CURRENT", None, line)

        self._emit(out, "LABEL", check_lbl, line)
        self._emit(out, "LOAD_VAR", cur_tmp, line)
        self._emit(out, "LOAD_VAR", end_tmp, line)
        self._emit(out, "LOAD_VAR", step_tmp, line)
        self._emit(out, "RANGE_CHECK", None, line)
        self._emit(out, "JUMP_IF_FALSE", cleanup_lbl, line)

        self._emit(out, "LOAD_VAR", cur_tmp, line)
        self._emit(out, "SET_CURRENT", None, line)
        if stmt.alias:
            self._emit(out, "LOAD_VAR", cur_tmp, line)
            self._emit(out, "STORE_VAR", stmt.alias, line)

        loops.append(_LoopContext(skip_label=step_lbl, stop_label=cleanup_lbl, pushes_current=True))
        self._lower_block(stmt.body, out, loops, in_function)
        loops.pop()

        self._emit(out, "LABEL", step_lbl, line)
        self._emit(out, "LOAD_VAR", cur_tmp, line)
        self._emit(out, "LOAD_VAR", step_tmp, line)
        self._emit(out, "BINARY", "+", line)
        self._emit(out, "STORE_VAR", cur_tmp, line)
        self._emit(out, "JUMP", check_lbl, line)

        self._emit(out, "LABEL", cleanup_lbl, line)
        self._emit(out, "POP_CURRENT", None, line)

    def _lower_repeat_each(
        self,
        stmt: ast.RepeatEachStmt,
        out: list[IRInstr],
        loops: list[_LoopContext],
        in_function: bool,
    ) -> None:
        line = stmt.span.line
        iter_tmp = self._new_temp("$each_iter")
        next_lbl = self._new_label("L_each_next")
        cleanup_lbl = self._new_label("L_each_cleanup")

        self._lower_expr(stmt.iterable, out)
        self._emit(out, "MAKE_ITER", stmt.var2 is not None, stmt.iterable.span.line)
        self._emit(out, "STORE_VAR", iter_tmp, line)
        self._emit(out, "CONST", 1, line)
        self._emit(out, "PUSH_CURRENT", None, line)

        self._emit(out, "LABEL", next_lbl, line)
        self._emit(out, "LOAD_VAR", iter_tmp, line)
        # Advances iterator; if exhausted jumps to cleanup_lbl; else updates current and pushes (v1 [, v2])
        self._emit(out, "ITER_NEXT", (cleanup_lbl, stmt.var2 is not None), line)
        if stmt.var2 is not None:
            self._emit(out, "STORE_VAR", stmt.var2, line)
            self._emit(out, "STORE_VAR", stmt.var1, line)
        else:
            self._emit(out, "STORE_VAR", stmt.var1, line)

        loops.append(_LoopContext(skip_label=next_lbl, stop_label=cleanup_lbl, pushes_current=True))
        self._lower_block(stmt.body, out, loops, in_function)
        loops.pop()
        self._emit(out, "JUMP", next_lbl, line)

        self._emit(out, "LABEL", cleanup_lbl, line)
        self._emit(out, "POP_CURRENT", None, line)

    def _lower_try(
        self,
        stmt: ast.TryStmt,
        out: list[IRInstr],
        loops: list[_LoopContext],
        in_function: bool,
    ) -> None:
        line = stmt.span.line
        catch_lbl = self._new_label("L_try_catch")
        end_lbl = self._new_label("L_try_end")

        self._emit(out, "SETUP_TRY", catch_lbl, line)
        self._lower_block(stmt.try_body, out, loops, in_function)
        self._emit(out, "POP_TRY", None, line)
        if stmt.always_body is not None:
            self._lower_block(stmt.always_body, out, loops, in_function)
        self._emit(out, "JUMP", end_lbl, line)

        # Catch target (VM pushes caught KiddoError object on stack when jumping here)
        self._emit(out, "LABEL", catch_lbl, line)
        if stmt.catch_body is not None:
            if stmt.error_name:
                self._emit(out, "UNWRAP_ERR_MSG", None, line)
                self._emit(out, "STORE_VAR", stmt.error_name, line)
            else:
                self._emit(out, "POP", None, line)

            if stmt.always_body is not None:
                catch_err_lbl = self._new_label("L_catch_rethrow")
                self._emit(out, "SETUP_TRY", catch_err_lbl, line)
                self._lower_block(stmt.catch_body, out, loops, in_function)
                self._emit(out, "POP_TRY", None, line)
                self._lower_block(stmt.always_body, out, loops, in_function)
                self._emit(out, "JUMP", end_lbl, line)

                self._emit(out, "LABEL", catch_err_lbl, line)
                err_tmp = self._new_temp("$rethrow")
                self._emit(out, "STORE_VAR", err_tmp, line)
                self._lower_block(stmt.always_body, out, loops, in_function)
                self._emit(out, "LOAD_VAR", err_tmp, line)
                self._emit(out, "RETHROW", None, line)
            else:
                self._lower_block(stmt.catch_body, out, loops, in_function)
                self._emit(out, "JUMP", end_lbl, line)
        else:
            # `try ... always:` with no `catch:`
            err_tmp = self._new_temp("$rethrow")
            self._emit(out, "STORE_VAR", err_tmp, line)
            if stmt.always_body is not None:
                self._lower_block(stmt.always_body, out, loops, in_function)
            self._emit(out, "LOAD_VAR", err_tmp, line)
            self._emit(out, "RETHROW", None, line)

        self._emit(out, "LABEL", end_lbl, line)

    # ========================================================================
    # Expression Lowering
    # ========================================================================

    def _lower_expr(self, expr: ast.Expr, out: list[IRInstr]) -> None:
        line = expr.span.line

        if isinstance(expr, ast.Literal):
            self._emit(out, "CONST", expr.value, line)
            return

        if isinstance(expr, ast.InterpolatedString):
            for part in expr.parts:
                self._lower_expr(part, out)
                self._emit(out, "FORMAT_VAL", None, part.span.line)
            self._emit(out, "CONCAT_STR", len(expr.parts), line)
            return

        if isinstance(expr, ast.Identifier):
            self._emit(out, "LOAD_VAR", expr.name, line)
            return

        if isinstance(expr, ast.CurrentExpr):
            self._emit(out, "LOAD_CURRENT", None, line)
            return

        if isinstance(expr, ast.MeExpr):
            self._emit(out, "LOAD_ME", None, line)
            return

        if isinstance(expr, ast.ListLiteral):
            for el in expr.elements:
                self._lower_expr(el, out)
            self._emit(out, "BUILD_LIST", len(expr.elements), line)
            return

        if isinstance(expr, ast.MapLiteral):
            for k_expr, v_expr in expr.entries:
                self._lower_expr(k_expr, out)
                self._lower_expr(v_expr, out)
            self._emit(out, "BUILD_MAP", len(expr.entries), line)
            return

        if isinstance(expr, ast.LambdaExpr):
            fn_idx, default_count = self._compile_func_def("<inline function>", expr.params, expr.body, out, line)
            self._emit(out, "MAKE_FUNC", (fn_idx, default_count), line)
            return

        if isinstance(expr, ast.InlineIf):
            else_lbl = self._new_label("L_iif_else")
            end_lbl = self._new_label("L_iif_end")
            self._lower_expr(expr.condition, out)
            self._emit(out, "JUMP_IF_FALSE", else_lbl, line)
            self._lower_expr(expr.true_expr, out)
            self._emit(out, "JUMP", end_lbl, line)
            self._emit(out, "LABEL", else_lbl, line)
            self._lower_expr(expr.false_expr, out)
            self._emit(out, "LABEL", end_lbl, line)
            return

        if isinstance(expr, ast.UnaryOp):
            self._lower_expr(expr.operand, out)
            self._emit(out, "UNARY", expr.op, line)
            return

        if isinstance(expr, ast.BinaryOp):
            if expr.op == "and":
                false_lbl = self._new_label("L_and_false")
                end_lbl = self._new_label("L_and_end")
                self._lower_expr(expr.left, out)
                self._emit(out, "JUMP_IF_FALSE", false_lbl, line)
                self._lower_expr(expr.right, out)
                self._emit(out, "JUMP", end_lbl, line)
                self._emit(out, "LABEL", false_lbl, line)
                self._emit(out, "CONST", False, line)
                self._emit(out, "LABEL", end_lbl, line)
                return

            if expr.op == "or":
                true_lbl = self._new_label("L_or_true")
                end_lbl = self._new_label("L_or_end")
                self._lower_expr(expr.left, out)
                self._emit(out, "JUMP_IF_TRUE", true_lbl, line)
                self._lower_expr(expr.right, out)
                self._emit(out, "UNARY", "bool", line)
                self._emit(out, "JUMP", end_lbl, line)
                self._emit(out, "LABEL", true_lbl, line)
                self._emit(out, "CONST", True, line)
                self._emit(out, "LABEL", end_lbl, line)
                return

            self._lower_expr(expr.left, out)
            self._lower_expr(expr.right, out)
            self._emit(out, "BINARY", expr.op, line)
            return

        if isinstance(expr, ast.IndexExpr):
            self._lower_expr(expr.target, out)
            self._lower_expr(expr.index, out)
            self._emit(out, "INDEX_GET", None, line)
            return

        if isinstance(expr, ast.SliceExpr):
            self._lower_expr(expr.target, out)
            self._lower_expr(expr.start, out)
            self._lower_expr(expr.end, out)
            self._emit(out, "SLICE_GET", None, line)
            return

        if isinstance(expr, ast.MemberExpr):
            self._lower_expr(expr.target, out)
            self._emit(out, "MEMBER_GET", expr.member, line)
            return

        if isinstance(expr, ast.CallExpr):
            self._lower_expr(expr.callee, out)
            pos_count = 0
            kw_names: list[str] = []
            for arg in expr.args:
                self._lower_expr(arg.value, out)
                if arg.name is None:
                    pos_count += 1
                else:
                    kw_names.append(arg.name)
            self._emit(out, "CALL", (pos_count, tuple(kw_names)), line)
            return

        raise RuntimeError(f"Unhandled AST expression in IRLowerer: {type(expr).__name__}")


def format_ir(module: IRModule) -> str:
    """Pretty-print an `IRModule` for `--ir` inspection."""
    lines: list[str] = [f"=== KIDDO LINEAR IR ({module.filename}) ==="]

    def _fmt_fn(fn: IRFunction) -> None:
        p_str = ", ".join(
            f"*{p.name}" if p.variadic else (f"{p.name}=<default>" if p.has_default else p.name)
            for p in fn.params
        )
        lines.append(f"\nfn {fn.name}({p_str}):")
        for idx, ins in enumerate(fn.instructions):
            if ins.op == "LABEL":
                lines.append(f"  {ins.arg}:")
            else:
                arg_txt = "" if ins.arg is None else f" {ins.arg!r}"
                lines.append(f"    {idx:04d}  [L{ins.line:<3d}] {ins.op:<15}{arg_txt}")

    _fmt_fn(module.entry)
    for sub in module.functions:
        _fmt_fn(sub)
    return "\n".join(lines)

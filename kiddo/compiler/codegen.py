"""Bytecode Generator converting KIDDO Linear IR into executable `CodeChunk`s."""

from __future__ import annotations

from typing import Any

from kiddo.compiler.bytecode import CodeChunk, OpCode
from kiddo.compiler.ir import IRFunction, IRLowerer, IRModule
from kiddo.compiler.optimizer import OptimizationStats, optimize_ir
from kiddo.parser import Parser


class BytecodeGenerator:
    """Translates an `IRModule` into a root `CodeChunk` with resolved jump targets."""

    def generate(self, ir_module: IRModule, source: str = "") -> CodeChunk:
        compiled_fns = [self._compile_function(fn) for fn in ir_module.functions]
        root = self._compile_function(ir_module.entry)
        root.functions = compiled_fns
        if source:
            root.source_lines = source.splitlines()
        return root

    def _compile_function(self, ir_fn: IRFunction) -> CodeChunk:
        chunk = CodeChunk(
            name=ir_fn.name,
            filename=ir_fn.filename,
            params=[(p.name, p.has_default, p.variadic) for p in ir_fn.params],
        )
        const_map: dict[tuple[type, Any], int] = {}

        def add_const(val: Any) -> int:
            key = (type(val), val)
            if key in const_map:
                return const_map[key]
            idx = len(chunk.constants)
            chunk.constants.append(val)
            const_map[key] = idx
            return idx

        # Pass 1: Map every symbolic LABEL to its bytecode instruction offset
        label_offsets: dict[str, int] = {}
        pc = 0
        for ins in ir_fn.instructions:
            if ins.op == "LABEL":
                label_offsets[ins.arg] = pc
            else:
                pc += 1

        # Pass 2: Emit compact (OpCode, int_arg) instructions
        for ins in ir_fn.instructions:
            if ins.op == "LABEL":
                continue

            op_code, operand = self._encode_instr(ins.op, ins.arg, add_const, label_offsets)
            chunk.instructions.append((int(op_code), int(operand)))
            chunk.lines.append(ins.line)

        return chunk

    @staticmethod
    def _encode_instr(
        op: str,
        arg: Any,
        add_const: Any,
        labels: dict[str, int],
    ) -> tuple[OpCode, int]:
        if op == "CONST":
            return OpCode.LOAD_CONST, add_const(arg)
        if op == "POP":
            return OpCode.POP, 0
        if op == "DUP":
            return OpCode.DUP, 0
        if op == "DUP2":
            return OpCode.DUP2, 0
        if op == "LOAD_VAR":
            return OpCode.LOAD_VAR, add_const(arg)
        if op == "STORE_VAR":
            return OpCode.STORE_VAR, add_const(arg)
        if op == "PUSH_CURRENT":
            return OpCode.PUSH_CURRENT, 0
        if op == "SET_CURRENT":
            return OpCode.SET_CURRENT, 0
        if op == "LOAD_CURRENT":
            return OpCode.LOAD_CURRENT, 0
        if op == "POP_CURRENT":
            return OpCode.POP_CURRENT, 0
        if op == "LOAD_ME":
            return OpCode.LOAD_ME, 0
        if op == "BUILD_LIST":
            return OpCode.BUILD_LIST, int(arg)
        if op == "BUILD_MAP":
            return OpCode.BUILD_MAP, int(arg)
        if op == "UNPACK_SEQ":
            return OpCode.UNPACK_SEQ, int(arg)
        if op == "FORMAT_VAL":
            return OpCode.FORMAT_VAL, 0
        if op == "CONCAT_STR":
            return OpCode.CONCAT_STR, int(arg)
        if op == "INDEX_GET":
            return OpCode.INDEX_GET, 0
        if op == "INDEX_SET":
            return OpCode.INDEX_SET, 0
        if op == "SLICE_GET":
            return OpCode.SLICE_GET, 0
        if op == "MEMBER_GET":
            return OpCode.MEMBER_GET, add_const(arg)
        if op == "MEMBER_SET":
            return OpCode.MEMBER_SET, add_const(arg)
        if op == "UNARY":
            return OpCode.UNARY_OP, add_const(arg)
        if op == "BINARY":
            return OpCode.BINARY_OP, add_const(arg)
        if op == "JUMP":
            return OpCode.JUMP, labels[arg]
        if op == "JUMP_IF_FALSE":
            return OpCode.JUMP_IF_FALSE, labels[arg]
        if op == "JUMP_IF_TRUE":
            return OpCode.JUMP_IF_TRUE, labels[arg]
        if op == "VALIDATE_TIMES":
            return OpCode.VALIDATE_TIMES, 0
        if op == "PREPARE_RANGE":
            return OpCode.PREPARE_RANGE, 0
        if op == "RANGE_CHECK":
            return OpCode.RANGE_CHECK, 0
        if op == "MAKE_ITER":
            return OpCode.MAKE_ITER, 1 if arg else 0
        if op == "ITER_NEXT":
            end_lbl, two_vars = arg
            return OpCode.ITER_NEXT, add_const((labels[end_lbl], bool(two_vars)))
        if op == "MAKE_FUNC":
            return OpCode.MAKE_FUNC, add_const(arg)
        if op == "MAKE_BLUEPRINT":
            return OpCode.MAKE_BLUEPRINT, add_const(arg)
        if op == "CALL":
            return OpCode.CALL, add_const(arg)
        if op == "RETURN":
            return OpCode.RETURN, 0
        if op == "SETUP_TRY":
            return OpCode.SETUP_TRY, labels[arg]
        if op == "POP_TRY":
            return OpCode.POP_TRY, 0
        if op == "FAIL":
            return OpCode.FAIL, 0
        if op == "UNWRAP_ERR_MSG":
            return OpCode.UNWRAP_ERR_MSG, 0
        if op == "RETHROW":
            return OpCode.RETHROW, 0
        if op == "IMPORT_USE":
            return OpCode.IMPORT_USE, add_const(arg)
        if op == "IMPORT_FROM":
            return OpCode.IMPORT_FROM, add_const(arg)

        raise RuntimeError(f"Unknown IR instruction op '{op}' during bytecode generation.")


def compile_source(
    source: str,
    filename: str = "<stdin>",
    optimize: bool = True,
) -> tuple[CodeChunk, IRModule, OptimizationStats]:
    """End-to-end compilation helper: `.kid` source -> AST -> IR -> Optimizer -> `CodeChunk`."""
    program = Parser.from_source(source, filename).parse_program()
    ir_mod = IRLowerer(filename).lower_program(program)
    stats = optimize_ir(ir_mod) if optimize else OptimizationStats()
    chunk = BytecodeGenerator().generate(ir_mod, source=source)
    return chunk, ir_mod, stats

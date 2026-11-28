"""KIDDO Phase 4 Compiler Suite: IR, Optimizer, Bytecode Generator, VM, Packager & Native Explorer."""

from kiddo.compiler.bytecode import CodeChunk, OpCode, disassemble, load_kidc, save_kidc
from kiddo.compiler.codegen import BytecodeGenerator, compile_source
from kiddo.compiler.ir import IRLowerer, IRModule, format_ir
from kiddo.compiler.optimizer import optimize_ir
from kiddo.compiler.vm import VirtualMachine

__all__ = [
    "BytecodeGenerator",
    "CodeChunk",
    "IRLowerer",
    "IRModule",
    "OpCode",
    "VirtualMachine",
    "compile_source",
    "disassemble",
    "format_ir",
    "load_kidc",
    "optimize_ir",
    "save_kidc",
]

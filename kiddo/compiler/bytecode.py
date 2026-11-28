"""Bytecode ISA, CodeChunk representation, `.kidc` binary serialization, and disassembler."""

from __future__ import annotations

import json
import zlib
from dataclasses import dataclass, field
from enum import IntEnum
from pathlib import Path
from typing import Any

from kiddo.errors import KiddoRuntimeError

KIDC_MAGIC = b"KIDC"
KIDC_VERSION = 1


class OpCode(IntEnum):
    # Stack & Constants
    LOAD_CONST = 1
    POP = 2
    DUP = 3
    DUP2 = 4

    # Variables & Special Bindings
    LOAD_VAR = 5
    STORE_VAR = 6
    PUSH_CURRENT = 7
    SET_CURRENT = 8
    LOAD_CURRENT = 9
    POP_CURRENT = 10
    LOAD_ME = 11

    # Collections & String Interpolation
    BUILD_LIST = 12
    BUILD_MAP = 13
    UNPACK_SEQ = 14
    FORMAT_VAL = 15
    CONCAT_STR = 16

    # Indexing, Slicing & Members
    INDEX_GET = 17
    INDEX_SET = 18
    SLICE_GET = 19
    MEMBER_GET = 20
    MEMBER_SET = 21

    # Operators
    UNARY_OP = 22
    BINARY_OP = 23

    # Jumps & Control Flow
    JUMP = 24
    JUMP_IF_FALSE = 25
    JUMP_IF_TRUE = 26

    # Loop Helpers
    VALIDATE_TIMES = 27
    PREPARE_RANGE = 28
    RANGE_CHECK = 29
    MAKE_ITER = 30
    ITER_NEXT = 31

    # Functions & Blueprints
    MAKE_FUNC = 32
    MAKE_BLUEPRINT = 33
    CALL = 34
    RETURN = 35

    # Exceptions
    SETUP_TRY = 36
    POP_TRY = 37
    FAIL = 38
    UNWRAP_ERR_MSG = 39
    RETHROW = 40

    # Imports
    IMPORT_USE = 41
    IMPORT_FROM = 42


@dataclass
class CodeChunk:
    """Compiled bytecode unit for a `.kid` module or function."""
    name: str
    filename: str
    params: list[tuple[str, bool, bool]] = field(default_factory=list)  # (name, has_default, variadic)
    constants: list[Any] = field(default_factory=list)
    instructions: list[tuple[int, int]] = field(default_factory=list)   # (OpCode, operand)
    lines: list[int] = field(default_factory=list)
    functions: list["CodeChunk"] = field(default_factory=list)
    source_lines: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "filename": self.filename,
            "params": [list(p) for p in self.params],
            "constants": [_encode_const(c) for c in self.constants],
            "instructions": [list(ins) for ins in self.instructions],
            "lines": self.lines,
            "functions": [fn.to_dict() for fn in self.functions],
            "source_lines": self.source_lines,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CodeChunk":
        return cls(
            name=data["name"],
            filename=data["filename"],
            params=[(p[0], bool(p[1]), bool(p[2])) for p in data.get("params", [])],
            constants=[_decode_const(c) for c in data.get("constants", [])],
            instructions=[(int(op), int(arg)) for op, arg in data.get("instructions", [])],
            lines=[int(ln) for ln in data.get("lines", [])],
            functions=[cls.from_dict(f) for f in data.get("functions", [])],
            source_lines=list(data.get("source_lines", [])),
        )


def _encode_const(val: Any) -> Any:
    if val is None:
        return {"t": "none"}
    if isinstance(val, bool):
        return {"t": "bool", "v": val}
    if isinstance(val, int):
        return {"t": "int", "v": val}
    if isinstance(val, float):
        return {"t": "float", "v": val}
    if isinstance(val, str):
        return {"t": "str", "v": val}
    if isinstance(val, tuple):
        return {"t": "tuple", "v": [_encode_const(item) for item in val]}
    raise TypeError(f"Unsupported constant pool type: {type(val).__name__}")


def _decode_const(raw: dict[str, Any]) -> Any:
    t = raw["t"]
    if t == "none":
        return None
    if t in ("bool", "int", "float", "str"):
        return raw["v"]
    if t == "tuple":
        return tuple(_decode_const(x) for x in raw["v"])
    raise ValueError(f"Unknown encoded constant tag: {t}")


def encode_kidc_bytes(chunk: CodeChunk) -> bytes:
    json_bytes = json.dumps(chunk.to_dict(), separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    compressed = zlib.compress(json_bytes, level=6)
    return KIDC_MAGIC + bytes([KIDC_VERSION]) + compressed


def decode_kidc_bytes(data: bytes) -> CodeChunk:
    if len(data) < 6 or data[:4] != KIDC_MAGIC:
        raise KiddoRuntimeError("Invalid '.kidc' file (missing KIDC magic header).")
    version = data[4]
    if version != KIDC_VERSION:
        raise KiddoRuntimeError(f"Unsupported '.kidc' bytecode version {version} (expected {KIDC_VERSION}).")
    try:
        raw_json = zlib.decompress(data[5:]).decode("utf-8")
        obj = json.loads(raw_json)
        return CodeChunk.from_dict(obj)
    except Exception as exc:
        raise KiddoRuntimeError(f"Corrupted '.kidc' bytecode payload: {exc}") from exc


def save_kidc(chunk: CodeChunk, path: str | Path) -> Path:
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(encode_kidc_bytes(chunk))
    return out_path


def load_kidc(path: str | Path) -> CodeChunk:
    in_path = Path(path)
    if not in_path.exists():
        raise KiddoRuntimeError(f"Bytecode file not found: '{path}'.")
    return decode_kidc_bytes(in_path.read_bytes())


# ============================================================================
# Human-Readable Bytecode Disassembler
# ============================================================================

CONST_ARG_OPS = {
    OpCode.LOAD_CONST,
    OpCode.LOAD_VAR,
    OpCode.STORE_VAR,
    OpCode.MEMBER_GET,
    OpCode.MEMBER_SET,
    OpCode.UNARY_OP,
    OpCode.BINARY_OP,
    OpCode.ITER_NEXT,
    OpCode.MAKE_FUNC,
    OpCode.MAKE_BLUEPRINT,
    OpCode.CALL,
    OpCode.IMPORT_USE,
    OpCode.IMPORT_FROM,
}

JUMP_ARG_OPS = {
    OpCode.JUMP,
    OpCode.JUMP_IF_FALSE,
    OpCode.JUMP_IF_TRUE,
    OpCode.SETUP_TRY,
}

INT_ARG_OPS = {
    OpCode.BUILD_LIST,
    OpCode.BUILD_MAP,
    OpCode.UNPACK_SEQ,
    OpCode.CONCAT_STR,
    OpCode.MAKE_ITER,
}


def disassemble(chunk: CodeChunk) -> str:
    """Render a clean bytecode disassembly listing for `chunk` and all nested functions."""
    lines: list[str] = [f"=== KIDDO BYTECODE DISASSEMBLY ({chunk.filename}) ==="]
    _disasm_single(chunk, lines)
    for idx, fn_chunk in enumerate(chunk.functions):
        lines.append("")
        _disasm_single(fn_chunk, lines, fn_index=idx)
    return "\n".join(lines)


def _disasm_single(chunk: CodeChunk, out: list[str], fn_index: int | None = None) -> None:
    prefix = f"[fn #{fn_index}] " if fn_index is not None else ""
    params_str = ", ".join(
        f"*{name}" if var else (f"{name}=?" if has_def else name)
        for name, has_def, var in chunk.params
    )
    out.append(f"{prefix}chunk {chunk.name}({params_str})  [consts={len(chunk.constants)}, instrs={len(chunk.instructions)}]:")
    for ip, (op_num, arg) in enumerate(chunk.instructions):
        op = OpCode(op_num)
        ln = chunk.lines[ip] if ip < len(chunk.lines) else 0
        detail = ""
        if op in CONST_ARG_OPS:
            cval = chunk.constants[arg]
            detail = f"{arg:>4d} ({cval!r})"
        elif op in JUMP_ARG_OPS:
            detail = f"-> {arg:04d}"
        elif op in INT_ARG_OPS:
            detail = f"{arg}"
        out.append(f"  {ip:04d}  [L{ln:<3d}]  {op.name:<16} {detail}".rstrip())

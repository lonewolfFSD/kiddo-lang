"""Multi-pass IR Optimizer for the KIDDO Bytecode Compiler."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from kiddo.compiler.ir import IRFunction, IRInstr, IRModule
from kiddo.runtime import (
    format_value,
    is_number,
    is_truthy,
    kiddo_equals,
    normalize_number,
)


@dataclass
class OptimizationStats:
    constants_folded: int = 0
    branches_simplified: int = 0
    peepholes_applied: int = 0
    dead_instructions_removed: int = 0
    jumps_threaded: int = 0

    @property
    def total_changes(self) -> int:
        return (
            self.constants_folded
            + self.branches_simplified
            + self.peepholes_applied
            + self.dead_instructions_removed
            + self.jumps_threaded
        )


def optimize_ir(module: IRModule, max_passes: int = 5) -> OptimizationStats:
    """Optimize `module` in-place and return aggregated `OptimizationStats`."""
    total = OptimizationStats()
    targets = [module.entry, *module.functions]

    for fn in targets:
        for _ in range(max_passes):
            step = _optimize_function_once(fn)
            total.constants_folded += step.constants_folded
            total.branches_simplified += step.branches_simplified
            total.peepholes_applied += step.peepholes_applied
            total.dead_instructions_removed += step.dead_instructions_removed
            total.jumps_threaded += step.jumps_threaded
            if step.total_changes == 0:
                break

    return total


def _optimize_function_once(fn: IRFunction) -> OptimizationStats:
    stats = OptimizationStats()
    ins = fn.instructions

    # Pass 1: Constant folding (Unary, Binary, Format, Interpolated String Concat) & Peephole
    folded: list[IRInstr] = []
    i = 0
    n = len(ins)
    while i < n:
        cur = ins[i]

        # 1a. Fold `CONST val; FORMAT_VAL` -> `CONST format_value(val)`
        if cur.op == "CONST" and i + 1 < n and ins[i + 1].op == "FORMAT_VAL":
            folded.append(IRInstr("CONST", format_value(cur.arg), cur.line))
            stats.constants_folded += 1
            i += 2
            continue

        # 1b. Fold `CONST a; UNARY op` -> `CONST res`
        if cur.op == "CONST" and i + 1 < n and ins[i + 1].op == "UNARY":
            uop = ins[i + 1].arg
            ok, val = _try_fold_unary(uop, cur.arg)
            if ok:
                folded.append(IRInstr("CONST", val, cur.line))
                stats.constants_folded += 1
                i += 2
                continue

        # 1c. Fold `CONST a; CONST b; BINARY op` -> `CONST res`
        if (
            cur.op == "CONST"
            and i + 2 < n
            and ins[i + 1].op == "CONST"
            and ins[i + 2].op == "BINARY"
        ):
            bop = ins[i + 2].arg
            ok, val = _try_fold_binary(bop, cur.arg, ins[i + 1].arg)
            if ok:
                folded.append(IRInstr("CONST", val, cur.line))
                stats.constants_folded += 1
                i += 3
                continue

        # 1d. Fold `CONST c; JUMP_IF_FALSE L` / `CONST c; JUMP_IF_TRUE L`
        if cur.op == "CONST" and i + 1 < n and ins[i + 1].op in ("JUMP_IF_FALSE", "JUMP_IF_TRUE"):
            jmp = ins[i + 1]
            truth = is_truthy(cur.arg)
            take_jump = (not truth) if jmp.op == "JUMP_IF_FALSE" else truth
            if take_jump:
                folded.append(IRInstr("JUMP", jmp.arg, jmp.line))
            # else: branch never taken, drop both CONST and conditional jump!
            stats.branches_simplified += 1
            i += 2
            continue

        # 1e. Peephole: `UNARY 'not'; JUMP_IF_FALSE L` -> `JUMP_IF_TRUE L` (and vice versa)
        if cur.op == "UNARY" and cur.arg == "not" and i + 1 < n and ins[i + 1].op in ("JUMP_IF_FALSE", "JUMP_IF_TRUE"):
            jmp = ins[i + 1]
            flipped = "JUMP_IF_TRUE" if jmp.op == "JUMP_IF_FALSE" else "JUMP_IF_FALSE"
            folded.append(IRInstr(flipped, jmp.arg, jmp.line))
            stats.peepholes_applied += 1
            i += 2
            continue

        # 1f. Peephole: `CONST x; POP` -> remove pure unused literal
        if cur.op == "CONST" and i + 1 < n and ins[i + 1].op == "POP":
            stats.peepholes_applied += 1
            i += 2
            continue

        # 1g. Fold all-constant `CONCAT_STR k` on `folded` tail
        if cur.op == "CONCAT_STR" and isinstance(cur.arg, int) and cur.arg >= 0:
            k = cur.arg
            if k == 0:
                folded.append(IRInstr("CONST", "", cur.line))
                stats.constants_folded += 1
                i += 1
                continue
            if len(folded) >= k and all(folded[-j].op == "CONST" and isinstance(folded[-j].arg, str) for j in range(1, k + 1)):
                pieces = [folded[len(folded) - k + idx].arg for idx in range(k)]
                del folded[len(folded) - k :]
                folded.append(IRInstr("CONST", "".join(pieces), cur.line))
                stats.constants_folded += 1
                i += 1
                continue

        folded.append(cur)
        i += 1

    # Pass 2: Jump threading (`JUMP L1` where `L1:` immediately does `JUMP L2`)
    label_next_jump = _find_trampoline_labels(folded)
    if label_next_jump:
        for idx, item in enumerate(folded):
            if item.op in ("JUMP", "JUMP_IF_FALSE", "JUMP_IF_TRUE") and item.arg in label_next_jump:
                target = label_next_jump[item.arg]
                if target != item.arg:
                    folded[idx] = IRInstr(item.op, target, item.line)
                    stats.jumps_threaded += 1

    # Pass 3: Unreachable instruction elimination after unconditional terminators
    reachable: list[IRInstr] = []
    dead_mode = False
    for item in folded:
        if item.op == "LABEL":
            dead_mode = False
            reachable.append(item)
            continue
        if dead_mode:
            stats.dead_instructions_removed += 1
            continue
        reachable.append(item)
        if item.op in ("JUMP", "RETURN", "FAIL", "RETHROW"):
            dead_mode = True

    # Pass 4: Fallthrough jump removal (`JUMP L` immediately followed by `LABEL L`) & unused label removal
    cleaned: list[IRInstr] = []
    for idx, item in enumerate(reachable):
        if item.op == "JUMP" and idx + 1 < len(reachable) and reachable[idx + 1].op == "LABEL" and reachable[idx + 1].arg == item.arg:
            stats.peepholes_applied += 1
            continue
        cleaned.append(item)

    referenced_labels = _collect_referenced_labels(cleaned)
    final_ins: list[IRInstr] = []
    for item in cleaned:
        if item.op == "LABEL" and item.arg not in referenced_labels:
            stats.dead_instructions_removed += 1
            continue
        final_ins.append(item)

    fn.instructions = final_ins
    return stats


def _try_fold_unary(op: str, val: Any) -> tuple[bool, Any]:
    if op == "not":
        return True, not is_truthy(val)
    if op == "bool":
        return True, is_truthy(val)
    if op == "-" and is_number(val):
        return True, normalize_number(-val)
    return False, None


def _try_fold_binary(op: str, left: Any, right: Any) -> tuple[bool, Any]:
    try:
        if op == "==":
            return True, kiddo_equals(left, right)
        if op == "!=":
            return True, not kiddo_equals(left, right)
        if op == "+":
            if isinstance(left, str) or isinstance(right, str):
                return True, format_value(left) + format_value(right)
            if is_number(left) and is_number(right):
                return True, normalize_number(left + right)
            return False, None
        if op == "-":
            if is_number(left) and is_number(right):
                return True, normalize_number(left - right)
            return False, None
        if op == "*":
            if isinstance(left, str) and is_number(right) and int(right) == right and 0 <= int(right) <= 256:
                return True, left * int(right)
            if is_number(left) and is_number(right):
                return True, normalize_number(left * right)
            return False, None
        if op in ("/", "//", "%"):
            # Never fold division by zero at compile time so runtime `try/catch` works properly!
            if is_number(left) and is_number(right) and right != 0:
                if op == "/":
                    return True, normalize_number(left / right)
                if op == "//":
                    return True, normalize_number(left // right)
                return True, normalize_number(left % right)
            return False, None
        if op == "^":
            if is_number(left) and is_number(right) and abs(right) <= 64:
                if left == 0 and right < 0:
                    return False, None
                res = left ** right
                if not isinstance(res, complex):
                    return True, normalize_number(res)
            return False, None
        if op in ("<", "<=", ">", ">="):
            if (is_number(left) and is_number(right)) or (isinstance(left, str) and isinstance(right, str)):
                if op == "<":
                    return True, left < right
                if op == "<=":
                    return True, left <= right
                if op == ">":
                    return True, left > right
                return True, left >= right
    except Exception:
        return False, None
    return False, None


def _find_trampoline_labels(ins: list[IRInstr]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for idx, item in enumerate(ins):
        if item.op == "LABEL":
            # Scan past adjacent labels to the first real instruction
            j = idx + 1
            while j < len(ins) and ins[j].op == "LABEL":
                j += 1
            if j < len(ins) and ins[j].op == "JUMP":
                mapping[item.arg] = ins[j].arg
    # Resolve multi-hop chains safely
    resolved: dict[str, str] = {}
    for k, target in mapping.items():
        seen = {k}
        cur = target
        while cur in mapping and cur not in seen:
            seen.add(cur)
            cur = mapping[cur]
        resolved[k] = cur
    return resolved


def _collect_referenced_labels(ins: list[IRInstr]) -> set[str]:
    refs: set[str] = set()
    for item in ins:
        if item.op in ("JUMP", "JUMP_IF_FALSE", "JUMP_IF_TRUE", "SETUP_TRY") and isinstance(item.arg, str):
            refs.add(item.arg)
        elif item.op == "ITER_NEXT" and isinstance(item.arg, tuple):
            refs.add(item.arg[0])
    return refs

"""Comprehensive automated tests for the KIDDO Phase 4 Compiler, Optimizer, VM & Packager."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from kiddo.compiler.bytecode import (
    KIDC_MAGIC,
    OpCode,
    decode_kidc_bytes,
    disassemble,
    encode_kidc_bytes,
    load_kidc,
    save_kidc,
)
from kiddo.compiler.codegen import compile_source
from kiddo.compiler.native_explorer import emit_c99, emit_x86_64_asm
from kiddo.compiler.packager import build_standalone
from kiddo.compiler.vm import VirtualMachine
from kiddo.interpreter import Interpreter

REPO_ROOT = Path(__file__).resolve().parent.parent


def run_vm(code: str, inputs: list[str] | None = None, optimize: bool = True, base_dir: Path | None = None) -> list[str]:
    outputs: list[str] = []
    it = iter(inputs or [])
    vm = VirtualMachine(
        output_fn=outputs.append,
        input_fn=lambda _p="": next(it),
        base_dir=base_dir,
        optimize=optimize,
    )
    vm.run_source(code, filename=str((base_dir / "vm_test.kid") if base_dir else "vm_test.kid"))
    return outputs


class TestPhase4CompilerAndVM(unittest.TestCase):
    def test_1_ir_optimizer_constant_folding_and_dead_branches(self) -> None:
        code = '''
x = 2 + 3 * 4 ^ 2
msg = "Result is {10 + 40}!"
if true:
    show(x, msg)
else:
    show("unreachable")
'''
        chunk_opt, ir_opt, stats = compile_source(code, "opt.kid", optimize=True)
        chunk_raw, _, _ = compile_source(code, "opt.kid", optimize=False)

        self.assertGreater(stats.constants_folded, 0)
        self.assertGreater(stats.branches_simplified, 0)
        self.assertLess(len(chunk_opt.instructions), len(chunk_raw.instructions))
        # Both constants 50 and "Result is 50!" were folded at compile time!
        self.assertIn(50, chunk_opt.constants)
        self.assertIn("Result is 50!", chunk_opt.constants)
        self.assertNotIn("unreachable", chunk_opt.constants)

        self.assertEqual(run_vm(code, optimize=True), ["50 Result is 50!"])
        self.assertEqual(run_vm(code, optimize=False), ["50 Result is 50!"])

    def test_2_kidc_binary_format_and_bool_int_isolation(self) -> None:
        code = '''
show(1 == true, 0 == false, 1 == 1, true == true)
'''
        chunk, _, _ = compile_source(code, "types.kid")
        raw_bytes = encode_kidc_bytes(chunk)
        self.assertTrue(raw_bytes.startswith(KIDC_MAGIC))

        restored = decode_kidc_bytes(raw_bytes)
        dis_txt = disassemble(restored)
        self.assertIn("LOAD_CONST", dis_txt)

        out: list[str] = []
        vm = VirtualMachine(output_fn=out.append)
        vm.execute_chunk(restored)
        self.assertEqual(out, ["false false true true"])

    def test_3_vm_loops_functions_closures_oop_and_exceptions(self) -> None:
        code = '''
# 1. All loop forms + nested current + skip/stop
acc = []
repeat 1 to 3:
    outer = current
    repeat 2 times as inner:
        if inner == 1:
            skip
        acc.push("{outer}:{inner}")
    acc.push("restored={current}")
show(acc.join(","))

# 2. Variadics, defaults, named args, closures & recursion
define make_adder(base = 10):
    total = base
    define add(*vals):
        repeat each v in vals:
            total += v
        return total
    return add

fn = make_adder(base = 100)
show(fn(5, 15), fn(30))

define fib(n):
    if n <= 1:
        return n
    return fib(n - 1) + fib(n - 2)
show(fib(9))

# 3. Blueprint OOP + inheritance
blueprint Hero:
    define setup(name, hp = 100):
        me.name = name
        me.hp = hp

blueprint Paladin from Hero:
    define heal(amt):
        me.hp += amt
        return "{me.name}:{me.hp}"

p = Paladin("Arthur", hp = 80)
show(p.heal(25), p is Paladin, p is Hero)

# 4. Cross-function try / catch / always unwinding!
define risky_divide(a, b):
    return a / b

trace_log = []
try:
    show(risky_divide(10, 0))
catch err:
    trace_log.push("caught:{last_error().kind}:{err}")
always:
    trace_log.push("always_ran")

show(trace_log.join("|"))
'''
        expected = [
            "1:2,restored=1,2:2,restored=2,3:2,restored=3",
            "120 150",
            "34",
            "Arthur:105 true true",
            "caught:Math Error:Cannot divide by zero!|always_ran",
        ]
        self.assertEqual(run_vm(code, optimize=True), expected)
        self.assertEqual(run_vm(code, optimize=False), expected)

    def test_4_interpreter_vs_vm_exact_parity_on_showcase(self) -> None:
        showcase_path = REPO_ROOT / "examples" / "phase3_showcase.kid"
        src = showcase_path.read_text(encoding="utf-8")

        interp_out: list[str] = []
        interp = Interpreter(output_fn=interp_out.append, base_dir=showcase_path.parent)
        interp.run_source(src, str(showcase_path))

        vm_out: list[str] = []
        vm = VirtualMachine(output_fn=vm_out.append, base_dir=showcase_path.parent, optimize=True)
        vm.run_source(src, str(showcase_path))

        self.assertEqual(vm_out, interp_out)

    def test_5_native_codegen_explorer(self) -> None:
        fact_src = (REPO_ROOT / "examples" / "factorial.kid").read_text(encoding="utf-8")
        c_code = emit_c99(fact_src, "factorial.kid")
        asm_code = emit_x86_64_asm(fact_src, "factorial.kid")

        self.assertIn("int main(void)", c_code)
        self.assertIn("kiddo_ask_int", c_code)
        self.assertIn("global kiddo_main", asm_code)
        self.assertIn("imul rax, rbx", asm_code)

    def test_6_standalone_executable_and_pyz_generation(self) -> None:
        fact_path = REPO_ROOT / "examples" / "factorial.kid"
        with tempfile.TemporaryDirectory() as tmp:
            out_target = Path(tmp) / "factorial_app.exe"
            artifacts = build_standalone(fact_path, output_path=out_target, optimize=True)

            self.assertTrue(artifacts.kidc_path.exists())
            self.assertTrue(artifacts.pyz_path.exists())

            # Test standalone .pyz execution from an isolated temp working directory!
            pyz_proc = subprocess.run(
                [sys.executable, str(artifacts.pyz_path)],
                input="6\n",
                capture_output=True,
                text=True,
                cwd=tmp,
                timeout=15,
            )
            self.assertEqual(pyz_proc.returncode, 0, msg=pyz_proc.stderr)
            self.assertIn("720", pyz_proc.stdout)

            # On Windows, verify native standalone .exe runs directly!
            if os.name == "nt" and artifacts.exe_path is not None:
                self.assertTrue(artifacts.exe_path.exists())
                exe_proc = subprocess.run(
                    [str(artifacts.exe_path)],
                    input="6\n",
                    capture_output=True,
                    text=True,
                    cwd=tmp,
                    timeout=20,
                )
                self.assertEqual(exe_proc.returncode, 0, msg=exe_proc.stderr)
                self.assertIn("720", exe_proc.stdout)


if __name__ == "__main__":
    unittest.main()

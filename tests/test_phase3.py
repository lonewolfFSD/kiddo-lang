"""Automated tests verifying all 10 Phase 3 ('Make It Useful') capabilities."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from kiddo.errors import KiddoRuntimeError
from kiddo.interpreter import Interpreter


def run_kiddo(code: str, base_dir: Path | None = None) -> list[str]:
    outputs: list[str] = []
    interp = Interpreter(output_fn=outputs.append, base_dir=base_dir)
    interp.run_source(code, filename=str((base_dir / "main.kid") if base_dir else "phase3_test.kid"))
    return outputs


class TestPhase3Features(unittest.TestCase):
    def test_1_numbers_and_strings(self) -> None:
        code = '''
a = 0xFF
b = 0b1010
c = 0o17
d = 1.5e3
e = 2.5e-2
show(a, b, c, d, e)
show(format_num(3.14159, 2), number("ff", 16))
'''
        self.assertEqual(run_kiddo(code), ["255 10 15 1500 0.025", "3.14 255"])

    def test_2_lists_and_dictionaries_methods_and_ops(self) -> None:
        code = '''
grid_row = [0] * 4
grid_row.push(9)
show(grid_row, grid_row.index_of(9), grid_row.count(0))

dups = [3, 1, 2, 3, 1]
show(dups.unique().sort())
show(flat([[1, 2], [3, 4], 5]), zip(["a", "b"], [10, 20]))

m1 = {"host": "localhost", "port": 8000}
m2 = {"port": 9000, "debug": true}
merged = m1 + m2
show(merged.host, merged.port, merged.get("missing", "fallback"), merged.has("debug"))
removed = merged.remove("debug")
show(removed, merged.keys())
'''
        out = run_kiddo(code)
        self.assertEqual(
            out,
            [
                "[0, 0, 0, 0, 9] 4 4",
                "[1, 2, 3]",
                '[1, 2, 3, 4, 5] [["a", 10], ["b", 20]]',
                "localhost 9000 fallback true",
                'true ["host", "port"]',
            ],
        )

    def test_3_string_manipulation(self) -> None:
        code = '''
raw = "  hello kiddo world  "
show(raw.trim().title())
show("a,b,c".split(",").join("-"))
show("banana".count("na"), "banana".find("na"), "banana".reverse())
show("42".pad_left(5, "0"), "12345".is_digit(), "Kiddo".is_alpha())
show(char_code("A"), from_char_code(66))
'''
        out = run_kiddo(code)
        self.assertEqual(
            out,
            [
                "Hello Kiddo World",
                "a-b-c",
                "2 2 ananab",
                "00042 true true",
                "65 B",
            ],
        )

    def test_4_mathematical_functions(self) -> None:
        code = '''
from math use sqrt, cbrt, gcd, lcm, factorial, is_prime, sin_deg, cos_deg, hypot, clamp, lerp

show(sqrt(225), cbrt(27), cbrt(-8))
show(gcd(54, 24), lcm(4, 6), factorial(6))
show(is_prime(2), is_prime(97), is_prime(100))
show(sin_deg(30), cos_deg(60), hypot(3, 4))
show(clamp(150, 0, 100), lerp(10, 20, 0.5))
show(average([10, 20, 30]), median([10, 50, 20, 40]))
'''
        out = run_kiddo(code)
        self.assertEqual(
            out,
            [
                "15 3 -2",
                "6 12 720",
                "true true false",
                "0.5 0.5 5",
                "100 15",
                "20 30",
            ],
        )

    def test_5_file_handling_lines_json_and_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            code = '''
use files
use json

files.make_dir("data")
files.write_lines("data/notes.txt", ["first", "second", "third"])
show(files.read_lines("data/notes.txt"), files.is_file("data/notes.txt"), files.is_dir("data"))

files.copy("data/notes.txt", "data/backup.txt")
files.move("data/backup.txt", "data/moved.txt")
show(files.exists("data/moved.txt"))

# CSV round-trip with smart number parsing!
students = [
    {"name": "Alex", "score": 95},
    {"name": "Sam", "score": 88}
]
files.write_csv("data/students.csv", students)
loaded_csv = files.read_csv("data/students.csv")
show(loaded_csv[0].name, loaded_csv[0].score + 5, loaded_csv.length())

# JSON module in-memory parse & stringify
parsed = json.parse('{"lang": "KIDDO", "v": 1}')
show(parsed.lang, parsed.v)
'''
            out = run_kiddo(code, base_dir=tmp_dir)
            self.assertEqual(
                out,
                [
                    '["first", "second", "third"] true true',
                    "true",
                    "Alex 100 2",
                    "KIDDO 1",
                ],
            )

    def test_6_import_system_and_circular_guard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            lib_dir = tmp_dir / "lib"
            lib_dir.mkdir()
            (lib_dir / "greetings.kid").write_text(
                'define hello(who):\n    return "Hi {who}!"\n\nMAGIC = 77\n',
                encoding="utf-8",
            )
            code = '''
from "greetings" use hello as hi, MAGIC
show(hi("Alex"), MAGIC)
'''
            self.assertEqual(run_kiddo(code, base_dir=tmp_dir), ["Hi Alex! 77"])

            # Circular import test: a.kid -> b.kid -> a.kid
            (tmp_dir / "a.kid").write_text('use "b.kid"\n', encoding="utf-8")
            (tmp_dir / "b.kid").write_text('use "a.kid"\n', encoding="utf-8")
            with self.assertRaises(KiddoRuntimeError) as ctx:
                run_kiddo('use "a.kid"\n', base_dir=tmp_dir)
            self.assertIn("Circular import", ctx.exception.message)

    def test_7_variadic_functions_closures_and_reduce(self) -> None:
        code = '''
define total_with_bonus(bonus, *nums):
    return bonus + reduce(nums, define(acc, x): acc + x, 0)

show(total_with_bonus(10, 1, 2, 3, 4))

define make_accumulator(initial):
    val = initial
    define add(x):
        val += x
        return val
    return add

acc = make_accumulator(50)
show(acc(5), acc(15), acc(30))
show(any_true([false, nothing, 1]), all_true([1, "ok", true]))
'''
        self.assertEqual(run_kiddo(code), ["20", "55 70 100", "true true"])

    def test_8_deep_recursion_and_overflow_guard(self) -> None:
        code = '''
define sum_down(n):
    if n <= 0:
        return 0
    return n + sum_down(n - 1)

show(sum_down(400))
'''
        self.assertEqual(run_kiddo(code), ["80200"])

        with self.assertRaises(KiddoRuntimeError) as ctx:
            run_kiddo("define inf(n):\n    return inf(n + 1)\ninf(1)\n")
        self.assertIn("recursion depth", ctx.exception.message.lower())

    def test_9_exception_handling_and_last_error(self) -> None:
        code = '''
steps = []
try:
    assert_true(2 + 2 == 5, "Math broke!")
catch err:
    meta = last_error()
    steps.push("{meta.kind}:{err}")
always:
    steps.push("done")

show(steps.join(" -> "))
'''
        self.assertEqual(run_kiddo(code), ["Runtime Error:Math broke! -> done"])


if __name__ == "__main__":
    unittest.main()

"""Comprehensive automated test suite for the KIDDO Phase 2 Language Engine."""

from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from kiddo.cli import main as cli_main
from kiddo.errors import (
    KiddoIndentationError,
    KiddoMathError,
    KiddoNameError,
    KiddoSyntaxError,
)
from kiddo.interpreter import Interpreter


def run_kiddo(code: str, inputs: list[str] | None = None, trace: bool = False, base_dir: Path | None = None) -> list[str]:
    """Helper to execute KIDDO code with mocked I/O and return printed lines."""
    outputs: list[str] = []
    it = iter(inputs or [])

    def fake_out(line: str) -> None:
        outputs.append(line)

    def fake_in(_prompt: str = "") -> str:
        return next(it)

    interp = Interpreter(output_fn=fake_out, input_fn=fake_in, trace=trace, base_dir=base_dir)
    interp.run_source(code, filename="test.kid")
    return outputs


class TestKiddoEngine(unittest.TestCase):
    def test_variables_types_and_interpolation(self) -> None:
        code = '''
name = "Alex"
age = 20
pi_approx = 3.14
active = true
empty = nothing

show(name)
show("Hello {name}, next year you turn {age + 1}!")
show(pi_approx, active, empty)
show(42 is Number, "hi" is Text, active is Boolean, empty is nothing)
'''
        out = run_kiddo(code)
        self.assertEqual(
            out,
            [
                "Alex",
                "Hello Alex, next year you turn 21!",
                "3.14 true nothing",
                "true true true true",
            ],
        )

    def test_math_operators_and_precedence(self) -> None:
        code = '''
show(2 + 3 * 4)
show((2 + 3) * 4)
show(10 / 2, 10 / 4, 10 // 3, 10 % 3)
show(2 ^ 3 ^ 2)
x = 10
x += 5
x *= 2
show(x)
'''
        out = run_kiddo(code)
        self.assertEqual(out, ["14", "20", "5 2.5 3 1", "512", "30"])

    def test_smart_ask_input(self) -> None:
        code = '''
a = ask("Int: ")
b = ask("Float: ")
c = ask("Leading zero ID: ")
d = ask("Name: ")
show(type_of(a), a + 8)
show(type_of(b), b * 2)
show(type_of(c), c)
show(type_of(d), d)
'''
        out = run_kiddo(code, inputs=["42", "3.5", "007", "Alex"])
        self.assertEqual(
            out,
            [
                "Number 50",
                "Number 7",
                "Text 007",
                "Text Alex",
            ],
        )

    def test_conditions_and_choose(self) -> None:
        code = '''
define classify(age):
    if age >= 18:
        return "Adult"
    else if age >= 13:
        return "Teen"
    else:
        return "Child"

show(classify(25), classify(15), classify(8))

grade = "B"
choose grade:
    when "A":
        show("Top")
    when "B", "C":
        show("Pass")
    otherwise:
        show("Retry")

label = "Even" if 10 % 2 == 0 else "Odd"
show(label)
'''
        out = run_kiddo(code)
        self.assertEqual(out, ["Adult Teen Child", "Pass", "Even"])

    def test_all_repeat_loops_and_factorial(self) -> None:
        # Factorial for 5 (120) and 0 (1 — tests that `repeat 1 to 0` runs 0 times!)
        fact_code = '''
num = ask("Enter number")
answer = 1

repeat 1 to num:
    answer = answer * current

show(answer)
'''
        self.assertEqual(run_kiddo(fact_code, inputs=["5"]), ["120"])
        self.assertEqual(run_kiddo(fact_code, inputs=["0"]), ["1"])

        # Nested loops, step, while, forever + stop + skip, repeat each
        loops_code = '''
###
Multi-line comment test inside loop script
###
items = []
repeat 4 times:
    push(items, current)
show(items)

countdown = []
repeat 5 to 1 step -2:
    push(countdown, current)
show(countdown)

# Nested loop preserves outer 'current'
pairs = []
repeat 1 to 2:
    outer = current
    repeat 1 to 2 as inner:
        push(pairs, "{outer}-{inner}")
    push(pairs, "after:{current}")
show(join(pairs, ","))

# Forever + skip + stop
n = 0
evens = []
repeat forever:
    n += 1
    if n % 2 != 0:
        skip
    push(evens, n)
    if n >= 6:
        stop
show(evens)
'''
        out = run_kiddo(loops_code)
        self.assertEqual(
            out,
            [
                "[1, 2, 3, 4]",
                "[5, 3, 1]",
                "1-1,1-2,after:1,2-1,2-2,after:2",
                "[2, 4, 6]",
            ],
        )

    def test_collections_slicing_and_higher_order(self) -> None:
        code = '''
nums = [10, 20, 30, 40, 50]
show(nums[1 to 3])
show(nums[-1])
show("KIDDO"[0 to 2])

user = {name: "Alex", score: 90}
user.score += 10
show(user.name, user["score"], "score" in user)

evens_doubled = map(filter([1, 2, 3, 4, 5, 6], define(x): x % 2 == 0), define(x): x * 10)
show(evens_doubled)
'''
        out = run_kiddo(code)
        self.assertEqual(
            out,
            [
                "[20, 30, 40]",
                "50",
                "KID",
                "Alex 100 true",
                "[20, 40, 60]",
            ],
        )

    def test_functions_defaults_named_args_and_recursion(self) -> None:
        code = '''
define greet(person = "World", punctuation = "!"):
    return "Hello, {person}{punctuation}"

define fib(n):
    if n <= 1:
        return n
    return fib(n - 1) + fib(n - 2)

show(greet())
show(greet("Alex", punctuation = "?"))
show(fib(8))
'''
        out = run_kiddo(code)
        self.assertEqual(out, ["Hello, World!", "Hello, Alex?", "21"])

    def test_blueprints_oop_and_inheritance(self) -> None:
        code = '''
blueprint Vehicle:
    define setup(brand, speed = 0):
        me.brand = brand
        me.speed = speed

    define accelerate(delta):
        me.speed += delta

blueprint ElectricCar from Vehicle:
    define setup(brand, battery = 100):
        me.brand = brand
        me.speed = 0
        me.battery = battery

    define boost():
        me.accelerate(50)
        me.battery -= 10

car = ElectricCar("Volt")
car.boost()
show(car.brand, car.speed, car.battery)
show(car is ElectricCar, car is Vehicle)
'''
        out = run_kiddo(code)
        self.assertEqual(out, ["Volt 50 90", "true true"])

    def test_try_catch_always_and_modules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            helper_file = tmp_path / "math_extra.kid"
            helper_file.write_text(
                "define triple(x):\n    return x * 3\n",
                encoding="utf-8",
            )

            code = '''
use math
use files
use "math_extra.kid" as extra

show(math.sqrt(81), extra.triple(7))

files.write_json("sample.json", {"ok": true, "items": [1, 2, 3]})
loaded = files.read_json("sample.json")
show(loaded.ok, sum(loaded.items))

log = []
try:
    push(log, "start")
    fail("Boom!")
catch err:
    push(log, "caught:{err}")
always:
    push(log, "cleanup")

show(join(log, "|"))
'''
            out = run_kiddo(code, base_dir=tmp_path)
            self.assertEqual(out, ["9 21", "true 6", "start|caught:Boom!|cleanup"])

    def test_friendly_errors_and_debugging(self) -> None:
        # 1. Missing parentheses hint: `show "Hello"`
        with self.assertRaises(KiddoSyntaxError) as ctx1:
            run_kiddo('show "Hello"\n')
        self.assertIn("parentheses", (ctx1.exception.hint or "").lower())

        # 2. Cross-language habit hint: `print("Hello")`
        with self.assertRaises(KiddoNameError) as ctx2:
            run_kiddo('print("Hello")\n')
        self.assertIn("show(", ctx2.exception.hint or "")

        # 3. Tab indentation error
        with self.assertRaises(KiddoIndentationError):
            run_kiddo("if true:\n\tshow(1)\n")

        # 4. Division by zero + formatted caret report & call stack
        bad_math = "define boom(x):\n    return 10 / x\n\nboom(0)\n"
        interp = Interpreter()
        with self.assertRaises(KiddoMathError) as ctx4:
            interp.run_source(bad_math, "boom.kid")
        report = ctx4.exception.format_report(interp.sources)
        self.assertIn("[Math Error] Cannot divide by zero!", report)
        self.assertIn("boom.kid:2:", report)
        self.assertIn("at boom", report)

        # 5. Built-in debug() and CLI --tokens / --ast / --trace
        buf = io.StringIO()
        with redirect_stdout(buf):
            exit_code = cli_main(["-c", "x = debug(2 + 3, 'sum')\nshow(x)", "--trace"])
        self.assertEqual(exit_code, 0)
        cli_out = buf.getvalue()
        self.assertIn("[DEBUG <inline>:1] sum = 5 (Number)", cli_out)
        self.assertIn("[TRACE <inline>:1]", cli_out)


if __name__ == "__main__":
    unittest.main()

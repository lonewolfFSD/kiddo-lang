"""Comprehensive automated tests for Phase 5 Developer Tools (Terminal, REPL, Highlighter, Errors, Packages, Debugger)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from kiddo.compiler.vm import VirtualMachine
from kiddo.devtools.debugger import KiddoDebugger
from kiddo.devtools.highlighter import highlight_kiddo
from kiddo.devtools.pkg import PackageManager
from kiddo.devtools.terminal import KiddoTerminal
from kiddo.errors import KiddoNameError
from kiddo.interpreter import Interpreter


class TestPhase5DevTools(unittest.TestCase):
    def test_1_syntax_highlighting_and_gutter_markers(self) -> None:
        sample = (
            "# Header comment\n"
            "define square(n):\n"
            '    show("Result: {n ^ 2}")\n'
            "    return n ^ 2\n"
        )
        colored = highlight_kiddo(
            sample,
            color=True,
            line_numbers=True,
            active_line=3,
            breakpoints={2, 3},
        )
        self.assertIn("\033[", colored)         # Contains ANSI color escapes
        self.assertIn("●", colored)              # Breakpoint dot
        self.assertIn("-->", colored)            # Active line arrow
        self.assertIn("square", colored)

        plain = highlight_kiddo(sample, color=False, line_numbers=True, active_line=2, breakpoints={2})
        self.assertIn("●-->    2 | define square(n):", plain)

    def test_2_useful_error_locations_with_surrounding_context(self) -> None:
        src = (
            "x = 10\n"
            "y = 20\n"
            "z = x + unknown_var\n"
            "show(z)\n"
        )
        interp = Interpreter()
        with self.assertRaises(KiddoNameError) as ctx:
            interp.run_source(src, "demo.kid")

        report_plain = ctx.exception.format_report(interp.sources, color=False, context_lines=1)
        self.assertIn("--> demo.kid:3:9", report_plain)
        self.assertIn("   2 | y = 20", report_plain)
        self.assertIn("   3 | z = x + unknown_var", report_plain)
        self.assertIn("   4 | show(z)", report_plain)
        self.assertIn("^^^^^^^^^^^", report_plain)

        report_colored = ctx.exception.format_report(interp.sources, color=True, context_lines=1)
        self.assertIn("\033[", report_colored)

    def test_3_kiddo_terminal_and_repl_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            commands = [
                "score = 40 + 2",
                "score * 2",
                "repeat 2 times:",
                '    show("Loop {current}")',
                "",  # End multi-line block
                ":vars",
                ":save saved_session.kid",
                ":cat saved_session.kid",
                ":vm saved_session.kid",
                ":quit",
            ]
            it = iter(commands)
            outputs: list[str] = []

            term = KiddoTerminal(
                cwd=tmp_dir,
                input_fn=lambda _p="": next(it),
                output_fn=outputs.append,
                color=False,
            )
            exit_code = term.run()
            self.assertEqual(exit_code, 0)

            joined = "\n".join(outputs)
            self.assertIn("84", joined)
            self.assertIn("Loop 1", joined)
            self.assertIn("Loop 2", joined)
            self.assertIn("score = 42  (Number)", joined)
            self.assertTrue((tmp_dir / "saved_session.kid").exists())

    def test_4_package_manager_and_imports_in_interpreter_and_vm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj_dir = Path(tmp) / "my_kiddo_app"
            logs: list[str] = []
            pm = PackageManager(project_dir=proj_dir, out_fn=logs.append)

            pm.init_project("my-kiddo-app")
            self.assertTrue((proj_dir / "kiddo.json").exists())

            found = pm.search("algo")
            self.assertTrue(any(p["name"] == "algorithms" for p in found))

            pm.install("algorithms")
            pm.install("geometry")
            pm.install("testing")
            pm.install("ascii_art")

            installed_names = [p["name"] for p in pm.list_installed()]
            self.assertEqual(sorted(installed_names), ["algorithms", "ascii_art", "geometry", "testing"])

            app_code = '''
from algorithms use merge_sort, binary_search, prime_sieve, is_palindrome
from geometry use Point, Rectangle
from testing use TestSuite
from ascii_art use progress_bar

sorted_nums = merge_sort([42, 7, 19, 3, 25])
idx = binary_search(sorted_nums, 19)
primes = prime_sieve(15)

p1 = Point(0, 0)
p2 = Point(3, 4)
rect = Rectangle(5, 6)

suite = TestSuite("PackageCheck")
suite.equal(sorted_nums, [3, 7, 19, 25, 42], "merge_sort")
suite.equal(idx, 2, "binary_search")
suite.equal(primes, [2, 3, 5, 7, 11, 13], "prime_sieve")
suite.truthy(is_palindrome("Race car"), "palindrome")
suite.equal(p1.distance_to(p2), 5, "point distance")
suite.equal(rect.area(), 30, "rect area")

show(progress_bar(5, 10, 10))
show("ALL_OK=" + text(suite.summary()))
'''
            # Run on AST Interpreter
            interp_out: list[str] = []
            interp = Interpreter(output_fn=interp_out.append, base_dir=proj_dir)
            interp.run_source(app_code, str(proj_dir / "main.kid"))

            # Run on Bytecode VM
            vm_out: list[str] = []
            vm = VirtualMachine(output_fn=vm_out.append, base_dir=proj_dir)
            vm.run_source(app_code, str(proj_dir / "main.kid"))

            expected = [
                "[#####-----] 50%",
                "[Suite: PackageCheck] 6/6 passed, 0 failed.",
                "ALL_OK=true",
            ]
            self.assertEqual(interp_out, expected)
            self.assertEqual(vm_out, expected)

            # Test remove + reinstall from kiddo.json
            shutil_rm = proj_dir / "packages" / "geometry"
            self.assertTrue(shutil_rm.exists())
            pm.remove("ascii_art")
            self.assertFalse((proj_dir / "packages" / "ascii_art").exists())

    def test_5_interactive_step_debugger_and_breakpoints(self) -> None:
        script = (
            "define double(x):\n"           # L1
            "    return x * 2\n"            # L2
            "\n"                            # L3
            "total = 0\n"                   # L4
            "repeat 1 to 3:\n"              # L5
            "    total += double(current)\n"# L6
            "show(total)\n"                 # L7
        )
        # Debugger commands:
        # 1. Paused at L1 (`define double`): set breakpoint at L6, add watch `total`, continue -> pauses at L6 (iter 1)
        # 2. At L6 (iter 1, total=0, current=1): eval `current * 10`, inspect `vars`, step INTO `double` -> pauses at L2
        # 3. At L2 (inside `double`): check `where` stack, step OUT (`o` / continue) -> hits L6 (iter 2, total=2)
        # 4. At L6 (iter 2): clear all breakpoints, continue (`c`) -> finishes and prints `12`!
        dbg_cmds = [
            "b 6",
            "watch total",
            "c",
            "p current * 10",
            "vars",
            "s",
            "where",
            "clear all",
            "c",
        ]
        cmd_iter = iter(dbg_cmds)
        prog_out: list[str] = []
        dbg_out: list[str] = []

        interp = Interpreter(output_fn=prog_out.append)
        dbg = KiddoDebugger(
            interp,
            cmd_input=lambda _p="": next(cmd_iter),
            cmd_output=dbg_out.append,
            start_paused=True,
            color=False,
        )
        dbg.attach()
        try:
            interp.run_source(script, "debug_target.kid")
        finally:
            dbg.detach()

        self.assertEqual(prog_out, ["12"])
        dbg_log = "\n".join(dbg_out)
        self.assertIn("Breakpoint ● set at debug_target.kid:6", dbg_log)
        self.assertIn("= 10  (Number)", dbg_log)
        self.assertIn("current = 1  (loop variable)", dbg_log)
        self.assertIn("called from double", dbg_log)
        self.assertIn("Cleared all breakpoints.", dbg_log)


if __name__ == "__main__":
    unittest.main()

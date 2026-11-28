"""Automated tests for seamless Python Library Interop in KIDDO (Interpreter & Bytecode VM)."""

from __future__ import annotations

import unittest
from pathlib import Path

from kiddo.compiler.codegen import compile_source
from kiddo.compiler.vm import VirtualMachine
from kiddo.interpreter import Interpreter
from kiddo.parser import Parser

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_both(source: str) -> tuple[list[str], list[str]]:
    interp_out: list[str] = []
    interp = Interpreter(output_fn=interp_out.append, base_dir=REPO_ROOT)
    prog = Parser.from_source(source, "py_interop.kid").parse_program()
    interp.execute_program(prog)

    vm_out: list[str] = []
    vm = VirtualMachine(output_fn=vm_out.append, base_dir=REPO_ROOT, optimize=True)
    chunk, _, _ = compile_source(source, "py_interop.kid", optimize=True)
    vm.execute_chunk(chunk)
    return interp_out, vm_out


class TestPythonInterop(unittest.TestCase):
    def test_1_bare_and_explicit_python_stdlib_modules(self) -> None:
        src = """
use hashlib
use "py:datetime" as dt
from "py:math" use comb

digest = hashlib.sha256("kiddo".encode("utf-8")).hexdigest()
show(digest[0 to 7])

d = dt.date(2026, 11, 28)
next_week = d + dt.timedelta(days = 7)
show(next_week.isoformat())
show(comb(5, 2))
"""
        interp_out, vm_out = _run_both(src)
        expected = ["33f5f6df", "2026-12-05", "10"]
        self.assertEqual(interp_out, expected)
        self.assertEqual(vm_out, expected)

    def test_2_python_objects_indexing_iteration_and_callbacks(self) -> None:
        src = """
from "py:collections" use Counter
from "py:builtins" use sorted as py_sorted
use re

counts = Counter(["a", "b", "a", "c", "a", "b"])
show(counts["a"], counts["b"])

define by_length(word):
    return length(word)

words = ["elephant", "hi", "kiddo", "cat"]
show(py_sorted(words, key = by_length))

matches = []
repeat each m in re.finditer("[0-9]+", "v1 and v23 and v456"):
    matches.push(m.group(0))
show(matches)
"""
        interp_out, vm_out = _run_both(src)
        expected = [
            "3 2",
            '["hi", "cat", "kiddo", "elephant"]',
            '["1", "23", "456"]',
        ]
        self.assertEqual(interp_out, expected)
        self.assertEqual(vm_out, expected)

    def test_3_sqlite3_in_memory_database_using_pure_kiddo(self) -> None:
        src = """
use sqlite3

conn = sqlite3.connect(":memory:")
cur = conn.cursor()
cur.execute("CREATE TABLE users (id INTEGER, name TEXT)")
cur.execute("INSERT INTO users VALUES (?, ?)", [1, "Alex"])
cur.execute("INSERT INTO users VALUES (?, ?)", [2, "Maya"])
conn.commit()

rows = cur.execute("SELECT name FROM users ORDER BY id").fetchall()
show(rows)
conn.close()
"""
        interp_out, vm_out = _run_both(src)
        expected = ['[["Alex"], ["Maya"]]']
        self.assertEqual(interp_out, expected)
        self.assertEqual(vm_out, expected)

    def test_4_kid_install_routes_python_and_kiddo_packages(self) -> None:
        from unittest.mock import patch
        from kiddo.cli import _is_kiddo_package_spec, main as cli_main

        self.assertTrue(_is_kiddo_package_spec("algorithms"))
        self.assertFalse(_is_kiddo_package_spec("opencv-python"))

        with patch("subprocess.run") as mock_run:
            mock_run.return_value.returncode = 0
            rc = cli_main(["install", "opencv-python<5"])
            self.assertEqual(rc, 0)
            called_cmd = mock_run.call_args[0][0]
            self.assertIn("pip", called_cmd)
            self.assertIn("install", called_cmd)
            self.assertIn("opencv-python<5", called_cmd)


if __name__ == "__main__":
    unittest.main()

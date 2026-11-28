"""
Automated Test Suite for KIDDO v1.1 Developer Tooling Upgrades:
1. `kiddo fmt` Auto-Formatter (`kiddo/devtools/formatter.py`)
2. `kiddo lsp` Language Server (`kiddo/devtools/lsp.py` — Diagnostics, Completion, Hover, Go-to-Definition, Symbols, Formatting)
3. Zero-Python Self-Contained Standalone `.exe` Builder (`kiddo/compiler/packager.py`)
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from kiddo.compiler.packager import build_standalone
from kiddo.devtools.formatter import format_kiddo_source, format_path
from kiddo.devtools.lsp import KiddoLanguageServer, path_to_uri

REPO_ROOT = Path(__file__).resolve().parent.parent


def _encode_lsp_frame(payload: dict[str, Any]) -> bytes:
    raw = json.dumps(payload).encode("utf-8")
    return f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw


def _decode_lsp_frames(raw_bytes: bytes) -> list[dict[str, Any]]:
    buf = raw_bytes
    messages: list[dict[str, Any]] = []
    while buf:
        sep = buf.find(b"\r\n\r\n")
        if sep == -1:
            break
        header = buf[:sep].decode("ascii")
        length = 0
        for line in header.splitlines():
            if line.lower().startswith("content-length:"):
                length = int(line.split(":", 1)[1].strip())
        body = buf[sep + 4 : sep + 4 + length]
        buf = buf[sep + 4 + length :]
        messages.append(json.loads(body.decode("utf-8")))
    return messages


class TestKiddoV11Tooling(unittest.TestCase):
    def test_1_kiddo_fmt_canonical_formatting_and_idempotence(self) -> None:
        messy = (
            "blueprint   Hero:\n"
            "\tdefine setup(name,hp=100):\n"
            "\t\tme.name=name\n"
            "\t\tme.hp=hp+25*2#starting boost\n"
            "\n\n\n\n"
            "items=[10,20,30]\n"
            'meta={"role":"mage","lvl":5}\n'
            "repeat 1 to 5 step 2:\n"
            '  show("Item {current}: {items[0]}")\n'
        )
        formatted = format_kiddo_source(messy, "messy.kid")
        expected = (
            "blueprint Hero:\n"
            "    define setup(name, hp = 100):\n"
            "        me.name = name\n"
            "        me.hp = hp + 25 * 2  # starting boost\n"
            "\n"
            "items = [10, 20, 30]\n"
            'meta = {"role": "mage", "lvl": 5}\n'
            "repeat 1 to 5 step 2:\n"
            '    show("Item {current}: {items[0]}")\n'
        )
        self.assertEqual(formatted, expected)
        # Idempotence: formatting already-formatted code produces identical output
        self.assertEqual(format_kiddo_source(formatted, "clean.kid"), formatted)

        # Directory formatting & `--check` behavior
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.kid"
            p.write_text("x=1+2\nshow(x)\n", encoding="utf-8")
            changed_check, total = format_path(Path(tmp), check_only=True)
            self.assertEqual((changed_check, total), (1, 1))
            changed_apply, _ = format_path(Path(tmp), check_only=False)
            self.assertEqual(changed_apply, 1)
            changed_after, _ = format_path(Path(tmp), check_only=True)
            self.assertEqual(changed_after, 0)

    def test_2_kiddo_lsp_diagnostics_hover_definition_symbols_and_format(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            helper_file = tmp_dir / "math_utils.kid"
            helper_file.write_text(
                "# Doubles a given number\ndefine double_val(n):\n    return n * 2\n",
                encoding="utf-8",
            )
            main_file = tmp_dir / "main.kid"
            main_src = (
                'use "math_utils.kid"\n\n'
                "blueprint Player:\n"
                "    define setup(name):\n"
                "        me.name = name\n\n"
                'hero = Player("Aria")\n'
                "ans = double_val(21)\n"
                'show(reverse("kiddo"))\n'
            )
            main_file.write_text(main_src, encoding="utf-8")
            main_uri = path_to_uri(main_file)
            helper_uri = path_to_uri(helper_file)

            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "method": "initialized", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "method": "textDocument/didOpen",
                    "params": {"textDocument": {"uri": main_uri, "languageId": "kiddo", "version": 1, "text": main_src}},
                },
                # Hover on built-in `reverse` (line 8, col 6)
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "textDocument/hover",
                    "params": {"textDocument": {"uri": main_uri}, "position": {"line": 8, "character": 6}},
                },
                # Hover on imported user function `double_val` (line 7, col 8)
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "textDocument/hover",
                    "params": {"textDocument": {"uri": main_uri}, "position": {"line": 7, "character": 8}},
                },
                # Go-to-Definition on `Player` (line 6, col 8) -> jumps to line 2 in main.kid
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "textDocument/definition",
                    "params": {"textDocument": {"uri": main_uri}, "position": {"line": 6, "character": 8}},
                },
                # Cross-file Go-to-Definition on `double_val` (line 7, col 8) -> jumps to math_utils.kid!
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "textDocument/definition",
                    "params": {"textDocument": {"uri": main_uri}, "position": {"line": 7, "character": 8}},
                },
                # Document Symbols (Outline)
                {
                    "jsonrpc": "2.0",
                    "id": 6,
                    "method": "textDocument/documentSymbol",
                    "params": {"textDocument": {"uri": main_uri}},
                },
                # Introduce a syntax error -> verify live `publishDiagnostics` emits red squiggle + Hint!
                {
                    "jsonrpc": "2.0",
                    "method": "textDocument/didChange",
                    "params": {
                        "textDocument": {"uri": main_uri, "version": 2},
                        "contentChanges": [{"text": "if score > 10\n    show(score)\n"}],
                    },
                },
                # Formatting via LSP
                {
                    "jsonrpc": "2.0",
                    "method": "textDocument/didChange",
                    "params": {
                        "textDocument": {"uri": main_uri, "version": 3},
                        "contentChanges": [{"text": "x=10+20\nshow(x)\n"}],
                    },
                },
                {
                    "jsonrpc": "2.0",
                    "id": 7,
                    "method": "textDocument/formatting",
                    "params": {"textDocument": {"uri": main_uri}, "options": {"tabSize": 4, "insertSpaces": True}},
                },
                {"jsonrpc": "2.0", "id": 8, "method": "shutdown", "params": {}},
                {"jsonrpc": "2.0", "method": "exit", "params": {}},
            ]

            in_buf = io.BytesIO(b"".join(_encode_lsp_frame(r) for r in requests))
            out_buf = io.BytesIO()

            srv = KiddoLanguageServer(instream=in_buf, outstream=out_buf)
            exit_code = srv.serve_forever()
            self.assertEqual(exit_code, 0)

            responses = _decode_lsp_frames(out_buf.getvalue())
            by_id = {m["id"]: m["result"] for m in responses if "id" in m}
            diag_events = [m["params"] for m in responses if m.get("method") == "textDocument/publishDiagnostics"]

            # 1. Capabilities advertised
            caps = by_id[1]["capabilities"]
            self.assertTrue(caps["hoverProvider"])
            self.assertTrue(caps["definitionProvider"])
            self.assertTrue(caps["documentSymbolProvider"])
            self.assertTrue(caps["documentFormattingProvider"])

            # 2. Hover on `reverse` & imported `double_val`
            self.assertIn("reverse(seq)", by_id[2]["contents"]["value"])
            self.assertIn("define double_val(n)", by_id[3]["contents"]["value"])
            self.assertIn("Doubles a given number", by_id[3]["contents"]["value"])

            # 3. Go-to-Definition in-file & cross-file
            self.assertEqual(by_id[4]["uri"], main_uri)
            self.assertEqual(by_id[4]["range"]["start"]["line"], 2)
            self.assertEqual(by_id[5]["uri"], helper_uri)
            self.assertEqual(by_id[5]["range"]["start"]["line"], 1)

            # 4. Document symbols hierarchy (`Player` blueprint with `setup` child method)
            sym_names = [s["name"] for s in by_id[6]]
            self.assertIn("Player", sym_names)
            player_sym = next(s for s in by_id[6] if s["name"] == "Player")
            self.assertEqual(player_sym["children"][0]["name"], "setup")

            # 5. Live error diagnostics on syntax error
            err_diags = [d["diagnostics"] for d in diag_events if d["diagnostics"]]
            self.assertTrue(len(err_diags) >= 1)
            self.assertIn("Hint:", err_diags[0][0]["message"])

            # 6. Formatting edit returned
            edits = by_id[7]
            self.assertEqual(len(edits), 1)
            self.assertEqual(edits[0]["newText"], "x = 10 + 20\nshow(x)\n")

    @unittest.skipUnless(os.name == "nt", "Windows standalone .exe test")
    def test_3_zero_python_self_contained_exe_runs_without_host_python_on_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            src_kid = tmp_dir / "standalone_probe.kid"
            src_kid.write_text(
                'from math use sqrt\nword = "kiddo"\nshow("Standalone OK:", sqrt(81), word.reverse())\n',
                encoding="utf-8",
            )
            out_exe = tmp_dir / "standalone_probe.exe"
            arts = build_standalone(src_kid, output_path=out_exe, optimize=True, standalone=True)
            self.assertTrue(arts.bundled_runtime)
            self.assertIsNotNone(arts.exe_path)
            assert arts.exe_path is not None and arts.exe_path.is_file()
            # Self-contained .exe embeds runtime.zip (> 3 MB)
            self.assertGreater(arts.exe_path.stat().st_size, 3 * 1024 * 1024)

            # Execute with PATH stripped strictly to Windows System32 (NO host Python on PATH!)
            clean_env = {
                "SystemRoot": os.environ.get("SystemRoot", r"C:\Windows"),
                "LOCALAPPDATA": os.environ.get("LOCALAPPDATA", tmp),
                "TEMP": tmp,
                "TMP": tmp,
                "PATH": r"C:\Windows\System32;C:\Windows",
            }
            proc = subprocess.run(
                [str(arts.exe_path)],
                env=clean_env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, msg=f"stderr:\n{proc.stderr}")
            self.assertEqual(proc.stdout.strip(), "Standalone OK: 9 oddik")


if __name__ == "__main__":
    unittest.main()

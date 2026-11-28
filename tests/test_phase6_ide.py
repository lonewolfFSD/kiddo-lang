"""Automated tests for Phase 6 KIDDO Studio IDE (Editor, Highlighting, Autocomplete, Error Squiggles, Run/Stop, Terminal, Explorer, Visual Debugger)."""

from __future__ import annotations

import queue
import time
import tkinter as tk
import unittest
from pathlib import Path

from kiddo.ide.app import KiddoStudioApp
from kiddo.ide.editor import check_live_syntax, compute_autocomplete_items
from kiddo.ide.runner import DebugSnapshot, IDEEvent, IDERunner
from kiddo.ide.server import create_studio_server

REPO_ROOT = Path(__file__).resolve().parent.parent


def _wait_for_event(runner: IDERunner, target_kinds: set[str], timeout: float = 5.0) -> list[IDEEvent]:
    collected: list[IDEEvent] = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            ev = runner.events.get(timeout=0.05)
            collected.append(ev)
            if ev.kind in target_kinds:
                return collected
        except queue.Empty:
            pass
    raise TimeoutError(f"Timed out waiting for IDE events {target_kinds}. Got: {[e.kind for e in collected]}")


class TestPhase6IDE(unittest.TestCase):
    def test_1_autocomplete_engine(self) -> None:
        buf = (
            "define calculate_bonus(salary):\n"
            "    return salary * 0.1\n\n"
            "player_score = 250\n"
        )
        # 1. User-defined function & variable completions
        c_fn = compute_autocomplete_items(buf, "calc")
        self.assertIn(("calculate_bonus", "user-fn"), c_fn)

        c_var = compute_autocomplete_items(buf, "    x = play")
        self.assertIn(("player_score", "var"), c_var)

        # 2. Built-ins & keywords
        c_bi = compute_autocomplete_items(buf, "sh")
        self.assertIn(("show", "builtin"), c_bi)

        c_kw = compute_autocomplete_items(buf, "rep")
        self.assertIn(("repeat", "keyword"), c_kw)

        # 3. Module completion after `use ` / `from `
        c_mod = compute_autocomplete_items(buf, "use ma")
        self.assertIn(("math", "module"), c_mod)
        c_pkg = compute_autocomplete_items(buf, "from algo")
        self.assertIn(("algorithms", "module"), c_pkg)

        # 4. Dot-method completion
        c_dot = compute_autocomplete_items(buf, "name.up")
        self.assertIn(("upper", "method"), c_dot)

    def test_2_live_syntax_error_checker(self) -> None:
        self.assertIsNone(check_live_syntax('name = "Alex"\nshow(name)\n', "ok.kid"))

        err = check_live_syntax("if age >= 18\n    show(age)\n", "broken.kid")
        self.assertIsNotNone(err)
        assert err is not None and err.span is not None
        self.assertEqual(err.span.line, 1)
        self.assertIn(":", err.message)

    def test_3_nonblocking_run_ask_and_stop_button(self) -> None:
        runner = IDERunner()

        # Part A: Interactive `ask()` + `show()` round-trip
        ask_script = 'n = ask("Num: ")\nshow(n ^ 2)\n'
        runner.start(ask_script, "ask_test.kid", REPO_ROOT, use_vm=False)
        evs1 = _wait_for_event(runner, {"ask"})
        self.assertEqual(evs1[-1].payload, "Num: ")
        runner.submit_input("9")
        evs2 = _wait_for_event(runner, {"finished"})
        stdouts = [e.payload for e in evs1 + evs2 if e.kind == "stdout"]
        self.assertEqual(stdouts, ["81"])

        # Part B: Stop button immediately interrupts an infinite `repeat forever:` loop on Bytecode VM!
        inf_script = "x = 0\nrepeat forever:\n    x += 1\n"
        runner.start(inf_script, "inf.kid", REPO_ROOT, use_vm=True)
        time.sleep(0.08)
        self.assertTrue(runner.is_running)
        runner.stop()
        evs_stop = _wait_for_event(runner, {"finished"}, timeout=3.0)
        self.assertEqual(evs_stop[-1].payload, "[Stopped]")
        self.assertFalse(runner.is_running)

    def test_4_visual_debugger_breakpoints_variables_and_watch_eval(self) -> None:
        script = (
            "answer = 1\n"                  # L1
            "repeat 1 to 4:\n"              # L2
            "    answer = answer * current\n"# L3
            "show(answer)\n"                # L4
        )
        runner = IDERunner()
        runner.start(script, "fact_dbg.kid", REPO_ROOT, debug_mode=True, breakpoints={3})

        # Pauses at breakpoint line 3 on iteration 1 (`current == 1`, `answer == 1`)
        evs = _wait_for_event(runner, {"paused"})
        snap1: DebugSnapshot = evs[-1].payload
        self.assertEqual(snap1.line, 3)
        var_dict = {name: val for name, val, _ in snap1.variables}
        self.assertEqual(var_dict["current"], "1")
        self.assertEqual(var_dict["answer"], "1")

        # Live expression evaluation while paused!
        self.assertEqual(runner.evaluate_in_paused_scope("answer + 99"), "100 (Number)")

        # Clear breakpoints and continue to completion
        runner.set_breakpoints(set())
        runner.debug_command("continue")
        evs_end = _wait_for_event(runner, {"finished"})
        outputs = [e.payload for e in evs + evs_end if e.kind == "stdout"]
        self.assertEqual(outputs, ["24"])

    def test_5_full_kiddo_studio_gui_integration(self) -> None:
        root = tk.Tk()
        root.withdraw()
        try:
            app = KiddoStudioApp(root, workspace_dir=REPO_ROOT)
            ed = app.current_editor()
            self.assertIsNotNone(ed)
            assert ed is not None

            # Verify syntax highlighting tags were applied to the initial opened `.kid` file
            self.assertTrue(len(ed.text.tag_ranges("syn_keyword")) > 0)
            self.assertTrue(len(ed.text.tag_ranges("syn_string")) > 0)

            # Verify Project Explorer populated workspace entries
            self.assertGreater(len(app.explorer.tree.get_children()), 0)

            # Verify Bytecode Disassembly Inspector populates
            app.inspect_bytecode()
            bc_dump = app.inspector.bc_text.get("1.0", "end-1c")
            self.assertIn("KIDDO BYTECODE DISASSEMBLY", bc_dump)

            # Verify Embedded KIDDO Terminal REPL inside bottom console
            app.console.repl_entry.insert(0, "2 ^ 10")
            app.console._run_repl_command(tk.Event())
            repl_content = app.console.repl_text.get("1.0", "end-1c")
            self.assertIn("1024", repl_content)

            # Verify Live Error Highlighting updates status bar on syntax error
            bad_tab = app.new_file_tab("if x > 10\n    show(x)\n")
            bad_tab._run_live_lint()
            self.assertIsNotNone(bad_tab.last_syntax_error)
            self.assertIn("Syntax Error", app.diag_label.cget("text"))
        finally:
            root.destroy()

    def test_6_chromium_workbench_http_server_end_to_end(self) -> None:
        import json
        import threading
        import urllib.request

        server, state, base_url = create_studio_server(workspace_dir=REPO_ROOT)
        th = threading.Thread(target=server.serve_forever, daemon=True)
        th.start()
        try:
            # 1. Static workbench HTML/CSS/JS served cleanly
            html = urllib.request.urlopen(f"{base_url}/", timeout=5).read().decode("utf-8")
            css = urllib.request.urlopen(f"{base_url}/static/studio.css", timeout=5).read().decode("utf-8")
            js = urllib.request.urlopen(f"{base_url}/static/studio.js", timeout=5).read().decode("utf-8")
            self.assertIn("KIDDO Studio", html)
            self.assertIn("--bg-editor", css)
            self.assertIn("renderEditorOverlay", js)

            # 2. Workspace tree & initial file
            ws_data = json.loads(urllib.request.urlopen(f"{base_url}/api/workspace", timeout=5).read().decode("utf-8"))
            self.assertGreater(len(ws_data["tree"]), 0)
            self.assertIsNotNone(ws_data["initial_file"])

            def _post(route: str, payload: dict) -> dict:
                req = urllib.request.Request(
                    f"{base_url}{route}",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                return json.loads(urllib.request.urlopen(req, timeout=5).read().decode("utf-8"))

            # 3. Live linter, autocomplete, terminal & bytecode inspector routes
            lint_bad = _post("/api/lint", {"source": "if true\n    show(1)\n", "filename": "t.kid"})
            self.assertFalse(lint_bad["ok"])
            self.assertEqual(lint_bad["line"], 1)

            ac_res = _post("/api/autocomplete", {"source": "", "line_prefix": "rep"})
            self.assertTrue(any(it["label"] == "repeat" for it in ac_res["items"]))

            bc_res = _post("/api/bytecode", {"source": "show(2 + 3 * 4)\n", "filename": "t.kid"})
            self.assertTrue(bc_res["ok"])
            self.assertIn("14", bc_res["bytecode"])

            term_res = _post("/api/terminal", {"command": "2 ^ 8"})
            self.assertIn("256", term_res["output"])

            # 4. Run on Bytecode VM & poll output
            _post("/api/run", {"source": 'show("Studio VM OK")\n', "filename": "t.kid", "use_vm": True})
            deadline = time.monotonic() + 5.0
            seen_out: list[str] = []
            while time.monotonic() < deadline:
                poll_res = json.loads(urllib.request.urlopen(f"{base_url}/api/poll?wait=0.2", timeout=5).read().decode("utf-8"))
                for ev in poll_res["events"]:
                    if ev["kind"] == "stdout":
                        seen_out.append(ev["payload"])
                if not poll_res["running"] and seen_out:
                    break
            self.assertEqual(seen_out, ["Studio VM OK"])

            # 5. Verify heartbeat & window-close lifecycle (prevents Edge handoff 127.0.0.1 error)
            self.assertTrue(state.client_connected)
            ping_res = json.loads(urllib.request.urlopen(f"{base_url}/api/ping", timeout=5).read().decode("utf-8"))
            self.assertTrue(ping_res["ok"])

            # Refresh scenario: window-closed followed immediately by a ping cancels shutdown
            state.schedule_graceful_close(delay=0.2)
            urllib.request.urlopen(f"{base_url}/api/ping", timeout=5).read()
            time.sleep(0.3)
            self.assertFalse(state.shutdown_event.is_set())

            # Real close scenario: window-closed with no new requests triggers shutdown_event
            state.schedule_graceful_close(delay=0.15)
            self.assertTrue(state.shutdown_event.wait(timeout=1.5))
        finally:
            state.runner.stop()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()

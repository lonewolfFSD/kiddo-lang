"""Legacy Tkinter fallback window (`KiddoStudioApp`) retained for headless/non-Chromium environments."""

from __future__ import annotations

import queue
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Optional

from kiddo import __version__
from kiddo.compiler.bytecode import disassemble
from kiddo.compiler.codegen import compile_source
from kiddo.compiler.ir import format_ir
from kiddo.compiler.packager import build_standalone
from kiddo.devtools.pkg import PackageManager
from kiddo.devtools.registry_packages import OFFICIAL_PACKAGES
from kiddo.errors import KiddoError
from kiddo.ide import theme
from kiddo.ide.editor import CodeEditor
from kiddo.ide.panels import DebugInspectorPanel, IntegratedConsole, ProjectExplorer
from kiddo.ide.runner import DebugSnapshot, IDERunner

STARTER_TEMPLATE = '''# Welcome to KIDDO Studio!
name = ask("What is your name? ")
repeat 1 to 5:
    show("  {current} ^ 2 = {current ^ 2}")
'''


class KiddoStudioApp:
    """Tkinter fallback window when no Chromium/browser app host is available."""

    def __init__(
        self,
        root: tk.Tk,
        workspace_dir: Optional[Path] = None,
        initial_file: Optional[Path] = None,
    ) -> None:
        self.root = root
        self.workspace_dir = (workspace_dir or Path.cwd()).resolve()
        self.runner = IDERunner()
        self.editors: dict[str, CodeEditor] = {}
        self._untitled_counter = 1

        self.root.title(f"KIDDO Studio v{__version__} — {self.workspace_dir}")
        self.root.geometry("1320x820")
        self.root.configure(bg=theme.BG_DARKEST)

        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        self.h_paned = tk.PanedWindow(self.root, orient=tk.HORIZONTAL, bg=theme.BG_DARKEST, sashwidth=4, bd=0)
        self.h_paned.pack(fill=tk.BOTH, expand=True)

        self.explorer = ProjectExplorer(
            self.h_paned,
            root_dir=self.workspace_dir,
            on_open_file=self.open_file_in_tab,
            on_new_file=self.new_file_tab,
            on_open_folder=lambda: None,
            on_open_packages=lambda: None,
        )
        self.h_paned.add(self.explorer, minsize=190, width=230)

        self.v_paned = tk.PanedWindow(self.h_paned, orient=tk.VERTICAL, bg=theme.BG_DARKEST, sashwidth=4, bd=0)
        self.h_paned.add(self.v_paned, minsize=480, width=760)

        editor_container = tk.Frame(self.v_paned, bg=theme.BG_EDITOR)
        self.editor_tabs = ttk.Notebook(editor_container)
        self.editor_tabs.pack(fill=tk.BOTH, expand=True)
        self.v_paned.add(editor_container, minsize=300, height=500)

        self.console = IntegratedConsole(
            self.v_paned,
            workspace_dir=self.workspace_dir,
            on_submit_ask=self.runner.submit_input,
        )
        self.v_paned.add(self.console, minsize=160, height=240)

        self.inspector = DebugInspectorPanel(
            self.h_paned,
            on_debug_action=self.runner.debug_command,
            on_eval_watch=self.runner.evaluate_in_paused_scope,
        )
        self.h_paned.add(self.inspector, minsize=250, width=320)

        sbar = tk.Frame(self.root, bg=theme.BG_DARKEST, padx=10, pady=4)
        sbar.pack(fill=tk.X, side=tk.BOTTOM)
        self.diag_label = tk.Label(sbar, text="✔ Syntax OK", bg=theme.BG_DARKEST, fg=theme.ACCENT_GREEN)
        self.diag_label.pack(side=tk.LEFT)
        self.cursor_label = tk.Label(sbar, text="Ln 1, Col 1", bg=theme.BG_DARKEST, fg=theme.FG_SUBTEXT)
        self.cursor_label.pack(side=tk.RIGHT)

        if initial_file and initial_file.is_file():
            self.open_file_in_tab(initial_file)
        else:
            sample = self.workspace_dir / "examples" / "phase3_showcase.kid"
            if sample.is_file():
                self.open_file_in_tab(sample)
            else:
                self.new_file_tab(initial_text=STARTER_TEMPLATE)

    def current_editor(self) -> Optional[CodeEditor]:
        sel = self.editor_tabs.select()
        return self.editors.get(sel) if sel else None

    def new_file_tab(self, initial_text: str = "") -> CodeEditor:
        name = f"untitled_{self._untitled_counter}.kid"
        self._untitled_counter += 1
        ed = CodeEditor(
            self.editor_tabs,
            initial_text=initial_text,
            on_diagnostics=self._update_diagnostics_bar,
            on_breakpoints_change=self.runner.set_breakpoints,
        )
        self.editor_tabs.add(ed, text=f"  {name}  ")
        self.editors[str(ed)] = ed
        self.editor_tabs.select(ed)
        return ed

    def open_file_in_tab(self, path: Path) -> CodeEditor:
        resolved = path.resolve()
        content = resolved.read_text(encoding="utf-8")
        ed = CodeEditor(
            self.editor_tabs,
            filepath=resolved,
            initial_text=content,
            on_diagnostics=self._update_diagnostics_bar,
            on_breakpoints_change=self.runner.set_breakpoints,
        )
        self.editor_tabs.add(ed, text=f"  {resolved.name}  ")
        self.editors[str(ed)] = ed
        self.editor_tabs.select(ed)
        return ed

    def inspect_bytecode(self) -> None:
        ed = self.current_editor()
        if ed is None:
            return
        fname = ed.filepath.name if ed.filepath else "untitled.kid"
        chunk, ir_mod, _ = compile_source(ed.get_text(), fname, optimize=True)
        self.inspector.show_bytecode_listing(f"{disassemble(chunk)}\n\n{format_ir(ir_mod)}")

    def _update_diagnostics_bar(self, err: Optional[KiddoError]) -> None:
        if err is None:
            self.diag_label.configure(text="✔ Syntax OK", fg=theme.ACCENT_GREEN)
        else:
            self.diag_label.configure(text=f"✖ [{err.kind}] {err.message}", fg=theme.ACCENT_RED)

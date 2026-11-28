"""
KIDDO Studio Side & Bottom Dock Panels:
1. `ProjectExplorer` — Workspace file & folder tree browser
2. `IntegratedConsole` — Program Output + Interactive `ask()` Bar + Embedded KIDDO REPL Terminal
3. `DebugInspectorPanel` — Visual Step Debugger controls, Live Variable Table, Call Stack, Watch Eval & Bytecode View
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Callable, Optional

from kiddo.devtools.terminal import KiddoTerminal
from kiddo.ide import theme
from kiddo.ide.runner import DebugSnapshot

IGNORED_NAMES = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache", ".vscode"}


# ============================================================================
# 1. Left Dock: Project Explorer
# ============================================================================

class ProjectExplorer(tk.Frame):
    """Directory tree explorer for opening `.kid` files and managing workspace folders."""

    def __init__(
        self,
        master: tk.Misc,
        root_dir: Path,
        on_open_file: Callable[[Path], None],
        on_new_file: Callable[[], None],
        on_open_folder: Callable[[], None],
        on_open_packages: Callable[[], None],
    ) -> None:
        super().__init__(master, bg=theme.BG_SIDEBAR)
        self.root_dir = root_dir.resolve()
        self.on_open_file = on_open_file
        self._node_paths: dict[str, Path] = {}

        # Header
        hdr = tk.Frame(self, bg=theme.BG_DARKEST, padx=8, pady=6)
        hdr.pack(fill=tk.X)
        tk.Label(
            hdr,
            text="EXPLORER",
            bg=theme.BG_DARKEST,
            fg=theme.FG_SUBTEXT,
            font=theme.FONT_UI_BOLD,
        ).pack(side=tk.LEFT)

        btn_bar = tk.Frame(self, bg=theme.BG_SIDEBAR, padx=6, pady=4)
        btn_bar.pack(fill=tk.X)
        for lbl, cmd in (
            ("+ .kid", on_new_file),
            ("Folder", on_open_folder),
            ("Refresh", self.refresh),
            ("Pkgs", on_open_packages),
        ):
            b = tk.Button(
                btn_bar,
                text=lbl,
                command=cmd,
                bg=theme.BG_SURFACE,
                fg=theme.FG_TEXT,
                activebackground=theme.BG_HOVER,
                activeforeground=theme.FG_TEXT,
                font=theme.FONT_UI_SMALL,
                bd=0,
                padx=6,
                pady=2,
                cursor="hand2",
            )
            b.pack(side=tk.LEFT, padx=2)

        self.dir_label = tk.Label(
            self,
            text=self.root_dir.name,
            anchor="w",
            bg=theme.BG_SIDEBAR,
            fg=theme.ACCENT_BLUE,
            font=theme.FONT_UI_BOLD,
            padx=8,
            pady=2,
        )
        self.dir_label.pack(fill=tk.X)

        tree_frame = tk.Frame(self, bg=theme.BG_SIDEBAR)
        tree_frame.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)

        self.tree = ttk.Treeview(tree_frame, show="tree", selectmode="browse")
        yscroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        yscroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.tree.bind("<Double-1>", self._on_double_click)
        self.refresh()

    def set_root(self, new_dir: Path) -> None:
        self.root_dir = new_dir.resolve()
        self.dir_label.configure(text=self.root_dir.name or str(self.root_dir))
        self.refresh()

    def refresh(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        self._node_paths.clear()
        if self.root_dir.is_dir():
            self._populate_dir("", self.root_dir, depth=0)

    def _populate_dir(self, parent_id: str, directory: Path, depth: int) -> None:
        if depth > 4:
            return
        try:
            entries = sorted(directory.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return

        for entry in entries:
            if entry.name in IGNORED_NAMES or entry.name.startswith("."):
                continue
            icon = "📁 " if entry.is_dir() else ("🚀 " if entry.suffix == ".kid" else "📄 ")
            node_id = self.tree.insert(
                parent_id,
                tk.END,
                text=f"{icon}{entry.name}",
                open=(depth == 0 and entry.name == "examples"),
            )
            self._node_paths[node_id] = entry
            if entry.is_dir():
                self._populate_dir(node_id, entry, depth + 1)

    def _on_double_click(self, _event: tk.Event) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        p = self._node_paths.get(sel[0])
        if p and p.is_file():
            self.on_open_file(p)


# ============================================================================
# 2. Bottom Dock: Integrated Output Console + Interactive KIDDO Terminal
# ============================================================================

class IntegratedConsole(tk.Frame):
    """Tabbed bottom panel with Program Output/`ask()` bar and live KIDDO REPL Terminal."""

    def __init__(
        self,
        master: tk.Misc,
        workspace_dir: Path,
        on_submit_ask: Callable[[str], None],
    ) -> None:
        super().__init__(master, bg=theme.BG_SIDEBAR)
        self.on_submit_ask = on_submit_ask
        self._waiting_for_ask: bool = False

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill=tk.BOTH, expand=True)

        # --- Tab 1: Program Run Output & Interactive `ask()` Input ---
        self.out_tab = tk.Frame(self.notebook, bg=theme.BG_DARKEST)
        self.notebook.add(self.out_tab, text="  ▶ Output & Input  ")

        out_top = tk.Frame(self.out_tab, bg=theme.BG_DARKEST)
        out_top.pack(fill=tk.BOTH, expand=True)

        self.out_text = tk.Text(
            out_top,
            bg=theme.BG_DARKEST,
            fg=theme.FG_TEXT,
            font=theme.FONT_CODE,
            height=8,
            bd=0,
            padx=10,
            pady=6,
            state=tk.DISABLED,
        )
        out_scroll = tk.Scrollbar(out_top, orient=tk.VERTICAL, command=self.out_text.yview)
        self.out_text.configure(yscrollcommand=out_scroll.set)
        self.out_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        out_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.out_text.tag_configure("stdout", foreground=theme.FG_TEXT)
        self.out_text.tag_configure("stderr", foreground=theme.ACCENT_RED)
        self.out_text.tag_configure("prompt", foreground=theme.ACCENT_YELLOW, font=theme.FONT_CODE_BOLD)
        self.out_text.tag_configure("user_in", foreground=theme.ACCENT_GREEN, font=theme.FONT_CODE_BOLD)
        self.out_text.tag_configure("meta", foreground=theme.FG_MUTED)

        ask_bar = tk.Frame(self.out_tab, bg=theme.BG_SIDEBAR, padx=8, pady=4)
        ask_bar.pack(fill=tk.X)

        self.ask_label = tk.Label(
            ask_bar,
            text="Input (idle):",
            bg=theme.BG_SIDEBAR,
            fg=theme.FG_MUTED,
            font=theme.FONT_UI_BOLD,
        )
        self.ask_label.pack(side=tk.LEFT, padx=(0, 6))

        self.ask_entry = tk.Entry(
            ask_bar,
            bg=theme.BG_SURFACE,
            fg=theme.FG_TEXT,
            insertbackground=theme.ACCENT_GREEN,
            font=theme.FONT_CODE,
            bd=0,
            state=tk.DISABLED,
            disabledbackground=theme.BG_DARKEST,
        )
        self.ask_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3, padx=(0, 6))
        self.ask_entry.bind("<Return>", self._send_ask_input)

        self.send_btn = tk.Button(
            ask_bar,
            text="Send ↵",
            command=self._send_ask_input,
            bg=theme.BG_SURFACE,
            fg=theme.FG_TEXT,
            font=theme.FONT_UI_SMALL,
            bd=0,
            padx=8,
            state=tk.DISABLED,
        )
        self.send_btn.pack(side=tk.LEFT, padx=(0, 6))

        tk.Button(
            ask_bar,
            text="Clear",
            command=self.clear_output,
            bg=theme.BG_SURFACE,
            fg=theme.FG_SUBTEXT,
            font=theme.FONT_UI_SMALL,
            bd=0,
            padx=8,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        # --- Tab 2: Interactive KIDDO Developer Terminal (REPL) ---
        self.repl_tab = tk.Frame(self.notebook, bg=theme.BG_DARKEST)
        self.notebook.add(self.repl_tab, text="  >_ KIDDO Terminal  ")

        repl_top = tk.Frame(self.repl_tab, bg=theme.BG_DARKEST)
        repl_top.pack(fill=tk.BOTH, expand=True)

        self.repl_text = tk.Text(
            repl_top,
            bg=theme.BG_DARKEST,
            fg=theme.FG_TEXT,
            font=theme.FONT_CODE,
            height=8,
            bd=0,
            padx=10,
            pady=6,
            state=tk.DISABLED,
        )
        repl_scroll = tk.Scrollbar(repl_top, orient=tk.VERTICAL, command=self.repl_text.yview)
        self.repl_text.configure(yscrollcommand=repl_scroll.set)
        self.repl_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        repl_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.repl_text.tag_configure("cmd", foreground=theme.ACCENT_BLUE, font=theme.FONT_CODE_BOLD)
        self.repl_text.tag_configure("out", foreground=theme.FG_TEXT)

        repl_bar = tk.Frame(self.repl_tab, bg=theme.BG_SIDEBAR, padx=8, pady=4)
        repl_bar.pack(fill=tk.X)
        tk.Label(
            repl_bar,
            text="kiddo>",
            bg=theme.BG_SIDEBAR,
            fg=theme.ACCENT_GREEN,
            font=theme.FONT_CODE_BOLD,
        ).pack(side=tk.LEFT, padx=(0, 6))

        self.repl_entry = tk.Entry(
            repl_bar,
            bg=theme.BG_SURFACE,
            fg=theme.FG_TEXT,
            insertbackground=theme.ACCENT_BLUE,
            font=theme.FONT_CODE,
            bd=0,
        )
        self.repl_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3)
        self.repl_entry.bind("<Return>", self._run_repl_command)

        self.terminal_session = KiddoTerminal(
            cwd=workspace_dir,
            output_fn=lambda msg: self._append_repl(msg + "\n", "out"),
            color=False,
        )
        self._append_repl(
            "KIDDO Interactive Terminal ready! Type KIDDO expressions (e.g. 2 ^ 10), ':vars', ':pkg search', or ':help'.\n",
            "out",
        )

    def focus_output_tab(self) -> None:
        self.notebook.select(self.out_tab)

    def clear_output(self) -> None:
        self.out_text.configure(state=tk.NORMAL)
        self.out_text.delete("1.0", tk.END)
        self.out_text.configure(state=tk.DISABLED)

    def write_output(self, text: str, tag: str = "stdout") -> None:
        self.out_text.configure(state=tk.NORMAL)
        self.out_text.insert(tk.END, text, tag)
        self.out_text.see(tk.END)
        self.out_text.configure(state=tk.DISABLED)

    def prompt_for_ask(self, prompt_text: str) -> None:
        self.focus_output_tab()
        if prompt_text:
            self.write_output(prompt_text, "prompt")
        self._waiting_for_ask = True
        self.ask_label.configure(text="▶ Type answer:", fg=theme.ACCENT_GREEN)
        self.ask_entry.configure(state=tk.NORMAL)
        self.send_btn.configure(state=tk.NORMAL, bg=theme.ACCENT_GREEN, fg=theme.BG_DARKEST)
        self.ask_entry.delete(0, tk.END)
        self.ask_entry.focus_set()

    def cancel_ask_prompt(self) -> None:
        self._waiting_for_ask = False
        self.ask_label.configure(text="Input (idle):", fg=theme.FG_MUTED)
        self.ask_entry.delete(0, tk.END)
        self.ask_entry.configure(state=tk.DISABLED)
        self.send_btn.configure(state=tk.DISABLED, bg=theme.BG_SURFACE, fg=theme.FG_TEXT)

    def _send_ask_input(self, _event: Optional[tk.Event] = None) -> None:
        if not self._waiting_for_ask:
            return
        val = self.ask_entry.get()
        self.write_output(val + "\n", "user_in")
        self.cancel_ask_prompt()
        self.on_submit_ask(val)

    def _append_repl(self, text: str, tag: str = "out") -> None:
        self.repl_text.configure(state=tk.NORMAL)
        self.repl_text.insert(tk.END, text, tag)
        self.repl_text.see(tk.END)
        self.repl_text.configure(state=tk.DISABLED)

    def _run_repl_command(self, _event: tk.Event) -> None:
        cmd = self.repl_entry.get().strip()
        if not cmd:
            return
        self.repl_entry.delete(0, tk.END)
        self._append_repl(f"kiddo> {cmd}\n", "cmd")
        if cmd.startswith(":"):
            self.terminal_session._handle_meta_command(cmd)
        else:
            self.terminal_session._eval_snippet(cmd)


# ============================================================================
# 3. Right Dock: Visual Debugger & Bytecode Inspector
# ============================================================================

class DebugInspectorPanel(tk.Frame):
    """Visual Debugging interface (Step controls, Live Variables, Call Stack, Eval) + Bytecode Inspector."""

    def __init__(
        self,
        master: tk.Misc,
        on_debug_action: Callable[[str], None],
        on_eval_watch: Callable[[str], str],
    ) -> None:
        super().__init__(master, bg=theme.BG_SIDEBAR)
        self.on_debug_action = on_debug_action
        self.on_eval_watch = on_eval_watch

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill=tk.BOTH, expand=True)

        # --- Tab 1: Debugger ---
        self.dbg_tab = tk.Frame(self.notebook, bg=theme.BG_SIDEBAR)
        self.notebook.add(self.dbg_tab, text="  🐛 Debugger  ")

        self.status_lbl = tk.Label(
            self.dbg_tab,
            text="Debugger: Idle (Click gutter to set ● breakpoints)",
            anchor="w",
            bg=theme.BG_DARKEST,
            fg=theme.FG_SUBTEXT,
            font=theme.FONT_UI_SMALL,
            padx=8,
            pady=5,
        )
        self.status_lbl.pack(fill=tk.X)

        ctrl = tk.Frame(self.dbg_tab, bg=theme.BG_SIDEBAR, padx=6, pady=6)
        ctrl.pack(fill=tk.X)
        self.step_btns: list[tk.Button] = []
        for label, act in (
            ("⤵ Into (F11)", "step"),
            ("↷ Over (F10)", "next"),
            ("⤴ Out", "out"),
            ("▶ Cont", "continue"),
        ):
            b = tk.Button(
                ctrl,
                text=label,
                command=lambda a=act: self.on_debug_action(a),
                bg=theme.BG_SURFACE,
                fg=theme.FG_TEXT,
                font=theme.FONT_UI_SMALL,
                bd=0,
                padx=6,
                pady=3,
                state=tk.DISABLED,
                cursor="hand2",
            )
            b.pack(side=tk.LEFT, padx=2)
            self.step_btns.append(b)

        # Variables Table
        tk.Label(
            self.dbg_tab,
            text="LIVE VARIABLES",
            anchor="w",
            bg=theme.BG_SIDEBAR,
            fg=theme.ACCENT_BLUE,
            font=theme.FONT_UI_BOLD,
            padx=8,
        ).pack(fill=tk.X, pady=(4, 2))

        var_frame = tk.Frame(self.dbg_tab, bg=theme.BG_SIDEBAR, padx=6)
        var_frame.pack(fill=tk.BOTH, expand=True)
        self.var_tree = ttk.Treeview(
            var_frame,
            columns=("name", "value", "type"),
            show="headings",
            height=8,
        )
        self.var_tree.heading("name", text="Variable")
        self.var_tree.heading("value", text="Value")
        self.var_tree.heading("type", text="Type")
        self.var_tree.column("name", width=85, anchor="w")
        self.var_tree.column("value", width=115, anchor="w")
        self.var_tree.column("type", width=65, anchor="w")
        self.var_tree.pack(fill=tk.BOTH, expand=True)

        # Call Stack
        tk.Label(
            self.dbg_tab,
            text="CALL STACK",
            anchor="w",
            bg=theme.BG_SIDEBAR,
            fg=theme.ACCENT_BLUE,
            font=theme.FONT_UI_BOLD,
            padx=8,
        ).pack(fill=tk.X, pady=(6, 2))

        self.stack_list = tk.Listbox(
            self.dbg_tab,
            bg=theme.BG_DARKEST,
            fg=theme.FG_TEXT,
            font=theme.FONT_CODE,
            height=4,
            bd=0,
            highlightthickness=0,
        )
        self.stack_list.pack(fill=tk.X, padx=6)

        # Watch / Live Eval
        tk.Label(
            self.dbg_tab,
            text="EVALUATE EXPRESSION",
            anchor="w",
            bg=theme.BG_SIDEBAR,
            fg=theme.ACCENT_BLUE,
            font=theme.FONT_UI_BOLD,
            padx=8,
        ).pack(fill=tk.X, pady=(6, 2))

        eval_row = tk.Frame(self.dbg_tab, bg=theme.BG_SIDEBAR, padx=6, pady=4)
        eval_row.pack(fill=tk.X)
        self.watch_entry = tk.Entry(
            eval_row,
            bg=theme.BG_SURFACE,
            fg=theme.FG_TEXT,
            insertbackground=theme.ACCENT_BLUE,
            font=theme.FONT_CODE,
            bd=0,
        )
        self.watch_entry.pack(fill=tk.X, ipady=3)
        self.watch_entry.bind("<Return>", self._eval_now)

        self.watch_result = tk.Label(
            self.dbg_tab,
            text="= (pause in debugger to evaluate)",
            anchor="w",
            bg=theme.BG_SIDEBAR,
            fg=theme.ACCENT_YELLOW,
            font=theme.FONT_CODE,
            padx=8,
            pady=4,
            wraplength=260,
            justify=tk.LEFT,
        )
        self.watch_result.pack(fill=tk.X)

        # --- Tab 2: Compiler IR & Bytecode Inspector ---
        self.bc_tab = tk.Frame(self.notebook, bg=theme.BG_DARKEST)
        self.notebook.add(self.bc_tab, text="  ⚡ Bytecode  ")

        self.bc_text = tk.Text(
            self.bc_tab,
            bg=theme.BG_DARKEST,
            fg=theme.FG_TEXT,
            font=theme.FONT_CODE,
            bd=0,
            padx=8,
            pady=8,
            wrap=tk.NONE,
        )
        bc_scroll = tk.Scrollbar(self.bc_tab, orient=tk.VERTICAL, command=self.bc_text.yview)
        self.bc_text.configure(yscrollcommand=bc_scroll.set)
        self.bc_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bc_scroll.pack(side=tk.RIGHT, fill=tk.Y)

    def show_snapshot(self, snap: DebugSnapshot) -> None:
        self.notebook.select(self.dbg_tab)
        self.status_lbl.configure(
            text=f"Paused at line {snap.line} in {snap.function_name}",
            fg=theme.ACCENT_GREEN,
        )
        for b in self.step_btns:
            b.configure(state=tk.NORMAL, bg=theme.ACCENT_BLUE, fg=theme.BG_DARKEST)

        for item in self.var_tree.get_children():
            self.var_tree.delete(item)
        for vname, vval, vtype in snap.variables:
            self.var_tree.insert("", tk.END, values=(vname, vval, vtype))

        self.stack_list.delete(0, tk.END)
        for frame_txt in snap.call_stack:
            self.stack_list.insert(tk.END, f" {frame_txt}")

        expr_q = self.watch_entry.get().strip()
        if expr_q:
            self.watch_result.configure(text=f"= {self.on_eval_watch(expr_q)}")

    def set_running(self) -> None:
        self.status_lbl.configure(text="Running...", fg=theme.ACCENT_YELLOW)
        for b in self.step_btns:
            b.configure(state=tk.DISABLED, bg=theme.BG_SURFACE, fg=theme.FG_TEXT)

    def set_idle(self) -> None:
        self.status_lbl.configure(
            text="Debugger: Idle (Click gutter to set ● breakpoints)",
            fg=theme.FG_SUBTEXT,
        )
        for b in self.step_btns:
            b.configure(state=tk.DISABLED, bg=theme.BG_SURFACE, fg=theme.FG_TEXT)

    def show_bytecode_listing(self, text: str) -> None:
        self.notebook.select(self.bc_tab)
        self.bc_text.configure(state=tk.NORMAL)
        self.bc_text.delete("1.0", tk.END)
        self.bc_text.insert("1.0", text)
        self.bc_text.configure(state=tk.DISABLED)

    def _eval_now(self, _event: tk.Event) -> None:
        q = self.watch_entry.get().strip()
        if q:
            self.watch_result.configure(text=f"= {self.on_eval_watch(q)}")

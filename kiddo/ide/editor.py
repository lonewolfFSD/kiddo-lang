"""
KIDDO Studio Code Editor Widget (`CodeEditor`).

Features:
- Real-time KIDDO syntax highlighting (keywords, `{...}` string interpolation, comments, numbers, built-ins)
- Synchronized line-number & clickable `●` breakpoint gutter (`tk.Canvas`)
- Live debounced syntax error checker (red line highlight + exact token span squiggle)
- Context-aware Autocomplete popup (keywords, built-ins, `.methods()`, stdlib modules, and buffer symbols)
- Smart auto-indentation after `:`, 4-space Tab/Shift-Tab, auto-closing pairs, and `Ctrl+/` comment toggling
"""

from __future__ import annotations

import re
import tkinter as tk
from pathlib import Path
from typing import Callable, Optional

from kiddo.devtools.registry_packages import OFFICIAL_PACKAGES
from kiddo.errors import KiddoError
from kiddo.ide import theme
from kiddo.lexer import Lexer
from kiddo.parser import Parser
from kiddo.stdlib import AVAILABLE_MODULES

KEYWORDS_LIST = sorted([
    "if", "else", "choose", "when", "otherwise", "repeat", "times", "to", "step",
    "while", "forever", "each", "in", "as", "stop", "skip", "define", "return",
    "blueprint", "from", "try", "catch", "always", "fail", "use", "true", "false",
    "nothing", "current", "me", "and", "or", "not", "is",
])

BUILTINS_LIST = sorted([
    "show", "ask", "ask_text", "debug", "pause", "breakpoint", "last_error",
    "assert_true", "number", "text", "bool", "list", "type_of", "format_num",
    "copy_of", "length", "push", "pop", "insert", "remove_at", "find_index",
    "contains", "count_of", "unique", "flat", "zip", "keys", "values", "entries",
    "get", "has_key", "remove_key", "merge", "sort", "reverse", "map", "filter",
    "reduce", "any_true", "all_true", "range_list", "min", "max", "sum",
    "average", "median", "abs", "round", "random", "pick", "upper", "lower",
    "title_case", "trim", "trim_left", "trim_right", "split", "lines", "chars",
    "join", "replace", "starts_with", "ends_with", "find", "pad_left", "pad_right",
    "is_digit", "is_alpha", "char_code", "from_char_code", "json_parse", "json_text",
])

DOT_METHODS_LIST = sorted([
    "upper", "lower", "title", "trim", "trim_left", "trim_right", "split", "lines",
    "replace", "starts_with", "ends_with", "contains", "find", "count", "chars",
    "reverse", "pad_left", "pad_right", "is_digit", "is_alpha", "length",
    "push", "pop", "insert", "remove", "remove_at", "index_of", "sort", "unique",
    "copy", "clear", "join", "get", "has", "keys", "values", "entries", "merge",
])

TYPE_NAMES = {"Number", "Text", "Boolean", "List", "Map", "Nothing", "Function"}
DECL_WORDS = {"define", "blueprint"}
CONST_WORDS = {"true", "false", "nothing", "current", "me"}
KEYWORD_SET = set(KEYWORDS_LIST) - DECL_WORDS - CONST_WORDS
BUILTIN_SET = set(BUILTINS_LIST)

AUTO_PAIRS = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}

_LINE_TOK_RE = re.compile(
    r'(?P<comment>#.*$)'
    r'|(?P<dstr>"(?:\\.|[^"\\])*")'
    r"|(?P<sstr>'(?:\\.|[^'\\])*')"
    r'|(?P<num>\b(?:0[xXbBoO][0-9a-fA-F_]+|\d[\d_]*(?:\.[\d_]+)?(?:[eE][+-]?\d+)?)\b)'
    r'|(?P<ident>\b[a-zA-Z_][a-zA-Z0-9_]*\b)'
)
_INTERP_RE = re.compile(r'(?<!\\)\{[^{}]*\}')
_USER_DEF_RE = re.compile(r'^\s*(?:define|blueprint)\s+([a-zA-Z_][a-zA-Z0-9_]*)', re.MULTILINE)
_USER_VAR_RE = re.compile(r'^\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:=|\+=|-=|\*=|/=)', re.MULTILINE)


# ============================================================================
# Headless-Testable Editor Intelligence Helpers
# ============================================================================

def check_live_syntax(source: str, filename: str = "<buffer>") -> Optional[KiddoError]:
    """Run KIDDO Lexer + Parser on `source` and return the first `KiddoError` (or `None` if valid)."""
    if not source.strip():
        return None
    try:
        tokens = Lexer(source, filename).tokenize()
        Parser(tokens, filename).parse_program()
        return None
    except KiddoError as err:
        return err


def compute_autocomplete_items(source: str, line_prefix: str) -> list[tuple[str, str]]:
    """
    Compute ranked `(name, kind)` completions for the current cursor prefix:
    - After `use ` / `from `: suggests built-in & official modules
    - After `.`: suggests `.method()` names
    - Otherwise: suggests matching user functions/blueprints/variables, built-ins, and keywords
    """
    # 1. Module import context
    mod_match = re.match(r"^\s*(?:use|from)\s+([a-zA-Z0-9_]*)$", line_prefix)
    if mod_match:
        prefix = mod_match.group(1).lower()
        mods = sorted(set(AVAILABLE_MODULES) | set(OFFICIAL_PACKAGES.keys()))
        return [(m, "module") for m in mods if m.lower().startswith(prefix)]

    # 2. Dot-method context (`expr.pre`)
    dot_match = re.search(r"\.([a-zA-Z_][a-zA-Z0-9_]*)?$", line_prefix)
    if dot_match:
        prefix = (dot_match.group(1) or "").lower()
        return [(m, "method") for m in DOT_METHODS_LIST if m.lower().startswith(prefix)]

    # 3. General identifier context
    word_match = re.search(r"([a-zA-Z_][a-zA-Z0-9_]*)$", line_prefix)
    if not word_match:
        return []
    prefix = word_match.group(1)
    low = prefix.lower()

    results: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(word: str, kind: str) -> None:
        if word != prefix and word not in seen and word.lower().startswith(low):
            seen.add(word)
            results.append((word, kind))

    for m in _USER_DEF_RE.finditer(source):
        _add(m.group(1), "user-fn")
    for m in _USER_VAR_RE.finditer(source):
        _add(m.group(1), "var")
    for b in BUILTINS_LIST:
        _add(b, "builtin")
    for t in sorted(TYPE_NAMES):
        _add(t, "type")
    for kw in KEYWORDS_LIST:
        _add(kw, "keyword")

    return results[:18]


# ============================================================================
# Tkinter Code Editor Component
# ============================================================================

class CodeEditor(tk.Frame):
    """Single-tab KIDDO source editor with gutter, syntax colors, error squiggles & autocomplete."""

    def __init__(
        self,
        master: tk.Misc,
        filepath: Optional[Path] = None,
        initial_text: str = "",
        on_modified_change: Optional[Callable[[bool], None]] = None,
        on_diagnostics: Optional[Callable[[Optional[KiddoError]], None]] = None,
        on_cursor_move: Optional[Callable[[int, int], None]] = None,
        on_breakpoints_change: Optional[Callable[[set[int]], None]] = None,
    ) -> None:
        super().__init__(master, bg=theme.BG_EDITOR)
        self.filepath: Optional[Path] = filepath
        self.on_modified_change = on_modified_change
        self.on_diagnostics = on_diagnostics
        self.on_cursor_move = on_cursor_move
        self.on_breakpoints_change = on_breakpoints_change

        self.breakpoints: set[int] = set()
        self.debug_active_line: Optional[int] = None
        self.error_line: Optional[int] = None
        self.last_syntax_error: Optional[KiddoError] = None
        self._is_dirty: bool = False

        self._highlight_after_id: Optional[str] = None
        self._lint_after_id: Optional[str] = None
        self._popup: Optional[tk.Toplevel] = None
        self._popup_list: Optional[tk.Listbox] = None
        self._popup_items: list[tuple[str, str]] = []

        self._build_widgets()
        self._configure_tags()
        self._bind_events()

        if initial_text:
            self.set_text(initial_text, mark_clean=True)
        else:
            self._redraw_gutter()

    def _build_widgets(self) -> None:
        self.gutter = tk.Canvas(
            self,
            width=56,
            bg=theme.BG_GUTTER,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.gutter.pack(side=tk.LEFT, fill=tk.Y)

        sep = tk.Frame(self, width=1, bg=theme.BG_SURFACE)
        sep.pack(side=tk.LEFT, fill=tk.Y)

        self.v_scroll = tk.Scrollbar(self, orient=tk.VERTICAL, bg=theme.BG_SIDEBAR)
        self.v_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.text = tk.Text(
            self,
            bg=theme.BG_EDITOR,
            fg=theme.FG_TEXT,
            insertbackground=theme.ACCENT_BLUE,
            selectbackground=theme.BG_SELECTION,
            selectforeground=theme.FG_TEXT,
            font=theme.FONT_CODE,
            bd=0,
            padx=10,
            pady=8,
            undo=True,
            maxundo=200,
            wrap=tk.NONE,
            tabs=("4c",),
            yscrollcommand=self._on_text_scroll,
        )
        self.text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.v_scroll.config(command=self._on_scrollbar)

    def _configure_tags(self) -> None:
        t = self.text
        t.tag_configure("err_line", background=theme.BG_ERROR_LINE)
        t.tag_configure("dbg_line", background=theme.BG_DEBUG_LINE)
        t.tag_configure("err_span", background="#6e2536", foreground="#ffffff", underline=True)

        t.tag_configure("syn_comment", foreground=theme.SYN_COMMENT, font=theme.FONT_CODE_ITALIC)
        t.tag_configure("syn_keyword", foreground=theme.SYN_KEYWORD, font=theme.FONT_CODE_BOLD)
        t.tag_configure("syn_decl", foreground=theme.SYN_DECL, font=theme.FONT_CODE_BOLD)
        t.tag_configure("syn_func", foreground=theme.SYN_FUNC, font=theme.FONT_CODE_BOLD)
        t.tag_configure("syn_string", foreground=theme.SYN_STRING)
        t.tag_configure("syn_interp", foreground=theme.SYN_INTERP, font=theme.FONT_CODE_BOLD)
        t.tag_configure("syn_number", foreground=theme.SYN_NUMBER)
        t.tag_configure("syn_constant", foreground=theme.SYN_CONSTANT)
        t.tag_configure("syn_builtin", foreground=theme.SYN_BUILTIN)
        t.tag_configure("syn_type", foreground=theme.SYN_TYPE)
        t.tag_raise("sel")

    def _bind_events(self) -> None:
        self.text.bind("<KeyRelease>", self._on_key_release)
        self.text.bind("<ButtonRelease-1>", lambda _e: (self._hide_popup(), self._emit_cursor(), self._redraw_gutter()))
        self.text.bind("<Configure>", lambda _e: self._redraw_gutter())
        self.text.bind("<MouseWheel>", lambda _e: self.after_idle(self._redraw_gutter))
        self.text.bind("<FocusOut>", lambda _e: self.after(120, self._hide_popup))

        self.text.bind("<Return>", self._on_return)
        self.text.bind("<Tab>", self._on_tab)
        self.text.bind("<Shift-Tab>", self._on_shift_tab)
        self.text.bind("<BackSpace>", self._on_backspace)
        self.text.bind("<Escape>", lambda _e: (self._hide_popup(), "break")[1] if self._popup else None)
        self.text.bind("<Up>", self._on_arrow_up)
        self.text.bind("<Down>", self._on_arrow_down)
        self.text.bind("<Control-space>", self._on_ctrl_space)
        self.text.bind("<Control-slash>", self._toggle_comment)

        for open_ch, close_ch in AUTO_PAIRS.items():
            self.text.bind(open_ch, lambda e, o=open_ch, c=close_ch: self._on_auto_pair(e, o, c))

        self.gutter.bind("<Button-1>", self._on_gutter_click)

    # ========================================================================
    # Public Buffer & State API
    # ========================================================================

    def get_text(self) -> str:
        return self.text.get("1.0", "end-1c")

    def set_text(self, content: str, mark_clean: bool = True) -> None:
        self.text.delete("1.0", tk.END)
        self.text.insert("1.0", content)
        self.text.edit_reset()
        self._apply_highlighting()
        self._run_live_lint()
        self._redraw_gutter()
        if mark_clean:
            self.set_dirty(False)

    @property
    def is_dirty(self) -> bool:
        return self._is_dirty

    def set_dirty(self, dirty: bool) -> None:
        if self._is_dirty != dirty:
            self._is_dirty = dirty
            if self.on_modified_change:
                self.on_modified_change(dirty)

    def jump_to_line(self, line: int, col: int = 1) -> None:
        idx = f"{max(1, line)}.{max(0, col - 1)}"
        self.text.mark_set(tk.INSERT, idx)
        self.text.see(idx)
        self.text.focus_set()
        self._redraw_gutter()
        self._emit_cursor()

    def set_debug_line(self, line: Optional[int]) -> None:
        self.debug_active_line = line
        self.text.tag_remove("dbg_line", "1.0", tk.END)
        if line is not None:
            self.text.tag_add("dbg_line", f"{line}.0", f"{line}.end+1c")
            self.text.see(f"{line}.0")
        self._redraw_gutter()

    def highlight_runtime_error(self, err: KiddoError) -> None:
        self.text.tag_remove("err_line", "1.0", tk.END)
        self.text.tag_remove("err_span", "1.0", tk.END)
        if err.span is not None:
            ln = err.span.line
            col0 = max(0, err.span.col - 1)
            col1 = col0 + max(1, err.span.length)
            self.error_line = ln
            self.text.tag_add("err_line", f"{ln}.0", f"{ln}.end+1c")
            self.text.tag_add("err_span", f"{ln}.{col0}", f"{ln}.{col1}")
            self.text.see(f"{ln}.0")
        self._redraw_gutter()

    # ========================================================================
    # Gutter & Scrolling
    # ========================================================================

    def _on_text_scroll(self, first: str, last: str) -> None:
        self.v_scroll.set(first, last)
        self._redraw_gutter()

    def _on_scrollbar(self, *args: object) -> None:
        self.text.yview(*args)
        self._redraw_gutter()

    def _redraw_gutter(self) -> None:
        self.gutter.delete("all")
        idx = self.text.index("@0,0")
        while True:
            dline = self.text.dlineinfo(idx)
            if dline is None:
                break
            y = dline[1]
            line_num = int(idx.split(".")[0])

            # Breakpoint red circle
            if line_num in self.breakpoints:
                self.gutter.create_oval(6, y + 4, 16, y + 14, fill=theme.ACCENT_RED, outline="")

            # Active debugger green arrow or error cross
            if line_num == self.debug_active_line:
                self.gutter.create_text(22, y + 9, text="▶", fill=theme.ACCENT_GREEN, font=theme.FONT_UI_SMALL)
            elif line_num == self.error_line:
                self.gutter.create_text(22, y + 9, text="✖", fill=theme.ACCENT_RED, font=theme.FONT_UI_SMALL)

            num_color = theme.FG_TEXT if line_num == self.debug_active_line else theme.FG_MUTED
            self.gutter.create_text(
                50,
                y,
                anchor="ne",
                text=str(line_num),
                fill=num_color,
                font=theme.FONT_CODE,
            )
            nxt = self.text.index(f"{idx}+1line")
            if nxt == idx:
                break
            idx = nxt

    def _on_gutter_click(self, event: tk.Event) -> None:
        idx = self.text.index(f"@0,{event.y}")
        line_num = int(idx.split(".")[0])
        if line_num in self.breakpoints:
            self.breakpoints.remove(line_num)
        else:
            self.breakpoints.add(line_num)
        self._redraw_gutter()
        if self.on_breakpoints_change:
            self.on_breakpoints_change(set(self.breakpoints))

    # ========================================================================
    # Syntax Highlighting & Live Error Linter
    # ========================================================================

    def _schedule_updates(self) -> None:
        if self._highlight_after_id:
            self.after_cancel(self._highlight_after_id)
        if self._lint_after_id:
            self.after_cancel(self._lint_after_id)
        self._highlight_after_id = self.after(50, self._apply_highlighting)
        self._lint_after_id = self.after(300, self._run_live_lint)

    def _apply_highlighting(self) -> None:
        self._highlight_after_id = None
        src = self.get_text()

        for tag in (
            "syn_comment", "syn_keyword", "syn_decl", "syn_func",
            "syn_string", "syn_interp", "syn_number", "syn_constant",
            "syn_builtin", "syn_type",
        ):
            self.text.tag_remove(tag, "1.0", tk.END)

        lines = src.split("\n")
        in_block_comment = False

        for line_idx, line in enumerate(lines, start=1):
            if "###" in line:
                self.text.tag_add("syn_comment", f"{line_idx}.0", f"{line_idx}.{len(line)}")
                if line.count("###") % 2 == 1:
                    in_block_comment = not in_block_comment
                continue
            if in_block_comment:
                self.text.tag_add("syn_comment", f"{line_idx}.0", f"{line_idx}.{len(line)}")
                continue

            prev_ident = ""
            for m in _LINE_TOK_RE.finditer(line):
                c0, c1 = m.start(), m.end()
                kind = m.lastgroup
                tok = m.group(0)

                if kind == "comment":
                    self.text.tag_add("syn_comment", f"{line_idx}.{c0}", f"{line_idx}.{c1}")
                elif kind == "dstr":
                    self.text.tag_add("syn_string", f"{line_idx}.{c0}", f"{line_idx}.{c1}")
                    for im in _INTERP_RE.finditer(tok):
                        self.text.tag_add(
                            "syn_interp",
                            f"{line_idx}.{c0 + im.start()}",
                            f"{line_idx}.{c0 + im.end()}",
                        )
                elif kind == "sstr":
                    self.text.tag_add("syn_string", f"{line_idx}.{c0}", f"{line_idx}.{c1}")
                elif kind == "num":
                    self.text.tag_add("syn_number", f"{line_idx}.{c0}", f"{line_idx}.{c1}")
                elif kind == "ident":
                    if prev_ident in ("define", "blueprint"):
                        self.text.tag_add("syn_func", f"{line_idx}.{c0}", f"{line_idx}.{c1}")
                    elif tok in DECL_WORDS:
                        self.text.tag_add("syn_decl", f"{line_idx}.{c0}", f"{line_idx}.{c1}")
                    elif tok in KEYWORD_SET:
                        self.text.tag_add("syn_keyword", f"{line_idx}.{c0}", f"{line_idx}.{c1}")
                    elif tok in CONST_WORDS:
                        self.text.tag_add("syn_constant", f"{line_idx}.{c0}", f"{line_idx}.{c1}")
                    elif tok in TYPE_NAMES:
                        self.text.tag_add("syn_type", f"{line_idx}.{c0}", f"{line_idx}.{c1}")
                    elif tok in BUILTIN_SET:
                        self.text.tag_add("syn_builtin", f"{line_idx}.{c0}", f"{line_idx}.{c1}")
                    prev_ident = tok
                    continue
                prev_ident = ""

    def _run_live_lint(self) -> None:
        self._lint_after_id = None
        fname = self.filepath.name if self.filepath else "untitled.kid"
        err = check_live_syntax(self.get_text(), fname)
        self.last_syntax_error = err

        self.text.tag_remove("err_line", "1.0", tk.END)
        self.text.tag_remove("err_span", "1.0", tk.END)

        if err is not None and err.span is not None:
            ln = err.span.line
            c0 = max(0, err.span.col - 1)
            c1 = c0 + max(1, err.span.length)
            self.error_line = ln
            self.text.tag_add("err_line", f"{ln}.0", f"{ln}.end+1c")
            self.text.tag_add("err_span", f"{ln}.{c0}", f"{ln}.{c1}")
        else:
            self.error_line = None

        self._redraw_gutter()
        if self.on_diagnostics:
            self.on_diagnostics(err)

    # ========================================================================
    # Smart Editing & Autocomplete Popup
    # ========================================================================

    def _emit_cursor(self) -> None:
        if self.on_cursor_move:
            ln_str, col_str = self.text.index(tk.INSERT).split(".")
            self.on_cursor_move(int(ln_str), int(col_str) + 1)

    def _on_key_release(self, event: tk.Event) -> None:
        if event.keysym in ("Up", "Down", "Return", "Tab", "Escape", "Shift_L", "Shift_R", "Control_L", "Control_R"):
            self._emit_cursor()
            return

        self.set_dirty(True)
        self._schedule_updates()
        self._redraw_gutter()
        self._emit_cursor()

        # Trigger autocomplete when typing identifier chars or '.'
        if event.char and (event.char.isalnum() or event.char in ("_", ".", " ")):
            self._update_autocomplete(manual=False)
        else:
            self._hide_popup()

    def _on_ctrl_space(self, _event: tk.Event) -> str:
        self._update_autocomplete(manual=True)
        return "break"

    def _update_autocomplete(self, manual: bool = False) -> None:
        cursor = self.text.index(tk.INSERT)
        line_num = cursor.split(".")[0]
        line_prefix = self.text.get(f"{line_num}.0", cursor)

        if not manual:
            # Auto-trigger after '.', after 'use '/'from ', or after >= 2 identifier chars
            is_dot = line_prefix.endswith(".") or bool(re.search(r"\.[a-zA-Z_][a-zA-Z0-9_]*$", line_prefix))
            is_mod = bool(re.match(r"^\s*(?:use|from)\s+[a-zA-Z0-9_]*$", line_prefix))
            word_m = re.search(r"([a-zA-Z_][a-zA-Z0-9_]*)$", line_prefix)
            if not (is_dot or is_mod or (word_m and len(word_m.group(1)) >= 2)):
                self._hide_popup()
                return

        items = compute_autocomplete_items(self.get_text(), line_prefix)
        if not items:
            self._hide_popup()
            return

        self._popup_items = items
        bbox = self.text.bbox(tk.INSERT)
        if bbox is None:
            self._hide_popup()
            return

        x = self.text.winfo_rootx() + bbox[0]
        y = self.text.winfo_rooty() + bbox[1] + bbox[3] + 2

        if self._popup is None:
            self._popup = tk.Toplevel(self)
            self._popup.wm_overrideredirect(True)
            self._popup.configure(bg=theme.ACCENT_BLUE, padx=1, pady=1)
            self._popup_list = tk.Listbox(
                self._popup,
                bg=theme.BG_SIDEBAR,
                fg=theme.FG_TEXT,
                selectbackground=theme.BG_HOVER,
                selectforeground=theme.ACCENT_YELLOW,
                font=theme.FONT_CODE,
                bd=0,
                highlightthickness=0,
                activestyle="none",
                width=30,
                height=min(8, len(items)),
            )
            self._popup_list.pack(fill=tk.BOTH, expand=True)
            self._popup_list.bind("<Double-Button-1>", lambda _e: self._accept_popup_selection())

        assert self._popup_list is not None
        self._popup_list.delete(0, tk.END)
        for word, kind in items:
            self._popup_list.insert(tk.END, f" {word:<18} [{kind}]")
        self._popup_list.configure(height=min(8, len(items)))
        self._popup_list.selection_set(0)
        self._popup.wm_geometry(f"+{x}+{y}")
        self._popup.deiconify()

    def _hide_popup(self) -> None:
        if self._popup is not None:
            self._popup.destroy()
            self._popup = None
            self._popup_list = None
            self._popup_items = []

    def _accept_popup_selection(self) -> str:
        if not self._popup or not self._popup_list or not self._popup_items:
            return "break"
        sel = self._popup_list.curselection()
        idx = int(sel[0]) if sel else 0
        word, kind = self._popup_items[idx]
        self._hide_popup()

        cursor = self.text.index(tk.INSERT)
        line_num = cursor.split(".")[0]
        line_prefix = self.text.get(f"{line_num}.0", cursor)
        m = re.search(r"([a-zA-Z_][a-zA-Z0-9_]*)$", line_prefix)
        if m:
            start_col = int(cursor.split(".")[1]) - len(m.group(1))
            self.text.delete(f"{line_num}.{start_col}", cursor)

        next_ch = self.text.get(tk.INSERT, f"{tk.INSERT}+1c")
        if kind in ("builtin", "method", "user-fn") and next_ch != "(":
            self.text.insert(tk.INSERT, f"{word}()")
            self.text.mark_set(tk.INSERT, f"{tk.INSERT}-1c")
        else:
            self.text.insert(tk.INSERT, word)

        self.set_dirty(True)
        self._schedule_updates()
        return "break"

    def _on_arrow_up(self, _event: tk.Event) -> Optional[str]:
        if self._popup and self._popup_list:
            sel = self._popup_list.curselection()
            cur = int(sel[0]) if sel else 0
            nxt = max(0, cur - 1)
            self._popup_list.selection_clear(0, tk.END)
            self._popup_list.selection_set(nxt)
            self._popup_list.see(nxt)
            return "break"
        return None

    def _on_arrow_down(self, _event: tk.Event) -> Optional[str]:
        if self._popup and self._popup_list:
            sel = self._popup_list.curselection()
            cur = int(sel[0]) if sel else 0
            nxt = min(len(self._popup_items) - 1, cur + 1)
            self._popup_list.selection_clear(0, tk.END)
            self._popup_list.selection_set(nxt)
            self._popup_list.see(nxt)
            return "break"
        return None

    def _on_return(self, _event: tk.Event) -> str:
        if self._popup:
            return self._accept_popup_selection()

        cursor = self.text.index(tk.INSERT)
        line_num = cursor.split(".")[0]
        line_before = self.text.get(f"{line_num}.0", cursor)
        indent_m = re.match(r"^(\s*)", line_before)
        spaces = indent_m.group(1) if indent_m else ""

        # Strip trailing `# comment` before checking if header ends with ':'
        code_part = line_before.split("#", 1)[0].rstrip()
        if code_part.endswith(":"):
            spaces += "    "

        self.text.insert(tk.INSERT, "\n" + spaces)
        self.text.see(tk.INSERT)
        self.set_dirty(True)
        self._schedule_updates()
        self._redraw_gutter()
        return "break"

    def _on_tab(self, _event: tk.Event) -> str:
        if self._popup:
            return self._accept_popup_selection()

        if self.text.tag_ranges("sel"):
            start_ln = int(self.text.index("sel.first").split(".")[0])
            end_ln = int(self.text.index("sel.last").split(".")[0])
            for ln in range(start_ln, end_ln + 1):
                self.text.insert(f"{ln}.0", "    ")
        else:
            self.text.insert(tk.INSERT, "    ")
        self.set_dirty(True)
        self._schedule_updates()
        return "break"

    def _on_shift_tab(self, _event: tk.Event) -> str:
        if self.text.tag_ranges("sel"):
            start_ln = int(self.text.index("sel.first").split(".")[0])
            end_ln = int(self.text.index("sel.last").split(".")[0])
        else:
            ln = int(self.text.index(tk.INSERT).split(".")[0])
            start_ln = end_ln = ln

        for ln in range(start_ln, end_ln + 1):
            head = self.text.get(f"{ln}.0", f"{ln}.4")
            remove_n = len(head) - len(head.lstrip(" "))
            if remove_n > 0:
                self.text.delete(f"{ln}.0", f"{ln}.{remove_n}")
        self.set_dirty(True)
        self._schedule_updates()
        return "break"

    def _on_backspace(self, _event: tk.Event) -> Optional[str]:
        if self.text.tag_ranges("sel"):
            return None
        cursor = self.text.index(tk.INSERT)
        ln, col_s = cursor.split(".")
        col = int(col_s)
        if col >= 4:
            before = self.text.get(f"{ln}.0", cursor)
            if before == " " * col:
                step = 4 if col % 4 == 0 else (col % 4)
                self.text.delete(f"{ln}.{col - step}", cursor)
                self.set_dirty(True)
                self._schedule_updates()
                return "break"
        return None

    def _on_auto_pair(self, _event: tk.Event, open_ch: str, close_ch: str) -> Optional[str]:
        next_ch = self.text.get(tk.INSERT, f"{tk.INSERT}+1c")
        if open_ch == close_ch and next_ch == close_ch:
            self.text.mark_set(tk.INSERT, f"{tk.INSERT}+1c")
            return "break"
        if next_ch and next_ch.isalnum():
            return None
        self.text.insert(tk.INSERT, open_ch + close_ch)
        self.text.mark_set(tk.INSERT, f"{tk.INSERT}-1c")
        self.set_dirty(True)
        self._schedule_updates()
        return "break"

    def _toggle_comment(self, _event: tk.Event) -> str:
        if self.text.tag_ranges("sel"):
            start_ln = int(self.text.index("sel.first").split(".")[0])
            end_ln = int(self.text.index("sel.last").split(".")[0])
        else:
            start_ln = end_ln = int(self.text.index(tk.INSERT).split(".")[0])

        lines_txt = [self.text.get(f"{ln}.0", f"{ln}.end") for ln in range(start_ln, end_ln + 1)]
        all_commented = all(t.lstrip().startswith("#") for t in lines_txt if t.strip())

        for ln in range(start_ln, end_ln + 1):
            raw = self.text.get(f"{ln}.0", f"{ln}.end")
            if not raw.strip():
                continue
            if all_commented:
                idx = raw.find("#")
                del_len = 2 if raw[idx : idx + 2] == "# " else 1
                self.text.delete(f"{ln}.{idx}", f"{ln}.{idx + del_len}")
            else:
                self.text.insert(f"{ln}.0", "# ")

        self.set_dirty(True)
        self._schedule_updates()
        return "break"

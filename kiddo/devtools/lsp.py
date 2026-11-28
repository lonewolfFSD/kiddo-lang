"""
KIDDO Language Server Protocol (LSP) Implementation (`kiddo lsp` / `kiddo/devtools/lsp.py`).

Zero-dependency JSON-RPC 2.0 stdio Language Server providing Tier-1 IDE intelligence
for VS Code, Cursor, Antigravity, Neovim, Helix, and Zed:
- Live Syntax Diagnostics (`textDocument/publishDiagnostics` with hints)
- Context-Aware Autocomplete (`textDocument/completion`)
- Rich Hover Documentation (`textDocument/hover` for built-ins, keywords & user definitions)
- Go-to-Definition (`textDocument/definition` across current file & imported `.kid` modules)
- Outline & Breadcrumbs (`textDocument/documentSymbol` — Blueprints, Methods, Functions, Vars)
- 1-Click Document Formatting (`textDocument/formatting` powered by `kiddo fmt`)
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, BinaryIO, Optional
from urllib.parse import unquote, urlparse

from kiddo.devtools.formatter import format_kiddo_source
from kiddo.errors import KiddoError
from kiddo.ide.editor import BUILTIN_SET, check_live_syntax, compute_autocomplete_items

HOVER_DOCS: dict[str, str] = {
    # Core I/O & Prelude
    "show": "```kiddo\nshow(value1, value2, ...)\n```\nPrints values separated by spaces to output.\n\nExample: `show(\"Hello {name}!\")`",
    "ask": "```kiddo\nask(prompt = \"\") -> Number | Text\n```\nReads user input and smart-parses clean integers/decimals as `Number`, keeping other text as `Text`.",
    "ask_text": "```kiddo\nask_text(prompt = \"\") -> Text\n```\nReads a line of user input strictly as `Text` without numeric auto-conversion.",
    "reverse": "```kiddo\nreverse(seq) -> Text | List\ntext.reverse() -> Text\n```\nReturns a reversed copy of a `Text` string or `List`.",
    "length": "```kiddo\nlength(collection) -> Number\n```\nReturns the number of characters in `Text`, items in a `List`, or keys in a `Map`.",
    "sort": "```kiddo\nsort(list) -> List\n```\nReturns a sorted copy of `list` in ascending order.",
    "push": "```kiddo\npush(list, item) -> Number\n```\nAppends `item` to the end of `list` and returns the new length.",
    "pop": "```kiddo\npop(list) -> Any\n```\nRemoves and returns the last element of `list`.",
    "map": "```kiddo\nmap(list, fn) -> List\n```\nApplies `fn(item)` to every item in `list` and returns the transformed `List`.",
    "filter": "```kiddo\nfilter(list, fn) -> List\n```\nReturns a new `List` containing items where `fn(item)` is truthy.",
    "reduce": "```kiddo\nreduce(list, fn, initial) -> Any\n```\nFolds `list` from left to right using `fn(acc, item)` starting from `initial`.",
    "range_list": "```kiddo\nrange_list(start, end, step = 1) -> List\n```\nCreates an **inclusive** list of numbers from `start` to `end`.",
    "format_num": "```kiddo\nformat_num(number, decimals = 2) -> Text\n```\nFormats `number` with a fixed number of decimal places.",
    "random": "```kiddo\nrandom(min, max) -> Number\n```\nReturns a random integer between `min` and `max` (inclusive), or float `[0, 1)` when called with no args.",
    "pick": "```kiddo\npick(list) -> Any\n```\nSelects a random element from `list`.",
    "type_of": "```kiddo\ntype_of(value) -> Text\n```\nReturns the KIDDO type name (`\"Number\"`, `\"Text\"`, `\"List\"`, `\"Map\"`, `\"Boolean\"`, `\"Nothing\"`, or Blueprint name).",
    # Keywords
    "repeat": "```kiddo\nrepeat 5 times:\nrepeat 1 to 10:\nrepeat each item in list:\nrepeat while condition:\nrepeat forever:\n```\nUnified KIDDO loop construct. Inside counted/range loops, `current` holds the active iteration value.",
    "blueprint": "```kiddo\nblueprint Hero from Character:\n    define setup(name):\n        me.name = name\n```\nDeclares an object-oriented class blueprint. `me` refers to the active instance automatically.",
    "define": "```kiddo\ndefine func_name(param1, param2 = 10):\n    return param1 + param2\n```\nDefines a reusable function or blueprint method.",
    "choose": "```kiddo\nchoose value:\n    when \"A\", \"B\":\n        show(\"Top!\")\n    otherwise:\n        show(\"Other\")\n```\nMulti-way pattern matching without accidental fallthrough.",
    "me": "**`me`** — Automatic reference to the current `blueprint` instance inside methods (no `self` parameter needed).",
    "current": "**`current`** — Automatic loop variable holding the current count/value inside `repeat ... times:` and `repeat a to b:`.",
    "try": "```kiddo\ntry:\n    ...\ncatch err:\n    show(err)\nalways:\n    ...\n```\nCatches runtime errors gracefully without crashing.",
    # Stdlib modules
    "math": "**Built-in Module `math`** — `sqrt`, `cbrt`, `sin`, `cos`, `tan`, `gcd`, `lcm`, `factorial`, `is_prime`, `clamp`, `pi`, `e`.",
    "files": "**Built-in Module `files`** — `read`, `write`, `append`, `read_lines`, `read_json`, `write_json`, `read_csv`, `write_csv`, `exists`.",
    "web": "**Built-in Module `web`** — `get`, `get_json`, `post_json`, `serve(port, handler)`.",
    "time": "**Built-in Module `time`** — `now()`, `sleep(seconds)`, `today()`, `timestamp()`.",
    "system": "**Built-in Module `system`** — `args`, `env(key)`, `os_name`, `cwd()`, `exit(code)`.",
    "turtle": "**Built-in Module `turtle`** — Logo-style 2D vector graphics (`forward`, `right`, `color`, `circle`, `done`).",
    "game": "**Built-in Module `game`** — 60 FPS 2D game canvas (`window`, `clear`, `rect`, `circle`, `text`, `key_down`).",
}

_IDENT_CHARS = re.compile(r"[a-zA-Z0-9_]")
_DEF_HEADER_RE = re.compile(r"^(?P<indent>\s*)define\s+(?P<name>[a-zA-Z_][a-zA-Z0-9_]*)\s*\((?P<params>[^)]*)\)\s*:")
_BP_HEADER_RE = re.compile(r"^(?P<indent>\s*)blueprint\s+(?P<name>[a-zA-Z_][a-zA-Z0-9_]*)(?:\s+from\s+(?P<parent>[a-zA-Z_][a-zA-Z0-9_]*))?\s*:")
_VAR_ASSIGN_RE = re.compile(r"^(?P<indent>\s*)(?P<name>[a-zA-Z_][a-zA-Z0-9_]*)\s*=(?!=)")
_IMPORT_FILE_RE = re.compile(r'^\s*(?:use|from)\s+"([^"]+)"')


def uri_to_path(uri: str) -> Optional[Path]:
    if not uri.startswith("file://"):
        return None
    parsed = urlparse(uri)
    raw = unquote(parsed.path)
    if os.name == "nt" and raw.startswith("/") and len(raw) >= 3 and raw[2] == ":":
        raw = raw[1:]
    return Path(raw)


def path_to_uri(path: Path) -> str:
    return path.resolve().as_uri()


def extract_word_at(text: str, line: int, character: int) -> str:
    lines = text.splitlines()
    if line < 0 or line >= len(lines):
        return ""
    ln = lines[line]
    if not ln:
        return ""
    pos = min(max(0, character), len(ln) - 1)
    if not _IDENT_CHARS.match(ln[pos]) and pos > 0 and _IDENT_CHARS.match(ln[pos - 1]):
        pos -= 1
    if not _IDENT_CHARS.match(ln[pos]):
        return ""
    start = pos
    while start > 0 and _IDENT_CHARS.match(ln[start - 1]):
        start -= 1
    end = pos + 1
    while end < len(ln) and _IDENT_CHARS.match(ln[end]):
        end += 1
    return ln[start:end]


def scan_symbols(text: str) -> list[dict[str, Any]]:
    """
    Scan `text` for Blueprints, Methods, Functions, and top-level Variables.
    Works resiliently even while the user is mid-edit with incomplete syntax!
    """
    lines = text.splitlines()
    symbols: list[dict[str, Any]] = []
    active_bp: Optional[dict[str, Any]] = None
    bp_indent = 0

    for i, raw in enumerate(lines):
        expanded = raw.expandtabs(4)
        stripped = expanded.strip()
        if not stripped or stripped.startswith("#"):
            continue
        cur_indent = len(expanded) - len(expanded.lstrip(" "))
        if active_bp is not None and cur_indent <= bp_indent and not _BP_HEADER_RE.match(expanded):
            active_bp["end_line"] = max(active_bp["line"], i - 1)
            active_bp = None

        m_bp = _BP_HEADER_RE.match(expanded)
        if m_bp:
            name = m_bp.group("name")
            parent = m_bp.group("parent")
            col = expanded.find(name)
            doc = _extract_leading_comment(lines, i)
            bp_sym: dict[str, Any] = {
                "name": name,
                "kind": "blueprint",
                "detail": f"blueprint {name}" + (f" from {parent}" if parent else ""),
                "doc": doc,
                "line": i,
                "col": col,
                "end_line": i,
                "children": [],
            }
            symbols.append(bp_sym)
            active_bp = bp_sym
            bp_indent = cur_indent
            continue

        m_def = _DEF_HEADER_RE.match(expanded)
        if m_def:
            name = m_def.group("name")
            params = m_def.group("params").strip()
            col = expanded.find(name)
            doc = _extract_leading_comment(lines, i)
            fn_sym = {
                "name": name,
                "kind": "method" if active_bp is not None else "function",
                "detail": f"define {name}({params})",
                "doc": doc,
                "line": i,
                "col": col,
                "end_line": i,
                "children": [],
            }
            if active_bp is not None and cur_indent > bp_indent:
                active_bp["children"].append(fn_sym)
                active_bp["end_line"] = i
            else:
                symbols.append(fn_sym)
            continue

        if cur_indent == 0:
            m_var = _VAR_ASSIGN_RE.match(expanded)
            if m_var:
                vname = m_var.group("name")
                col = expanded.find(vname)
                if not any(s["name"] == vname for s in symbols):
                    symbols.append(
                        {
                            "name": vname,
                            "kind": "variable",
                            "detail": stripped.split("#")[0].strip(),
                            "doc": "",
                            "line": i,
                            "col": col,
                            "end_line": i,
                            "children": [],
                        }
                    )

    if active_bp is not None:
        active_bp["end_line"] = max(active_bp["line"], len(lines) - 1)
    return symbols


def _extract_leading_comment(lines: list[str], header_idx: int) -> str:
    comments: list[str] = []
    j = header_idx - 1
    while j >= 0:
        s = lines[j].strip()
        if s.startswith("#") and not s.startswith("###"):
            comments.append(s.lstrip("#").strip())
            j -= 1
        else:
            break
    comments.reverse()
    return "\n".join(comments)


def _find_imported_files(text: str, base_file: Optional[Path]) -> list[Path]:
    if base_file is None:
        return []
    found: list[Path] = []
    base_dir = base_file.parent
    for m in _IMPORT_FILE_RE.finditer(text):
        rel = m.group(1)
        cand = (base_dir / (rel if rel.endswith(".kid") else f"{rel}.kid")).resolve()
        if cand.is_file():
            found.append(cand)
    return found


def compute_diagnostics(text: str, uri: str) -> list[dict[str, Any]]:
    fname = str(uri_to_path(uri) or uri)
    err: Optional[KiddoError] = check_live_syntax(text, fname)
    if err is None:
        return []
    line0 = max(0, (err.span.line - 1) if err.span else 0)
    col0 = max(0, (err.span.col - 1) if err.span else 0)
    length = max(1, err.span.length if err.span else 1)
    msg = f"[{err.kind}] {err.message}"
    if err.hint:
        msg += f"\nHint: {err.hint}"
    return [
        {
            "range": {
                "start": {"line": line0, "character": col0},
                "end": {"line": line0, "character": col0 + length},
            },
            "severity": 1,
            "source": "kiddo",
            "message": msg,
        }
    ]


class KiddoLanguageServer:
    """JSON-RPC 2.0 Language Server for KIDDO (`.kid`)."""

    def __init__(self, instream: Optional[BinaryIO] = None, outstream: Optional[BinaryIO] = None) -> None:
        self.instream: BinaryIO = instream or sys.stdin.buffer
        self.outstream: BinaryIO = outstream or sys.stdout.buffer
        self.documents: dict[str, str] = {}
        self._shutdown_requested = False

    def serve_forever(self) -> int:
        if os.name == "nt" and self.instream is sys.stdin.buffer:
            import msvcrt
            msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
            msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)

        while True:
            msg = self._read_message()
            if msg is None:
                return 0
            exit_code = self.handle_message(msg)
            if exit_code is not None:
                return exit_code

    def _read_message(self) -> Optional[dict[str, Any]]:
        content_length = 0
        while True:
            header_line = self.instream.readline()
            if not header_line:
                return None
            decoded = header_line.decode("ascii", errors="replace").strip()
            if not decoded:
                break
            if decoded.lower().startswith("content-length:"):
                content_length = int(decoded.split(":", 1)[1].strip())

        if content_length <= 0:
            return None
        body = b""
        while len(body) < content_length:
            chunk = self.instream.read(content_length - len(body))
            if not chunk:
                return None
            body += chunk
        return json.loads(body.decode("utf-8"))

    def _send(self, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        header = f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii")
        self.outstream.write(header + raw)
        self.outstream.flush()

    def _reply(self, req_id: Any, result: Any) -> None:
        self._send({"jsonrpc": "2.0", "id": req_id, "result": result})

    def _notify(self, method: str, params: dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def handle_message(self, msg: dict[str, Any]) -> Optional[int]:
        method = msg.get("method", "")
        params = msg.get("params") or {}
        req_id = msg.get("id")

        if method == "initialize":
            self._reply(
                req_id,
                {
                    "capabilities": {
                        "textDocumentSync": 1,  # Full document sync
                        "completionProvider": {"triggerCharacters": [".", " "]},
                        "hoverProvider": True,
                        "definitionProvider": True,
                        "documentSymbolProvider": True,
                        "documentFormattingProvider": True,
                    },
                    "serverInfo": {"name": "kiddo-lsp", "version": "1.1.0"},
                },
            )
            return None

        if method == "initialized":
            return None

        if method == "shutdown":
            self._shutdown_requested = True
            self._reply(req_id, None)
            return None

        if method == "exit":
            return 0 if self._shutdown_requested else 1

        if method == "textDocument/didOpen":
            td = params.get("textDocument") or {}
            uri = td.get("uri", "")
            text = td.get("text", "")
            self.documents[uri] = text
            self._publish_diagnostics(uri, text)
            return None

        if method == "textDocument/didChange":
            td = params.get("textDocument") or {}
            uri = td.get("uri", "")
            changes = params.get("contentChanges") or []
            if changes:
                text = changes[-1].get("text", "")
                self.documents[uri] = text
                self._publish_diagnostics(uri, text)
            return None

        if method == "textDocument/didSave":
            td = params.get("textDocument") or {}
            uri = td.get("uri", "")
            if "text" in params and params["text"] is not None:
                self.documents[uri] = params["text"]
            if uri in self.documents:
                self._publish_diagnostics(uri, self.documents[uri])
            return None

        if method == "textDocument/didClose":
            td = params.get("textDocument") or {}
            uri = td.get("uri", "")
            self.documents.pop(uri, None)
            self._notify("textDocument/publishDiagnostics", {"uri": uri, "diagnostics": []})
            return None

        if method == "textDocument/completion":
            self._reply(req_id, self._handle_completion(params))
            return None

        if method == "textDocument/hover":
            self._reply(req_id, self._handle_hover(params))
            return None

        if method == "textDocument/definition":
            self._reply(req_id, self._handle_definition(params))
            return None

        if method == "textDocument/documentSymbol":
            self._reply(req_id, self._handle_document_symbol(params))
            return None

        if method == "textDocument/formatting":
            self._reply(req_id, self._handle_formatting(params))
            return None

        if req_id is not None:
            self._reply(req_id, None)
        return None

    def _get_doc_text(self, uri: str) -> str:
        if uri in self.documents:
            return self.documents[uri]
        p = uri_to_path(uri)
        if p and p.is_file():
            return p.read_text(encoding="utf-8", errors="replace")
        return ""

    def _publish_diagnostics(self, uri: str, text: str) -> None:
        diags = compute_diagnostics(text, uri)
        self._notify("textDocument/publishDiagnostics", {"uri": uri, "diagnostics": diags})

    def _handle_completion(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        uri = (params.get("textDocument") or {}).get("uri", "")
        pos = params.get("position") or {}
        line = int(pos.get("line", 0))
        ch = int(pos.get("character", 0))
        text = self._get_doc_text(uri)
        lines = text.splitlines()
        line_prefix = lines[line][:ch] if 0 <= line < len(lines) else ""

        raw_items = compute_autocomplete_items(text, line_prefix)
        kind_map = {
            "user-fn": 3,   # Function
            "builtin": 3,   # Function
            "method": 2,    # Method
            "var": 6,       # Variable
            "module": 9,    # Module
            "type": 7,      # Class
            "keyword": 14,  # Keyword
        }
        out: list[dict[str, Any]] = []
        for label, k in raw_items:
            item: dict[str, Any] = {
                "label": label,
                "kind": kind_map.get(k, 1),
                "detail": f"KIDDO {k}",
            }
            if label in HOVER_DOCS:
                item["documentation"] = {"kind": "markdown", "value": HOVER_DOCS[label]}
            if k in ("builtin", "method", "user-fn") and label in BUILTIN_SET:
                item["insertText"] = f"{label}($0)"
                item["insertTextFormat"] = 2  # Snippet
            out.append(item)
        return out

    def _handle_hover(self, params: dict[str, Any]) -> Optional[dict[str, Any]]:
        uri = (params.get("textDocument") or {}).get("uri", "")
        pos = params.get("position") or {}
        text = self._get_doc_text(uri)
        word = extract_word_at(text, int(pos.get("line", 0)), int(pos.get("character", 0)))
        if not word:
            return None

        # 1. Check user-defined symbols in current file + imported files
        sym = self._lookup_symbol(word, text, uri_to_path(uri))
        if sym is not None:
            sym_info, _target_uri = sym
            md = f"```kiddo\n{sym_info['detail']}\n```"
            if sym_info.get("doc"):
                md += f"\n\n{sym_info['doc']}"
            if sym_info["kind"] == "blueprint" and sym_info.get("children"):
                methods_str = ", ".join(f"`{c['name']}()`" for c in sym_info["children"])
                md += f"\n\n**Methods:** {methods_str}"
            return {"contents": {"kind": "markdown", "value": md}}

        # 2. Check built-in / keyword / stdlib documentation
        if word in HOVER_DOCS:
            return {"contents": {"kind": "markdown", "value": HOVER_DOCS[word]}}

        return None

    def _handle_definition(self, params: dict[str, Any]) -> Optional[dict[str, Any]]:
        uri = (params.get("textDocument") or {}).get("uri", "")
        pos = params.get("position") or {}
        line = int(pos.get("line", 0))
        text = self._get_doc_text(uri)
        base_path = uri_to_path(uri)

        # Support Ctrl+Click directly on `use "lib.kid"` string path
        lines = text.splitlines()
        if 0 <= line < len(lines) and base_path is not None:
            m_imp = _IMPORT_FILE_RE.match(lines[line])
            if m_imp:
                rel = m_imp.group(1)
                cand = (base_path.parent / (rel if rel.endswith(".kid") else f"{rel}.kid")).resolve()
                if cand.is_file():
                    return {
                        "uri": path_to_uri(cand),
                        "range": {"start": {"line": 0, "character": 0}, "end": {"line": 0, "character": 0}},
                    }

        word = extract_word_at(text, line, int(pos.get("character", 0)))
        if not word:
            return None

        found = self._lookup_symbol(word, text, base_path)
        if found is None:
            return None
        sym_info, target_uri = found
        ln = sym_info["line"]
        col = max(0, sym_info["col"])
        return {
            "uri": target_uri or uri,
            "range": {
                "start": {"line": ln, "character": col},
                "end": {"line": ln, "character": col + len(word)},
            },
        }

    def _lookup_symbol(
        self, word: str, text: str, base_path: Optional[Path]
    ) -> Optional[tuple[dict[str, Any], Optional[str]]]:
        for s in scan_symbols(text):
            if s["name"] == word:
                return s, None
            for child in s.get("children", []):
                if child["name"] == word:
                    return child, None

        for imp_path in _find_imported_files(text, base_path):
            imp_text = imp_path.read_text(encoding="utf-8", errors="replace")
            imp_uri = path_to_uri(imp_path)
            for s in scan_symbols(imp_text):
                if s["name"] == word:
                    return s, imp_uri
        return None

    def _handle_document_symbol(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        uri = (params.get("textDocument") or {}).get("uri", "")
        text = self._get_doc_text(uri)
        lsp_kind = {"blueprint": 5, "method": 6, "function": 12, "variable": 13}

        def to_doc_sym(s: dict[str, Any]) -> dict[str, Any]:
            ln = s["line"]
            end_ln = max(ln, s.get("end_line", ln))
            col = max(0, s["col"])
            sel = {
                "start": {"line": ln, "character": col},
                "end": {"line": ln, "character": col + len(s["name"])},
            }
            full = {
                "start": {"line": ln, "character": 0},
                "end": {"line": end_ln, "character": 120},
            }
            return {
                "name": s["name"],
                "detail": s.get("detail", ""),
                "kind": lsp_kind.get(s["kind"], 13),
                "range": full,
                "selectionRange": sel,
                "children": [to_doc_sym(c) for c in s.get("children", [])],
            }

        return [to_doc_sym(s) for s in scan_symbols(text)]

    def _handle_formatting(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        uri = (params.get("textDocument") or {}).get("uri", "")
        text = self._get_doc_text(uri)
        if not text.strip():
            return []
        try:
            formatted = format_kiddo_source(text, filename=str(uri_to_path(uri) or uri))
        except KiddoError:
            return []
        if formatted == text:
            return []
        lines = text.split("\n")
        return [
            {
                "range": {
                    "start": {"line": 0, "character": 0},
                    "end": {"line": len(lines), "character": len(lines[-1]) if lines else 0},
                },
                "newText": formatted,
            }
        ]

const vscode = require("vscode");
const path = require("path");
const { execFile, spawn } = require("child_process");

const KEYWORDS = [
  "if", "else", "choose", "when", "otherwise", "repeat", "times", "to", "step",
  "while", "forever", "each", "in", "as", "stop", "skip", "define", "return",
  "blueprint", "from", "try", "catch", "always", "fail", "use", "true", "false",
  "nothing", "current", "me", "and", "or", "not", "is"
];

const BUILTINS = [
  "show", "ask", "ask_text", "debug", "last_error", "assert_true",
  "number", "text", "bool", "list", "type_of", "format_num", "copy_of",
  "length", "push", "pop", "insert", "remove_at", "find_index", "contains",
  "count_of", "unique", "flat", "zip", "keys", "values", "entries", "get",
  "has_key", "remove_key", "merge", "sort", "reverse", "map", "filter",
  "reduce", "any_true", "all_true", "range_list", "min", "max", "sum",
  "average", "median", "abs", "round", "random", "pick", "upper", "lower",
  "title_case", "trim", "split", "lines", "chars", "join", "replace",
  "starts_with", "ends_with", "find", "pad_left", "pad_right",
  "json_parse", "json_text"
];

const STDLIB_MODULES = ["math", "files", "json", "time", "web", "system", "turtle", "game"];

let kiddoTerminal = null;
let lspClient = null;

// ============================================================================
// Lightweight Zero-Dependency JSON-RPC 2.0 LSP Client (`kiddo lsp`)
// ============================================================================

class KiddoLspBridge {
  constructor(diagnosticCollection) {
    this.diagnostics = diagnosticCollection;
    this.proc = null;
    this.buffer = Buffer.alloc(0);
    this.nextId = 1;
    this.pending = new Map();
    this.ready = false;
  }

  start() {
    try {
      this.proc = spawn("kiddo", ["lsp"], { stdio: ["pipe", "pipe", "ignore"], windowsHide: true });
    } catch (_err) {
      return;
    }

    this.proc.on("error", () => {
      // Fallback to `python -m kiddo.cli lsp` if `kiddo` isn't on VS Code's inherited PATH yet
      try {
        this.proc = spawn("python", ["-m", "kiddo.cli", "lsp"], {
          stdio: ["pipe", "pipe", "ignore"],
          windowsHide: true
        });
        this._attachStreams();
        this._initializeHandshake();
      } catch (_e2) {
        this.proc = null;
      }
    });

    this._attachStreams();
    this._initializeHandshake();
  }

  _attachStreams() {
    if (!this.proc || !this.proc.stdout) return;
    this.proc.stdout.on("data", (chunk) => {
      this.buffer = Buffer.concat([this.buffer, chunk]);
      this._drainMessages();
    });
    this.proc.on("exit", () => {
      this.ready = false;
      for (const [, { resolve }] of this.pending) resolve(null);
      this.pending.clear();
    });
  }

  async _initializeHandshake() {
    const res = await this.request("initialize", {
      processId: process.pid,
      rootUri: null,
      capabilities: {}
    });
    if (res) {
      this.ready = true;
      this.notify("initialized", {});
      // Sync all open .kid documents immediately
      for (const doc of vscode.workspace.textDocuments) {
        if (doc.languageId === "kiddo") {
          this.syncOpen(doc);
        }
      }
    }
  }

  _drainMessages() {
    while (true) {
      const headerEnd = this.buffer.indexOf("\r\n\r\n");
      if (headerEnd === -1) return;
      const headerStr = this.buffer.slice(0, headerEnd).toString("ascii");
      const m = /Content-Length:\s*(\d+)/i.exec(headerStr);
      if (!m) {
        this.buffer = this.buffer.slice(headerEnd + 4);
        continue;
      }
      const len = parseInt(m[1], 10);
      const total = headerEnd + 4 + len;
      if (this.buffer.length < total) return;
      const bodyBuf = this.buffer.slice(headerEnd + 4, total);
      this.buffer = this.buffer.slice(total);

      try {
        const msg = JSON.parse(bodyBuf.toString("utf8"));
        this._onMessage(msg);
      } catch (_err) {
        // Ignore malformed frame
      }
    }
  }

  _onMessage(msg) {
    if (msg.id !== undefined && this.pending.has(msg.id)) {
      const { resolve } = this.pending.get(msg.id);
      this.pending.delete(msg.id);
      resolve(msg.result !== undefined ? msg.result : null);
      return;
    }
    if (msg.method === "textDocument/publishDiagnostics" && msg.params) {
      const uri = vscode.Uri.parse(msg.params.uri);
      const vDiags = (msg.params.diagnostics || []).map((d) => {
        const r = d.range;
        const range = new vscode.Range(r.start.line, r.start.character, r.end.line, r.end.character);
        const vd = new vscode.Diagnostic(range, d.message, vscode.DiagnosticSeverity.Error);
        vd.source = "KIDDO";
        return vd;
      });
      this.diagnostics.set(uri, vDiags);
    }
  }

  _write(payload) {
    if (!this.proc || !this.proc.stdin || this.proc.killed) return false;
    const raw = Buffer.from(JSON.stringify(payload), "utf8");
    const header = Buffer.from(`Content-Length: ${raw.length}\r\n\r\n`, "ascii");
    this.proc.stdin.write(Buffer.concat([header, raw]));
    return true;
  }

  request(method, params) {
    return new Promise((resolve) => {
      const id = this.nextId++;
      if (!this._write({ jsonrpc: "2.0", id, method, params })) {
        resolve(null);
        return;
      }
      this.pending.set(id, { resolve });
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          resolve(null);
        }
      }, 4000);
    });
  }

  notify(method, params) {
    this._write({ jsonrpc: "2.0", method, params });
  }

  syncOpen(doc) {
    if (!this.ready || doc.languageId !== "kiddo") return;
    this.notify("textDocument/didOpen", {
      textDocument: {
        uri: doc.uri.toString(),
        languageId: "kiddo",
        version: doc.version,
        text: doc.getText()
      }
    });
  }

  syncChange(doc) {
    if (!this.ready || doc.languageId !== "kiddo") return;
    this.notify("textDocument/didChange", {
      textDocument: { uri: doc.uri.toString(), version: doc.version },
      contentChanges: [{ text: doc.getText() }]
    });
  }

  syncClose(doc) {
    if (!this.ready || doc.languageId !== "kiddo") return;
    this.notify("textDocument/didClose", {
      textDocument: { uri: doc.uri.toString() }
    });
    this.diagnostics.delete(doc.uri);
  }

  stop() {
    if (!this.proc) return;
    try {
      this.notify("shutdown", {});
      this.notify("exit", {});
      this.proc.kill();
    } catch (_err) {}
    this.proc = null;
  }
}

// ============================================================================
// Terminal & Runner Helpers
// ============================================================================

function getOrCreateTerminal(cwd) {
  if (kiddoTerminal && kiddoTerminal.exitStatus === undefined) {
    return kiddoTerminal;
  }
  kiddoTerminal = vscode.window.createTerminal({
    name: "KIDDO",
    cwd: cwd
  });
  return kiddoTerminal;
}

async function resolveActiveKidFile(uri) {
  if (uri && uri.fsPath) {
    const doc = vscode.workspace.textDocuments.find((d) => d.uri.fsPath === uri.fsPath);
    if (doc && doc.isDirty) {
      await doc.save();
    }
    return uri.fsPath;
  }
  const editor = vscode.window.activeTextEditor;
  if (!editor) {
    vscode.window.showWarningMessage("Open a .kid file first to run KIDDO.");
    return null;
  }
  if (editor.document.isDirty) {
    await editor.document.save();
  }
  return editor.document.fileName;
}

function runInTerminal(filePath, extraArgs = "") {
  const dir = path.dirname(filePath);
  const term = getOrCreateTerminal(dir);
  term.show(true);
  const escaped = filePath.replace(/"/g, '\\"');
  const suffix = extraArgs ? ` ${extraArgs}` : "";
  term.sendText(`kiddo run "${escaped}"${suffix}`);
}

function toVscodeRange(r) {
  return new vscode.Range(r.start.line, r.start.character, r.end.line, r.end.character);
}

function mapLspSymbolKind(k) {
  if (k === 5) return vscode.SymbolKind.Class;
  if (k === 6) return vscode.SymbolKind.Method;
  if (k === 12) return vscode.SymbolKind.Function;
  return vscode.SymbolKind.Variable;
}

function toDocumentSymbol(s) {
  const sym = new vscode.DocumentSymbol(
    s.name,
    s.detail || "",
    mapLspSymbolKind(s.kind),
    toVscodeRange(s.range),
    toVscodeRange(s.selectionRange)
  );
  sym.children = (s.children || []).map(toDocumentSymbol);
  return sym;
}

// ============================================================================
// Extension Activation
// ============================================================================

function activate(context) {
  const diagCollection = vscode.languages.createDiagnosticCollection("kiddo");
  context.subscriptions.push(diagCollection);

  lspClient = new KiddoLspBridge(diagCollection);
  lspClient.start();
  context.subscriptions.push({ dispose: () => lspClient && lspClient.stop() });

  context.subscriptions.push(
    vscode.workspace.onDidOpenTextDocument((doc) => lspClient && lspClient.syncOpen(doc)),
    vscode.workspace.onDidChangeTextDocument((ev) => lspClient && lspClient.syncChange(ev.document)),
    vscode.workspace.onDidCloseTextDocument((doc) => lspClient && lspClient.syncClose(doc))
  );

  // 1. Play button: Run .kid file in integrated terminal
  context.subscriptions.push(
    vscode.commands.registerCommand("kiddo.runFile", async (uri) => {
      const filePath = await resolveActiveKidFile(uri);
      if (filePath) runInTerminal(filePath);
    })
  );

  // 2. Zap button: Run .kid file on the Bytecode VM
  context.subscriptions.push(
    vscode.commands.registerCommand("kiddo.runVM", async (uri) => {
      const filePath = await resolveActiveKidFile(uri);
      if (filePath) runInTerminal(filePath, "--vm");
    })
  );

  // 3. Debug button: Launch interactive Step Debugger in KIDDO terminal
  context.subscriptions.push(
    vscode.commands.registerCommand("kiddo.debugFile", async (uri) => {
      const filePath = await resolveActiveKidFile(uri);
      if (!filePath) return;
      const dir = path.dirname(filePath);
      const term = getOrCreateTerminal(dir);
      term.show(true);
      const escaped = filePath.replace(/"/g, '\\"');
      term.sendText(`kiddo debug "${escaped}"`);
    })
  );

  // 4. Format Document command (`kiddo fmt`)
  context.subscriptions.push(
    vscode.commands.registerCommand("kiddo.formatFile", async () => {
      await vscode.commands.executeCommand("editor.action.formatDocument");
    })
  );

  // 5. Build standalone Zero-Python .exe
  context.subscriptions.push(
    vscode.commands.registerCommand("kiddo.buildExe", async (uri) => {
      const filePath = await resolveActiveKidFile(uri);
      if (!filePath) return;
      const dir = path.dirname(filePath);
      const term = getOrCreateTerminal(dir);
      term.show(true);
      const escaped = filePath.replace(/"/g, '\\"');
      term.sendText(`kiddo build "${escaped}"`);
    })
  );

  // 6. Disassemble Bytecode in a side-by-side preview tab
  context.subscriptions.push(
    vscode.commands.registerCommand("kiddo.disassemble", async (uri) => {
      const filePath = await resolveActiveKidFile(uri);
      if (!filePath) return;
      execFile("kiddo", ["disasm", filePath], { cwd: path.dirname(filePath) }, async (err, stdout, stderr) => {
        const content = err ? (stderr || err.message) : stdout;
        const doc = await vscode.workspace.openTextDocument({ content, language: "plaintext" });
        await vscode.window.showTextDocument(doc, { viewColumn: vscode.ViewColumn.Beside, preview: true });
      });
    })
  );

  // 7. LSP-Powered Completion Provider (with static fallback if CLI isn't installed yet)
  context.subscriptions.push(
    vscode.languages.registerCompletionItemProvider(
      "kiddo",
      {
        async provideCompletionItems(document, position) {
          if (lspClient && lspClient.ready) {
            const res = await lspClient.request("textDocument/completion", {
              textDocument: { uri: document.uri.toString() },
              position: { line: position.line, character: position.character }
            });
            if (Array.isArray(res) && res.length > 0) {
              return res.map((it) => {
                const kind =
                  it.kind === 2 ? vscode.CompletionItemKind.Method
                  : it.kind === 3 ? vscode.CompletionItemKind.Function
                  : it.kind === 6 ? vscode.CompletionItemKind.Variable
                  : it.kind === 7 ? vscode.CompletionItemKind.Class
                  : it.kind === 9 ? vscode.CompletionItemKind.Module
                  : vscode.CompletionItemKind.Keyword;
                const ci = new vscode.CompletionItem(it.label, kind);
                ci.detail = it.detail;
                if (it.documentation && it.documentation.value) {
                  ci.documentation = new vscode.MarkdownString(it.documentation.value);
                }
                if (it.insertTextFormat === 2 && it.insertText) {
                  ci.insertText = new vscode.SnippetString(it.insertText);
                }
                return ci;
              });
            }
          }

          // Fallback static completions
          const linePrefix = document.lineAt(position).text.slice(0, position.character);
          const items = [];
          if (/^\s*(use|from)\s+[a-zA-Z_]*$/.test(linePrefix)) {
            for (const mod of STDLIB_MODULES) {
              const ci = new vscode.CompletionItem(mod, vscode.CompletionItemKind.Module);
              ci.detail = "KIDDO built-in module";
              items.push(ci);
            }
            return items;
          }
          for (const kw of KEYWORDS) items.push(new vscode.CompletionItem(kw, vscode.CompletionItemKind.Keyword));
          for (const fn of BUILTINS) {
            const ci = new vscode.CompletionItem(fn, vscode.CompletionItemKind.Function);
            ci.insertText = new vscode.SnippetString(`${fn}($0)`);
            ci.detail = "KIDDO built-in function";
            items.push(ci);
          }
          return items;
        }
      },
      ".",
      " "
    )
  );

  // 8. LSP Hover Provider (signatures, docs & examples on hover)
  context.subscriptions.push(
    vscode.languages.registerHoverProvider("kiddo", {
      async provideHover(document, position) {
        if (!lspClient || !lspClient.ready) return null;
        const res = await lspClient.request("textDocument/hover", {
          textDocument: { uri: document.uri.toString() },
          position: { line: position.line, character: position.character }
        });
        if (!res || !res.contents || !res.contents.value) return null;
        return new vscode.Hover(new vscode.MarkdownString(res.contents.value));
      }
    })
  );

  // 9. LSP Go-to-Definition Provider (`F12` / `Ctrl+Click`)
  context.subscriptions.push(
    vscode.languages.registerDefinitionProvider("kiddo", {
      async provideDefinition(document, position) {
        if (!lspClient || !lspClient.ready) return null;
        const res = await lspClient.request("textDocument/definition", {
          textDocument: { uri: document.uri.toString() },
          position: { line: position.line, character: position.character }
        });
        if (!res || !res.uri || !res.range) return null;
        return new vscode.Location(vscode.Uri.parse(res.uri), toVscodeRange(res.range));
      }
    })
  );

  // 10. LSP Document Symbol Provider (Outline & Breadcrumbs)
  context.subscriptions.push(
    vscode.languages.registerDocumentSymbolProvider("kiddo", {
      async provideDocumentSymbols(document) {
        if (!lspClient || !lspClient.ready) return [];
        const res = await lspClient.request("textDocument/documentSymbol", {
          textDocument: { uri: document.uri.toString() }
        });
        if (!Array.isArray(res)) return [];
        return res.map(toDocumentSymbol);
      }
    })
  );

  // 11. LSP Document Formatting Provider (`Shift+Alt+F` / Format on Save via `kiddo fmt`)
  context.subscriptions.push(
    vscode.languages.registerDocumentFormattingEditProvider("kiddo", {
      async provideDocumentFormattingEdits(document) {
        if (!lspClient || !lspClient.ready) return [];
        lspClient.syncChange(document);
        const res = await lspClient.request("textDocument/formatting", {
          textDocument: { uri: document.uri.toString() },
          options: { tabSize: 4, insertSpaces: true }
        });
        if (!Array.isArray(res)) return [];
        return res.map((ed) => vscode.TextEdit.replace(toVscodeRange(ed.range), ed.newText));
      }
    })
  );

  // 12. Run & Debug Sidebar Provider
  context.subscriptions.push(
    vscode.debug.registerDebugConfigurationProvider("kiddo", {
      provideDebugConfigurations() {
        return [
          {
            type: "kiddo",
            request: "launch",
            name: "KIDDO: Run Current File",
            program: "${file}"
          }
        ];
      },
      async resolveDebugConfiguration(_folder, config) {
        const filePath = await resolveActiveKidFile();
        if (!filePath) return undefined;
        const hasBreakpoints = vscode.debug.breakpoints.some(
          (bp) => bp.location && bp.location.uri && bp.location.uri.fsPath === filePath
        );
        if (!config.noDebug && (config.stepDebug || hasBreakpoints)) {
          const dir = path.dirname(filePath);
          const term = getOrCreateTerminal(dir);
          term.show(true);
          const escaped = filePath.replace(/"/g, '\\"');
          term.sendText(`kiddo debug "${escaped}"`);
        } else {
          runInTerminal(filePath, config.vm ? "--vm" : "");
        }
        return undefined;
      }
    })
  );
}

function deactivate() {
  if (lspClient) {
    lspClient.stop();
    lspClient = null;
  }
}

module.exports = { activate, deactivate };

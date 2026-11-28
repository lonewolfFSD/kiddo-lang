const vscode = require("vscode");
const path = require("path");
const { execFile } = require("child_process");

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
  // Quote file path cleanly for both PowerShell and cmd/bash
  const escaped = filePath.replace(/"/g, '\\"');
  const suffix = extraArgs ? ` ${extraArgs}` : "";
  term.sendText(`kiddo run "${escaped}"${suffix}`);
}

function activate(context) {
  // 1. Play button: Run .kid file in integrated terminal (just like Python extension!)
  context.subscriptions.push(
    vscode.commands.registerCommand("kiddo.runFile", async (uri) => {
      const filePath = await resolveActiveKidFile(uri);
      if (filePath) {
        runInTerminal(filePath);
      }
    })
  );

  // 2. Zap button: Run .kid file on the Phase 4 Bytecode Virtual Machine
  context.subscriptions.push(
    vscode.commands.registerCommand("kiddo.runVM", async (uri) => {
      const filePath = await resolveActiveKidFile(uri);
      if (filePath) {
        runInTerminal(filePath, "--vm");
      }
    })
  );

  // 2b. Debug button: Launch interactive Step Debugger in KIDDO terminal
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

  // 3. Build standalone .exe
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

  // 4. Disassemble Bytecode in a side-by-side preview tab
  context.subscriptions.push(
    vscode.commands.registerCommand("kiddo.disassemble", async (uri) => {
      const filePath = await resolveActiveKidFile(uri);
      if (!filePath) return;
      execFile("kiddo", ["disasm", filePath], { cwd: path.dirname(filePath) }, async (err, stdout, stderr) => {
        const content = err ? (stderr || err.message) : stdout;
        const doc = await vscode.workspace.openTextDocument({
          content: content,
          language: "plaintext"
        });
        await vscode.window.showTextDocument(doc, { viewColumn: vscode.ViewColumn.Beside, preview: true });
      });
    })
  );

  // 5. Autocomplete Provider for Keywords, Built-ins & Standard Modules
  const provider = vscode.languages.registerCompletionItemProvider(
    "kiddo",
    {
      provideCompletionItems(document, position) {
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

        for (const kw of KEYWORDS) {
          items.push(new vscode.CompletionItem(kw, vscode.CompletionItemKind.Keyword));
        }
        for (const fn of BUILTINS) {
          const ci = new vscode.CompletionItem(fn, vscode.CompletionItemKind.Function);
          ci.insertText = new vscode.SnippetString(`${fn}($0)`);
          ci.detail = "KIDDO built-in function";
          items.push(ci);
        }
        return items;
      }
    }
  );
  context.subscriptions.push(provider);

  // 6. Run & Debug Sidebar Provider (prevents VS Code "@category:debuggers KIDDO" prompt!)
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
        if (!filePath) {
          return undefined;
        }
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

function deactivate() {}

module.exports = { activate, deactivate };

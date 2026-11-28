/* ============================================================================
   KIDDO Studio — Frontend Workbench, Code Editor, Minimap, Terminal & Debugger
   ============================================================================ */

(() => {
  "use strict";

  const LINE_HEIGHT = 22;
  const PAD_TOP = 8;
  const PAD_LEFT = 14;
  const CHAR_WIDTH = 8.1;

  const DECL_SET = new Set(["define", "blueprint"]);
  const CONST_SET = new Set(["true", "false", "nothing", "current", "me"]);
  const TYPE_SET = new Set(["Number", "Text", "Boolean", "List", "Map", "Nothing", "Function"]);
  const KW_SET = new Set([
    "if", "else", "choose", "when", "otherwise", "repeat", "times", "to", "step",
    "while", "forever", "each", "in", "as", "stop", "skip", "return", "try",
    "catch", "always", "fail", "use", "from", "and", "or", "not", "is"
  ]);
  const BUILTIN_SET = new Set([
    "show", "ask", "ask_text", "debug", "pause", "breakpoint", "last_error",
    "assert_true", "number", "text", "bool", "list", "type_of", "format_num",
    "copy_of", "length", "push", "pop", "insert", "remove_at", "find_index",
    "contains", "count_of", "unique", "flat", "zip", "keys", "values", "entries",
    "get", "has_key", "remove_key", "merge", "sort", "reverse", "map", "filter",
    "reduce", "any_true", "all_true", "range_list", "min", "max", "sum",
    "average", "median", "abs", "round", "random", "pick", "upper", "lower",
    "title_case", "trim", "trim_left", "trim_right", "split", "lines", "chars",
    "join", "replace", "starts_with", "ends_with", "find", "pad_left", "pad_right",
    "is_digit", "is_alpha", "char_code", "from_char_code", "json_parse", "json_text"
  ]);

  const AUTO_PAIRS = { "(": ")", "[": "]", "{": "}", '"': '"', "'": "'" };

  // Workbench State
  const state = {
    workspace: "",
    workspaceName: "KIDDO",
    tree: [],
    flatFiles: [],
    tabs: [],          // { id, name, path, content, dirty, breakpoints: Set, cursor: 0, scrollTop: 0, error: null }
    activeTabId: null,
    running: false,
    paused: false,
    debugLine: null,
    compilerData: { bytecode: "", ir: "", asm: "", c99: "" },
    compilerMode: "bytecode",
    acItems: [],
    acIndex: 0,
    promptAction: null
  };

  // DOM Elements
  const el = (id) => document.getElementById(id);
  const codeInput = el("codeInput");
  const codeHighlight = el("codeHighlight");
  const lineGutter = el("lineGutter");
  const minimap = el("minimapCanvas");
  const activeLineBar = el("activeLineBar");
  const debugLineBar = el("debugLineBar");
  const errorLineBar = el("errorLineBar");
  const acBox = el("autocompleteBox");
  const outputStream = el("outputStream");
  const terminalLog = el("terminalLog");

  // ==========================================================================
  // Utilities & API Client
  // ==========================================================================

  function escapeHtml(str) {
    return str
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  async function apiGet(url) {
    const res = await fetch(url);
    return res.json();
  }

  async function apiPost(url, body = {}) {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    });
    return res.json();
  }

  function activeTab() {
    return state.tabs.find((t) => t.id === state.activeTabId) || null;
  }

  // ==========================================================================
  // Light-Dismiss Fallback for <dialog closedby="any"> (modern-web-guidance)
  // ==========================================================================

  function installDialogFallbacks() {
    const dialogs = document.querySelectorAll('dialog[closedby="any"]');
    if (!("closedBy" in HTMLDialogElement.prototype)) {
      const outside = (e, dialog) => {
        const r = dialog.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      for (const dialog of dialogs) {
        let pressedOutside = false;
        dialog.addEventListener("pointerdown", (e) => { pressedOutside = outside(e, dialog); });
        dialog.addEventListener("pointerup", (e) => {
          if (pressedOutside && outside(e, dialog)) dialog.close();
        });
      }
    }
  }

  // ==========================================================================
  // Syntax Highlighter & Minimap Renderer
  // ==========================================================================

  const TOKEN_RE = /(#.*$)|("(?:\\.|[^"\\])*")|('(?:\\.|[^'\\])*')|\b(0[xXbBoO][0-9a-fA-F_]+|\d[\d_]*(?:\.[\d_]+)?(?:[eE][+-]?\d+)?)\b|\b([a-zA-Z_][a-zA-Z0-9_]*)\b/g;

  function highlightDoubleString(raw) {
    let out = "";
    let last = 0;
    const interpRe = /(?<!\\)\{[^{}]*\}/g;
    let m;
    while ((m = interpRe.exec(raw)) !== null) {
      if (m.index > last) {
        out += `<span class="tok-str">${escapeHtml(raw.slice(last, m.index))}</span>`;
      }
      out += `<span class="tok-interp">${escapeHtml(m[0])}</span>`;
      last = m.index + m[0].length;
    }
    if (last < raw.length) {
      out += `<span class="tok-str">${escapeHtml(raw.slice(last))}</span>`;
    }
    return out;
  }

  function highlightLineHtml(line, errColStart, errColEnd) {
    // Apply wavy red underline if this line has a syntax/runtime error span
    let html = "";
    let lastIdx = 0;
    let prevIdent = "";
    TOKEN_RE.lastIndex = 0;
    let m;

    while ((m = TOKEN_RE.exec(line)) !== null) {
      if (m.index > lastIdx) {
        html += escapeHtml(line.slice(lastIdx, m.index));
      }
      const tok = m[0];
      if (m[1] !== undefined) {
        html += `<span class="tok-comment">${escapeHtml(tok)}</span>`;
        prevIdent = "";
      } else if (m[2] !== undefined) {
        html += highlightDoubleString(tok);
        prevIdent = "";
      } else if (m[3] !== undefined) {
        html += `<span class="tok-str">${escapeHtml(tok)}</span>`;
        prevIdent = "";
      } else if (m[4] !== undefined) {
        html += `<span class="tok-num">${escapeHtml(tok)}</span>`;
        prevIdent = "";
      } else if (m[5] !== undefined) {
        let cls = "";
        if (prevIdent === "define" || prevIdent === "blueprint") cls = "tok-fn";
        else if (DECL_SET.has(tok)) cls = "tok-decl";
        else if (KW_SET.has(tok)) cls = "tok-kw";
        else if (CONST_SET.has(tok)) cls = "tok-const";
        else if (TYPE_SET.has(tok)) cls = "tok-type";
        else if (BUILTIN_SET.has(tok)) cls = "tok-builtin";

        html += cls ? `<span class="${cls}">${escapeHtml(tok)}</span>` : escapeHtml(tok);
        prevIdent = tok;
      }
      lastIdx = m.index + tok.length;
    }

    if (lastIdx < line.length) {
      html += escapeHtml(line.slice(lastIdx));
    }

    if (errColStart !== null) {
      return `<span class="tok-err">${html || " "}</span>`;
    }
    return html;
  }

  function renderEditorOverlay() {
    const tab = activeTab();
    const src = codeInput.value;
    const lines = src.split("\n");
    const err = tab ? tab.error : null;

    let inBlockComment = false;
    const htmlLines = new Array(lines.length);

    for (let i = 0; i < lines.length; i++) {
      const ln = i + 1;
      const raw = lines[i];
      const hasErr = err && err.line === ln;

      if (raw.includes("###")) {
        htmlLines[i] = `<span class="tok-comment">${escapeHtml(raw)}</span>`;
        const count = (raw.match(/###/g) || []).length;
        if (count % 2 === 1) inBlockComment = !inBlockComment;
      } else if (inBlockComment) {
        htmlLines[i] = `<span class="tok-comment">${escapeHtml(raw)}</span>`;
      } else {
        htmlLines[i] = highlightLineHtml(raw, hasErr ? err.col : null, hasErr ? err.col + err.length : null);
      }
    }

    // Preserve exact trailing newline behavior between <textarea> and <pre>
    codeHighlight.innerHTML = htmlLines.join("\n") + (src.endsWith("\n") ? " " : "");

    renderGutter(lines.length);
    updateLineBars();
    drawMinimap(lines);
  }

  function renderGutter(lineCount) {
    const tab = activeTab();
    const bps = tab ? tab.breakpoints : new Set();
    const curLn = getCursorLineCol().line;

    const frag = document.createDocumentFragment();
    for (let ln = 1; ln <= lineCount; ln++) {
      const row = document.createElement("div");
      row.className = "gutter-row" + (bps.has(ln) ? " has-bp" : "") + (ln === curLn ? " active-ln" : "");
      row.dataset.line = String(ln);
      row.innerHTML = `<span class="bp-dot"></span><span>${ln}</span>`;
      frag.appendChild(row);
    }
    lineGutter.innerHTML = "";
    lineGutter.appendChild(frag);
    lineGutter.scrollTop = codeInput.scrollTop;
  }

  function getCursorLineCol() {
    const pos = codeInput.selectionStart || 0;
    const before = codeInput.value.slice(0, pos);
    const lines = before.split("\n");
    return {
      line: lines.length,
      col: lines[lines.length - 1].length + 1
    };
  }

  function updateLineBars() {
    const { line, col } = getCursorLineCol();
    el("statusCursor").textContent = `Ln ${line}, Col ${col}`;

    const scrollTop = codeInput.scrollTop;
    const activeTop = PAD_TOP + (line - 1) * LINE_HEIGHT - scrollTop;
    activeLineBar.style.top = `${activeTop}px`;

    if (state.debugLine !== null) {
      debugLineBar.style.display = "block";
      debugLineBar.style.top = `${PAD_TOP + (state.debugLine - 1) * LINE_HEIGHT - scrollTop}px`;
    } else {
      debugLineBar.style.display = "none";
    }

    const tab = activeTab();
    if (tab && tab.error && tab.error.line) {
      errorLineBar.style.display = "block";
      errorLineBar.style.top = `${PAD_TOP + (tab.error.line - 1) * LINE_HEIGHT - scrollTop}px`;
    } else {
      errorLineBar.style.display = "none";
    }
  }

  function drawMinimap(lines) {
    const ctx = minimap.getContext("2d");
    const rect = minimap.getBoundingClientRect();
    if (rect.height <= 0) return;
    if (minimap.height !== Math.floor(rect.height)) {
      minimap.height = Math.floor(rect.height);
    }

    ctx.clearRect(0, 0, minimap.width, minimap.height);

    // Viewport highlight box
    const totalHeight = Math.max(1, lines.length * 3);
    const visibleLines = Math.floor(codeInput.clientHeight / LINE_HEIGHT);
    const firstVisible = Math.floor(codeInput.scrollTop / LINE_HEIGHT);
    const vpY = firstVisible * 3;
    const vpH = Math.max(18, visibleLines * 3);
    ctx.fillStyle = "rgba(122, 162, 247, 0.11)";
    ctx.fillRect(0, Math.min(vpY, minimap.height - 18), minimap.width, vpH);

    // Miniature code strokes
    const maxLines = Math.min(lines.length, Math.floor(minimap.height / 3));
    for (let i = 0; i < maxLines; i++) {
      const txt = lines[i];
      if (!txt.trim()) continue;
      const indent = txt.length - txt.trimStart().length;
      const len = Math.min(56, txt.trim().length * 1.3);
      const trimmed = txt.trimStart();

      if (trimmed.startsWith("#")) ctx.fillStyle = "#4d6b47";
      else if (/^(define|blueprint)\b/.test(trimmed)) ctx.fillStyle = "#7aa2f7";
      else if (/^(if|else|repeat|choose|when|try|catch|return)\b/.test(trimmed)) ctx.fillStyle = "#9d7cd8";
      else ctx.fillStyle = "#5c627d";

      ctx.fillRect(6 + Math.min(24, indent * 1.5), 4 + i * 3, len, 1.8);
    }
    void totalHeight;
  }

  // ==========================================================================
  // Live Syntax Linting & Problems Panel
  // ==========================================================================

  let lintTimer = null;

  function scheduleLint() {
    clearTimeout(lintTimer);
    lintTimer = setTimeout(runLiveLint, 240);
  }

  async function runLiveLint() {
    const tab = activeTab();
    if (!tab) return;
    const data = await apiPost("/api/lint", {
      source: codeInput.value,
      filename: tab.name
    });
    if (data.ok) {
      tab.error = null;
    } else {
      tab.error = data;
    }
    renderProblemsPanel();
    renderEditorOverlay();
  }

  function renderProblemsPanel() {
    const tab = activeTab();
    const err = tab ? tab.error : null;
    const badge = el("problemsBadge");
    const errCount = el("statusErrCount");
    const list = el("problemsList");

    if (!err) {
      badge.textContent = "0";
      badge.classList.remove("has-err");
      errCount.textContent = "⊗ 0";
      errCount.style.color = "";
      list.innerHTML = `<div class="muted-empty">No problems have been detected in the workspace.</div>`;
      return;
    }

    badge.textContent = "1";
    badge.classList.add("has-err");
    errCount.textContent = "⊗ 1";
    errCount.style.color = "var(--accent-red)";

    const hintHtml = err.hint ? ` <span class="out-meta">— Hint: ${escapeHtml(err.hint)}</span>` : "";
    list.innerHTML = `
      <div class="problem-row" id="problemJumpRow">
        <span style="color:var(--accent-red)">⊗</span>
        <span><strong>[${escapeHtml(err.kind)}]</strong> ${escapeHtml(err.message)}${hintHtml}</span>
        <span class="out-meta" style="margin-left:auto">${escapeHtml(tab.name)} [Ln ${err.line}, Col ${err.col}]</span>
      </div>
    `;
    el("problemJumpRow").addEventListener("click", () => jumpToLine(err.line, err.col));
  }

  function jumpToLine(line, col = 1) {
    const lines = codeInput.value.split("\n");
    const targetLn = Math.max(1, Math.min(lines.length, line));
    let offset = 0;
    for (let i = 0; i < targetLn - 1; i++) {
      offset += lines[i].length + 1;
    }
    offset += Math.max(0, Math.min(lines[targetLn - 1].length, col - 1));
    codeInput.focus();
    codeInput.setSelectionRange(offset, offset);
    codeInput.scrollTop = Math.max(0, (targetLn - 5) * LINE_HEIGHT);
    syncScroll();
    renderEditorOverlay();
  }

  // ==========================================================================
  // Context-Aware Autocomplete
  // ==========================================================================

  let acTimer = null;

  function scheduleAutocomplete(force = false) {
    clearTimeout(acTimer);
    acTimer = setTimeout(() => updateAutocomplete(force), 60);
  }

  async function updateAutocomplete(force = false) {
    const pos = codeInput.selectionStart || 0;
    const before = codeInput.value.slice(0, pos);
    const lineStart = before.lastIndexOf("\n") + 1;
    const linePrefix = before.slice(lineStart);

    if (!force) {
      const isDot = /\.[a-zA-Z_0-9]*$/.test(linePrefix);
      const isUse = /^\s*(?:use|from)\s+[a-zA-Z_0-9]*$/.test(linePrefix);
      const wordMatch = /([a-zA-Z_][a-zA-Z0-9_]*)$/.exec(linePrefix);
      if (!isDot && !isUse && !(wordMatch && wordMatch[1].length >= 2)) {
        hideAutocomplete();
        return;
      }
    }

    const res = await apiPost("/api/autocomplete", {
      source: codeInput.value,
      line_prefix: linePrefix
    });

    if (!res.items || res.items.length === 0) {
      hideAutocomplete();
      return;
    }

    state.acItems = res.items;
    state.acIndex = 0;
    renderAutocompletePopup();
  }

  function renderAutocompletePopup() {
    const { line, col } = getCursorLineCol();
    const top = PAD_TOP + line * LINE_HEIGHT - codeInput.scrollTop + 2;
    const left = PAD_LEFT + (col - 1) * CHAR_WIDTH - codeInput.scrollLeft;

    acBox.style.top = `${Math.max(24, Math.min(codeInput.clientHeight - 30, top))}px`;
    acBox.style.left = `${Math.max(12, Math.min(codeInput.clientWidth - 250, left))}px`;

    acBox.innerHTML = state.acItems
      .map(
        (it, idx) => `
        <div class="ac-item ${idx === state.acIndex ? "active" : ""}" data-idx="${idx}">
          <span>${escapeHtml(it.label)}</span>
          <span class="ac-kind">${escapeHtml(it.kind)}</span>
        </div>`
      )
      .join("");
    acBox.hidden = false;

    acBox.querySelectorAll(".ac-item").forEach((node) => {
      node.addEventListener("mousedown", (e) => {
        e.preventDefault();
        state.acIndex = Number(node.dataset.idx);
        acceptAutocomplete();
      });
    });
  }

  function hideAutocomplete() {
    acBox.hidden = true;
    state.acItems = [];
  }

  function acceptAutocomplete() {
    if (acBox.hidden || state.acItems.length === 0) return false;
    const chosen = state.acItems[state.acIndex];
    hideAutocomplete();

    const pos = codeInput.selectionStart || 0;
    const val = codeInput.value;
    const before = val.slice(0, pos);
    const after = val.slice(pos);
    const m = /([a-zA-Z_][a-zA-Z0-9_]*)$/.exec(before);
    const replaceStart = m ? pos - m[1].length : pos;

    let insertText = chosen.label;
    let cursorOffset = insertText.length;
    if (["builtin", "method", "user-fn"].includes(chosen.kind) && !after.startsWith("(")) {
      insertText += "()";
      cursorOffset = insertText.length - 1;
    }

    codeInput.value = val.slice(0, replaceStart) + insertText + after;
    const newPos = replaceStart + cursorOffset;
    codeInput.setSelectionRange(newPos, newPos);
    markTabDirty();
    renderEditorOverlay();
    scheduleLint();
    return true;
  }

  // ==========================================================================
  // Explorer Tree, Tabs & File Operations
  // ==========================================================================

  function collectFlatFiles(nodes, acc = []) {
    for (const n of nodes) {
      if (n.type === "file") acc.push(n);
      else if (n.children) collectFlatFiles(n.children, acc);
    }
    return acc;
  }

  function fileBadge(name, ext) {
    if (ext === ".kid") return `<img src="/static/logo.png" width="14" height="14" alt="" style="flex-shrink:0">`;
    if (ext === ".kidc") return `<span class="file-badge kid">⚡</span>`;
    if (ext === ".json") return `<span class="file-badge json">{}</span>`;
    if (ext === ".md") return `<span class="file-badge md">M↓</span>`;
    if (ext === ".exe") return `<span class="file-badge exe">▣</span>`;
    return `<span class="file-badge other">•</span>`;
  }

  function renderTreeNodes(nodes, container, depth = 0) {
    const curTab = activeTab();
    for (const node of nodes) {
      const row = document.createElement("div");
      row.className = "tree-row" + (curTab && curTab.path === node.path ? " selected" : "");
      row.style.paddingLeft = `${12 + depth * 14}px`;

      if (node.type === "dir") {
        let isOpen = Boolean(node.open);
        row.innerHTML = `<span class="tree-chevron">${isOpen ? "▾" : "▸"}</span><span>${escapeHtml(node.name)}</span>`;
        const childWrap = document.createElement("div");
        childWrap.style.display = isOpen ? "block" : "none";
        renderTreeNodes(node.children || [], childWrap, depth + 1);

        row.addEventListener("click", () => {
          isOpen = !isOpen;
          node.open = isOpen;
          row.querySelector(".tree-chevron").textContent = isOpen ? "▾" : "▸";
          childWrap.style.display = isOpen ? "block" : "none";
        });

        container.appendChild(row);
        container.appendChild(childWrap);
      } else {
        row.innerHTML = `<span class="tree-chevron"></span>${fileBadge(node.name, node.ext)}<span>${escapeHtml(node.name)}</span>`;
        row.addEventListener("click", () => openFileByPath(node.path));
        container.appendChild(row);
      }
    }
  }

  function refreshTreeUI(tree) {
    state.tree = tree;
    state.flatFiles = collectFlatFiles(tree);
    const wrap = el("fileTree");
    wrap.innerHTML = "";
    renderTreeNodes(tree, wrap, 0);
  }

  async function openFileByPath(path) {
    const existing = state.tabs.find((t) => t.path === path);
    if (existing) {
      switchTab(existing.id);
      return;
    }
    const res = await apiGet(`/api/file?path=${encodeURIComponent(path)}`);
    if (!res.ok) return;
    createOrSelectTab({ name: res.name, path: res.path, content: res.content, dirty: false });
  }

  function createOrSelectTab({ name, path = null, content = "", dirty = false }) {
    const id = "tab_" + Date.now() + "_" + Math.random().toString(36).slice(2, 6);
    const newTab = {
      id,
      name,
      path,
      content,
      dirty,
      breakpoints: new Set(),
      cursor: 0,
      scrollTop: 0,
      error: null
    };
    state.tabs.push(newTab);
    switchTab(id);
  }

  function switchTab(id) {
    const prev = activeTab();
    if (prev) {
      prev.content = codeInput.value;
      prev.cursor = codeInput.selectionStart || 0;
      prev.scrollTop = codeInput.scrollTop;
    }

    state.activeTabId = id;
    const next = activeTab();
    if (!next) return;

    codeInput.value = next.content;
    codeInput.setSelectionRange(next.cursor, next.cursor);
    codeInput.scrollTop = next.scrollTop;
    state.debugLine = null;

    renderTabsStrip();
    updateBreadcrumbs();
    refreshTreeUI(state.tree);
    renderEditorOverlay();
    scheduleLint();
    apiPost("/api/debug/breakpoints", { breakpoints: Array.from(next.breakpoints) });
  }

  function closeTab(id, event) {
    if (event) event.stopPropagation();
    const idx = state.tabs.findIndex((t) => t.id === id);
    if (idx === -1) return;
    state.tabs.splice(idx, 1);
    if (state.tabs.length === 0) {
      createOrSelectTab({
        name: "untitled.kid",
        content: '# KIDDO Scratchpad\nshow("Hello from KIDDO Studio!")\n'
      });
      return;
    }
    if (state.activeTabId === id) {
      const nextTab = state.tabs[Math.max(0, idx - 1)];
      switchTab(nextTab.id);
    } else {
      renderTabsStrip();
    }
  }

  function markTabDirty() {
    const tab = activeTab();
    if (!tab) return;
    tab.content = codeInput.value;
    if (!tab.dirty) {
      tab.dirty = true;
      renderTabsStrip();
    }
  }

  function renderTabsStrip() {
    const strip = el("tabsStrip");
    strip.innerHTML = "";
    for (const tab of state.tabs) {
      const node = document.createElement("div");
      node.className = "editor-tab" + (tab.id === state.activeTabId ? " active" : "");
      const ext = tab.name.includes(".") ? "." + tab.name.split(".").pop().toLowerCase() : ".kid";
      const dot = tab.dirty ? " ●" : "";
      node.innerHTML = `
        ${fileBadge(tab.name, ext)}
        <span class="tab-title">${escapeHtml(tab.name)}${dot}</span>
        <button type="button" class="tab-close" title="Close (Ctrl+W)" aria-label="Close ${escapeHtml(tab.name)}">✕</button>
      `;
      node.addEventListener("click", () => switchTab(tab.id));
      node.querySelector(".tab-close").addEventListener("click", (e) => closeTab(tab.id, e));
      strip.appendChild(node);
    }
  }

  function updateBreadcrumbs() {
    const tab = activeTab();
    el("crumbFolder").textContent = state.workspaceName;
    el("crumbFile").textContent = tab ? tab.name : "untitled.kid";
  }

  async function saveActiveTab() {
    const tab = activeTab();
    if (!tab) return false;
    tab.content = codeInput.value;

    if (!tab.path) {
      openPromptModal("Save KIDDO File As", "Enter file name (e.g. my_app.kid):", tab.name, async (chosenName) => {
        const res = await apiPost("/api/file/save", { name: chosenName, content: tab.content });
        if (res.ok) {
          tab.name = res.name;
          tab.path = res.path;
          tab.dirty = false;
          refreshTreeUI(res.tree);
          renderTabsStrip();
          updateBreadcrumbs();
        }
      });
      return false;
    }

    const res = await apiPost("/api/file/save", { path: tab.path, content: tab.content });
    if (res.ok) {
      tab.dirty = false;
      refreshTreeUI(res.tree);
      renderTabsStrip();
      return true;
    }
    return false;
  }

  // ==========================================================================
  // Run, Bytecode VM, Debug, Stop & Standalone .exe Builder
  // ==========================================================================

  function appendOutput(text, cls = "") {
    const span = document.createElement("span");
    if (cls) span.className = cls;
    span.textContent = text;
    outputStream.appendChild(span);
    outputStream.scrollTop = outputStream.scrollHeight;
  }

  function switchBottomPanel(panelName) {
    el("bottomPanel").classList.remove("collapsed");
    document.querySelectorAll(".panel-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.panel === panelName);
    });
    document.querySelectorAll(".panel-body").forEach((p) => {
      p.classList.toggle("active", p.id === `panel-${panelName}`);
    });
  }

  function switchSidebarView(viewName) {
    el("sidebar").classList.remove("collapsed");
    document.querySelectorAll(".activity-btn[data-view]").forEach((b) => {
      b.classList.toggle("active", b.dataset.view === viewName);
    });
    document.querySelectorAll(".sidebar-view").forEach((v) => {
      v.classList.toggle("active", v.id === `view-${viewName}`);
    });
    if (viewName === "packages") loadPackagesCatalog();
    if (viewName === "compiler") refreshCompilerInspector();
  }

  async function startExecution({ useVM = false, debug = false } = {}) {
    const tab = activeTab();
    if (!tab) return;
    tab.content = codeInput.value;
    if (tab.path && tab.dirty) {
      await saveActiveTab();
    }

    state.debugLine = null;
    renderEditorOverlay();
    switchBottomPanel("output");
    outputStream.innerHTML = "";

    const modeLabel = debug ? "Visual Debugger" : (useVM ? "Bytecode VM" : "Interpreter");
    appendOutput(`▶ Running ${tab.name} (${modeLabel})...\n`, "out-meta");
    if (debug) switchSidebarView("debug");

    setRunningUI(true, false);
    await apiPost("/api/run", {
      source: tab.content,
      filename: tab.name,
      path: tab.path,
      use_vm: useVM,
      debug,
      breakpoints: Array.from(tab.breakpoints)
    });
  }

  function setRunningUI(running, paused) {
    state.running = running;
    state.paused = paused;
    el("btnStop").disabled = !running;
    el("btnDebugStopSide").disabled = !running;

    document.querySelectorAll(".dbg-step-btn[data-act]").forEach((b) => {
      b.disabled = !paused;
    });

    el("statusRunnerState").textContent = paused
      ? `Paused (Ln ${state.debugLine || "?"})`
      : (running ? "Running..." : "Ready");
  }

  let windowUnloading = false;

  async function pollBackendEvents() {
    if (windowUnloading) return;
    try {
      const data = await apiGet("/api/poll?wait=0.25");
      for (const ev of data.events || []) {
        if (ev.kind === "stdout") {
          appendOutput(ev.payload + "\n");
        } else if (ev.kind === "stderr") {
          appendOutput(ev.payload + "\n", "out-err");
        } else if (ev.kind === "ask") {
          switchBottomPanel("output");
          if (ev.payload) appendOutput(ev.payload, "out-cmd");
          el("askPromptLabel").textContent = ev.payload || "Input:";
          el("askPromptBar").hidden = false;
          el("askInput").value = "";
          el("askInput").focus();
        } else if (ev.kind === "paused") {
          state.debugLine = ev.line;
          setRunningUI(true, true);
          switchSidebarView("debug");
          renderDebugSnapshot(ev);
          jumpToLine(ev.line, 1);
        } else if (ev.kind === "resumed") {
          state.debugLine = null;
          setRunningUI(true, false);
          renderEditorOverlay();
        } else if (ev.kind === "runtime_error") {
          appendOutput("\n" + ev.report + "\n", "out-err");
          const tab = activeTab();
          if (tab && ev.line) {
            tab.error = {
              kind: ev.error_kind,
              message: ev.message,
              line: ev.line,
              col: ev.col || 1,
              length: ev.length || 1,
              hint: ev.hint || ""
            };
            renderProblemsPanel();
            renderEditorOverlay();
          }
        } else if (ev.kind === "finished") {
          el("askPromptBar").hidden = true;
          state.debugLine = null;
          setRunningUI(false, false);
          el("debugStatusLabel").textContent = "Idle — click line gutter to toggle ● breakpoints";
          appendOutput(`\n${ev.payload}\n`, "out-meta");
          renderEditorOverlay();
        }
      }
    } catch (_err) {
      // Server shutting down or momentary reconnect
    }
    if (!windowUnloading) {
      setTimeout(pollBackendEvents, 35);
    }
  }

  function renderDebugSnapshot(snap) {
    el("debugStatusLabel").textContent = `Paused at Ln ${snap.line} in ${snap.function}`;
    const varsEl = el("debugVarsList");
    if (!snap.variables || snap.variables.length === 0) {
      varsEl.innerHTML = `<div class="muted-empty">No local variables</div>`;
    } else {
      varsEl.innerHTML = snap.variables
        .map(
          (v) => `
          <div class="var-row">
            <span class="var-key">${escapeHtml(v.name)}</span>
            <span class="var-val">${escapeHtml(v.value)}</span>
            <span class="var-type">${escapeHtml(v.type)}</span>
          </div>`
        )
        .join("");
    }

    el("debugStackList").innerHTML = (snap.call_stack || [])
      .map((s) => `<div class="var-row"><span>${escapeHtml(s)}</span></div>`)
      .join("");

    const watchExpr = el("debugWatchInput").value.trim();
    if (watchExpr) evalDebugWatch(watchExpr);
  }

  async function evalDebugWatch(expr) {
    const res = await apiPost("/api/debug/eval", { expr });
    el("debugWatchResult").textContent = res.result || "";
  }

  // ==========================================================================
  // Packages View & Compiler Bytecode Inspector
  // ==========================================================================

  async function loadPackagesCatalog() {
    const res = await apiGet("/api/packages");
    const container = el("packagesList");
    container.innerHTML = "";

    for (const pkg of res.packages || []) {
      const card = document.createElement("div");
      card.className = "pkg-card";
      card.innerHTML = `
        <div class="pkg-top">
          <div>
            <span class="pkg-name">${escapeHtml(pkg.name)}</span>
            <span class="pkg-ver">v${escapeHtml(pkg.version)}</span>
          </div>
          <button type="button" class="${pkg.installed ? "btn-ghost-xs" : "btn-primary-xs"}">
            ${pkg.installed ? "Uninstall" : "Install"}
          </button>
        </div>
        <div class="pkg-desc">${escapeHtml(pkg.description)}</div>
      `;
      card.querySelector("button").addEventListener("click", async () => {
        const endpoint = pkg.installed ? "/api/packages/remove" : "/api/packages/install";
        const out = await apiPost(endpoint, { name: pkg.name });
        if (out.tree) refreshTreeUI(out.tree);
        loadPackagesCatalog();
      });
      container.appendChild(card);
    }
  }

  async function refreshCompilerInspector() {
    const tab = activeTab();
    if (!tab) return;
    const res = await apiPost("/api/bytecode", {
      source: codeInput.value,
      filename: tab.name
    });
    if (!res.ok) {
      el("compilerStatsBar").textContent = "Syntax Error";
      el("compilerCodeView").textContent = res.error || "";
      return;
    }
    state.compilerData = res;
    el("compilerStatsBar").textContent = res.stats;
    el("compilerCodeView").textContent = res[state.compilerMode] || "";
  }

  async function buildExeForActive() {
    const tab = activeTab();
    if (!tab) return;
    if (!tab.path || tab.dirty) {
      const saved = await saveActiveTab();
      if (!saved && !tab.path) return;
    }
    switchBottomPanel("output");
    appendOutput(`\n📦 Building standalone Windows .exe for ${tab.name}...\n`, "out-meta");
    const res = await apiPost("/api/build", { path: tab.path });
    if (!res.ok) {
      appendOutput(`[Build Error] ${res.error}\n`, "out-err");
      return;
    }
    appendOutput(`  Bytecode (.kidc) : ${res.kidc}\n`);
    appendOutput(`  Portable (.pyz)  : ${res.pyz}\n`);
    if (res.exe) appendOutput(`  Windows (.exe)   : ${res.exe}\n`, "out-in");
    if (res.tree) refreshTreeUI(res.tree);
  }

  // ==========================================================================
  // Modals: Command Palette (Ctrl+P) & Input Prompt Modal
  // ==========================================================================

  const COMMANDS = [
    { label: "> KIDDO: Run Current File", shortcut: "F5", run: () => startExecution({ useVM: false }) },
    { label: "> KIDDO: Compile & Run on Bytecode VM", shortcut: "Ctrl+F5", run: () => startExecution({ useVM: true }) },
    { label: "> KIDDO: Start Visual Step Debugger", shortcut: "F6", run: () => startExecution({ debug: true }) },
    { label: "> KIDDO: Build Standalone Windows .exe", shortcut: "F7", run: buildExeForActive },
    { label: "> KIDDO: Inspect Bytecode, IR & x86-64 ASM", shortcut: "F8", run: () => switchSidebarView("compiler") },
    { label: "> KIDDO: Manage Packages", shortcut: "Ctrl+Shift+X", run: () => switchSidebarView("packages") },
    { label: "> File: New .kid File", shortcut: "Ctrl+N", run: promptNewFile },
    { label: "> File: Open Workspace Folder...", shortcut: "", run: promptOpenWorkspace }
  ];

  function openCommandPalette(initialPrefix = "") {
    const dlg = el("paletteDialog");
    const input = el("paletteInput");
    if (!dlg.open) dlg.showModal();
    input.value = initialPrefix;
    input.focus();
    renderPaletteItems(initialPrefix);
  }

  function renderPaletteItems(query) {
    const list = el("paletteList");
    const q = query.trim().toLowerCase();
    const entries = [];

    if (q.startsWith(">")) {
      const cq = q.slice(1).trim();
      for (const c of COMMANDS) {
        if (!cq || c.label.toLowerCase().includes(cq)) {
          entries.push({ label: c.label, right: c.shortcut, action: c.run });
        }
      }
    } else {
      for (const f of state.flatFiles) {
        if (!q || f.name.toLowerCase().includes(q) || f.path.toLowerCase().includes(q)) {
          entries.push({
            label: f.name,
            right: f.path.replace(state.workspace, "").replace(/^[\\/]/, ""),
            action: () => openFileByPath(f.path)
          });
        }
      }
      for (const c of COMMANDS) {
        if (!q || c.label.toLowerCase().includes(q)) {
          entries.push({ label: c.label, right: c.shortcut, action: c.run });
        }
      }
    }

    list.innerHTML = "";
    entries.slice(0, 20).forEach((item, idx) => {
      const row = document.createElement("div");
      row.className = "palette-item" + (idx === 0 ? " active" : "");
      row.innerHTML = `<span>${escapeHtml(item.label)}</span><span class="palette-shortcut">${escapeHtml(item.right || "")}</span>`;
      row.addEventListener("click", () => {
        el("paletteDialog").close();
        item.action();
      });
      list.appendChild(row);
    });
    list._currentEntries = entries;
  }

  function openPromptModal(title, desc, defaultValue, onConfirm) {
    const dlg = el("promptDialog");
    el("promptDialogTitle").textContent = title;
    el("promptDialogDesc").textContent = desc;
    const inp = el("promptDialogInput");
    inp.value = defaultValue || "";
    state.promptAction = onConfirm;
    if (!dlg.open) dlg.showModal();
    inp.focus();
    inp.select();
  }

  function promptNewFile() {
    openPromptModal("New KIDDO File", "Relative path inside workspace (e.g. hello.kid):", "script.kid", async (val) => {
      const res = await apiPost("/api/file/create", { rel_path: val, is_dir: false });
      if (res.ok) {
        refreshTreeUI(res.tree);
        createOrSelectTab({ name: res.name, path: res.path, content: res.content, dirty: false });
      }
    });
  }

  function promptNewFolder() {
    openPromptModal("New Folder", "Folder path inside workspace:", "src", async (val) => {
      const res = await apiPost("/api/file/create", { rel_path: val, is_dir: true });
      if (res.ok) refreshTreeUI(res.tree);
    });
  }

  function promptOpenWorkspace() {
    openPromptModal("Open Workspace Folder", "Enter full folder path on disk:", state.workspace, async (val) => {
      const res = await apiPost("/api/workspace/open", { path: val });
      if (res.ok) {
        state.workspace = res.workspace;
        state.workspaceName = res.workspace_name;
        el("workspaceLabel").textContent = state.workspaceName;
        el("commandCenterTitle").textContent = `${state.workspaceName} — Search files or '>' commands (Ctrl+P)`;
        el("termPromptPath").textContent = `PS ${state.workspace}> kiddo>`;
        refreshTreeUI(res.tree);
        updateBreadcrumbs();
      }
    });
  }

  // ==========================================================================
  // Editor Keyboard, Scroll & Drag Splitter Bindings
  // ==========================================================================

  function syncScroll() {
    codeHighlight.scrollTop = codeInput.scrollTop;
    codeHighlight.scrollLeft = codeInput.scrollLeft;
    lineGutter.scrollTop = codeInput.scrollTop;
    updateLineBars();
    drawMinimap(codeInput.value.split("\n"));
  }

  function bindEvents() {
    codeInput.addEventListener("scroll", syncScroll);
    codeInput.addEventListener("click", () => {
      hideAutocomplete();
      updateLineBars();
      renderGutter(codeInput.value.split("\n").length);
    });

    codeInput.addEventListener("input", () => {
      markTabDirty();
      renderEditorOverlay();
      scheduleLint();
      scheduleAutocomplete(false);
    });

    codeInput.addEventListener("keydown", (e) => {
      // Autocomplete navigation when open
      if (!acBox.hidden && state.acItems.length > 0) {
        if (e.key === "ArrowDown") {
          e.preventDefault();
          state.acIndex = (state.acIndex + 1) % state.acItems.length;
          renderAutocompletePopup();
          return;
        }
        if (e.key === "ArrowUp") {
          e.preventDefault();
          state.acIndex = (state.acIndex - 1 + state.acItems.length) % state.acItems.length;
          renderAutocompletePopup();
          return;
        }
        if (e.key === "Tab" || e.key === "Enter") {
          e.preventDefault();
          acceptAutocomplete();
          return;
        }
        if (e.key === "Escape") {
          e.preventDefault();
          hideAutocomplete();
          return;
        }
      }

      // Smart Enter auto-indentation (+4 spaces after ':')
      if (e.key === "Enter") {
        e.preventDefault();
        const start = codeInput.selectionStart;
        const end = codeInput.selectionEnd;
        const val = codeInput.value;
        const lineStart = val.lastIndexOf("\n", start - 1) + 1;
        const lineBefore = val.slice(lineStart, start);
        let indent = (/^(\s*)/.exec(lineBefore) || ["", ""])[1];
        const codeOnly = lineBefore.split("#")[0].trimEnd();
        if (codeOnly.endsWith(":")) indent += "    ";

        const ins = "\n" + indent;
        codeInput.value = val.slice(0, start) + ins + val.slice(end);
        const cur = start + ins.length;
        codeInput.setSelectionRange(cur, cur);
        markTabDirty();
        renderEditorOverlay();
        scheduleLint();
        return;
      }

      // 4-space Tab / Shift+Tab
      if (e.key === "Tab") {
        e.preventDefault();
        const start = codeInput.selectionStart;
        const end = codeInput.selectionEnd;
        const val = codeInput.value;
        if (e.shiftKey) {
          const lineStart = val.lastIndexOf("\n", start - 1) + 1;
          const leading = val.slice(lineStart, lineStart + 4);
          const rm = leading.length - leading.trimStart().length;
          if (rm > 0) {
            codeInput.value = val.slice(0, lineStart) + val.slice(lineStart + rm);
            codeInput.setSelectionRange(Math.max(lineStart, start - rm), Math.max(lineStart, end - rm));
          }
        } else {
          codeInput.value = val.slice(0, start) + "    " + val.slice(end);
          codeInput.setSelectionRange(start + 4, start + 4);
        }
        markTabDirty();
        renderEditorOverlay();
        scheduleLint();
        return;
      }

      // Ctrl+/ Toggle Line Comment
      if (e.ctrlKey && e.key === "/") {
        e.preventDefault();
        const start = codeInput.selectionStart;
        const val = codeInput.value;
        const lineStart = val.lastIndexOf("\n", start - 1) + 1;
        const lineEndIdx = val.indexOf("\n", start);
        const lineEnd = lineEndIdx === -1 ? val.length : lineEndIdx;
        const lineTxt = val.slice(lineStart, lineEnd);
        let updated;
        let delta;
        if (lineTxt.trimStart().startsWith("#")) {
          const hashPos = lineTxt.indexOf("#");
          const rmLen = lineTxt.slice(hashPos, hashPos + 2) === "# " ? 2 : 1;
          updated = lineTxt.slice(0, hashPos) + lineTxt.slice(hashPos + rmLen);
          delta = -rmLen;
        } else {
          updated = "# " + lineTxt;
          delta = 2;
        }
        codeInput.value = val.slice(0, lineStart) + updated + val.slice(lineEnd);
        codeInput.setSelectionRange(start + delta, start + delta);
        markTabDirty();
        renderEditorOverlay();
        scheduleLint();
        return;
      }

      // Auto-closing brackets & quotes
      if (!e.ctrlKey && !e.altKey && AUTO_PAIRS[e.key]) {
        const start = codeInput.selectionStart;
        const end = codeInput.selectionEnd;
        const val = codeInput.value;
        const nextCh = val[start] || "";
        const closeCh = AUTO_PAIRS[e.key];
        if (start === end && e.key === closeCh && nextCh === closeCh) {
          e.preventDefault();
          codeInput.setSelectionRange(start + 1, start + 1);
          return;
        }
        if (start === end && (!nextCh || /[\s)\]}:,]/.test(nextCh))) {
          e.preventDefault();
          codeInput.value = val.slice(0, start) + e.key + closeCh + val.slice(end);
          codeInput.setSelectionRange(start + 1, start + 1);
          markTabDirty();
          renderEditorOverlay();
        }
      }
    });

    // Gutter click -> toggle breakpoint
    lineGutter.addEventListener("click", (e) => {
      const row = e.target.closest(".gutter-row");
      const tab = activeTab();
      if (!row || !tab) return;
      const ln = Number(row.dataset.line);
      if (tab.breakpoints.has(ln)) tab.breakpoints.delete(ln);
      else tab.breakpoints.add(ln);
      renderGutter(codeInput.value.split("\n").length);
      apiPost("/api/debug/breakpoints", { breakpoints: Array.from(tab.breakpoints) });
    });

    // Minimap click -> scroll to region
    minimap.addEventListener("click", (e) => {
      const r = minimap.getBoundingClientRect();
      const clickedLine = Math.floor((e.clientY - r.top) / 3);
      codeInput.scrollTop = Math.max(0, (clickedLine - 8) * LINE_HEIGHT);
      syncScroll();
    });

    // Activity Bar switching
    document.querySelectorAll(".activity-btn[data-view]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const view = btn.dataset.view;
        const sidebar = el("sidebar");
        if (btn.classList.contains("active") && !sidebar.classList.contains("collapsed")) {
          sidebar.classList.add("collapsed");
        } else {
          switchSidebarView(view);
        }
      });
    });

    // Bottom Panel Tabs
    document.querySelectorAll(".panel-tab").forEach((btn) => {
      btn.addEventListener("click", () => switchBottomPanel(btn.dataset.panel));
    });

    // Compiler Inspector Mode Tabs
    document.querySelectorAll(".comp-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".comp-tab").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.compilerMode = btn.dataset.target;
        el("compilerCodeView").textContent = state.compilerData[state.compilerMode] || "";
      });
    });

    // Top & Editor Buttons
    el("btnNewFile").addEventListener("click", promptNewFile);
    el("btnSideNewFile").addEventListener("click", promptNewFile);
    el("btnSideNewFolder").addEventListener("click", promptNewFolder);
    el("btnOpenFolder").addEventListener("click", promptOpenWorkspace);
    el("btnSaveFile").addEventListener("click", saveActiveTab);
    el("btnBuildExeMenu").addEventListener("click", buildExeForActive);
    el("btnCommandPalette").addEventListener("click", () => openCommandPalette(""));
    el("btnShortcutsHelp").addEventListener("click", () => openCommandPalette(">"));
    el("btnClosePalette").addEventListener("click", () => el("paletteDialog").close());

    el("btnToggleSidebar").addEventListener("click", () => el("sidebar").classList.toggle("collapsed"));
    el("btnToggleBottom").addEventListener("click", () => el("bottomPanel").classList.toggle("collapsed"));
    el("btnClosePanel").addEventListener("click", () => el("bottomPanel").classList.add("collapsed"));
    el("statusDiagnostics").addEventListener("click", () => switchBottomPanel("problems"));

    el("btnSideRefresh").addEventListener("click", async () => {
      const ws = await apiGet("/api/workspace");
      refreshTreeUI(ws.tree);
    });

    el("btnRun").addEventListener("click", () => startExecution({ useVM: false }));
    el("btnRunVM").addEventListener("click", () => startExecution({ useVM: true }));
    el("btnDebugTop").addEventListener("click", () => startExecution({ debug: true }));
    el("btnStartDebugSide").addEventListener("click", () => startExecution({ debug: true }));
    el("btnStop").addEventListener("click", () => apiPost("/api/stop"));
    el("btnDebugStopSide").addEventListener("click", () => apiPost("/api/stop"));
    el("btnInspectBC").addEventListener("click", () => switchSidebarView("compiler"));
    el("btnRefreshCompiler").addEventListener("click", refreshCompilerInspector);

    document.querySelectorAll(".dbg-step-btn[data-act]").forEach((btn) => {
      btn.addEventListener("click", () => apiPost("/api/debug/action", { action: btn.dataset.act }));
    });

    el("debugWatchInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") evalDebugWatch(e.target.value.trim());
    });

    el("btnClearPanel").addEventListener("click", () => {
      outputStream.innerHTML = "";
      terminalLog.innerHTML = "";
    });

    // Interactive ask() submission
    const sendAsk = async () => {
      const val = el("askInput").value;
      el("askPromptBar").hidden = true;
      appendOutput(val + "\n", "out-in");
      await apiPost("/api/input", { text: val });
    };
    el("btnSubmitAsk").addEventListener("click", sendAsk);
    el("askInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") sendAsk();
    });

    // Embedded KIDDO Terminal REPL
    el("terminalInput").addEventListener("keydown", async (e) => {
      if (e.key !== "Enter") return;
      const cmd = e.target.value.trim();
      if (!cmd) return;
      e.target.value = "";
      const head = document.createElement("div");
      head.className = "out-cmd";
      head.textContent = `kiddo> ${cmd}`;
      terminalLog.appendChild(head);

      const res = await apiPost("/api/terminal", { command: cmd });
      if (res.output) {
        const body = document.createElement("div");
        body.textContent = res.output;
        terminalLog.appendChild(body);
      }
      if (res.tree) refreshTreeUI(res.tree);
      terminalLog.scrollTop = terminalLog.scrollHeight;
    });

    // File Search Filter
    el("fileSearchInput").addEventListener("input", (e) => {
      const q = e.target.value.trim().toLowerCase();
      const box = el("searchResults");
      box.innerHTML = "";
      for (const f of state.flatFiles) {
        if (!q || f.name.toLowerCase().includes(q)) {
          const row = document.createElement("div");
          row.className = "tree-row";
          row.style.paddingLeft = "8px";
          row.innerHTML = `${fileBadge(f.name, f.ext)}<span>${escapeHtml(f.name)}</span>`;
          row.addEventListener("click", () => openFileByPath(f.path));
          box.appendChild(row);
        }
      }
    });

    // Command Palette filtering & Enter
    el("paletteInput").addEventListener("input", (e) => renderPaletteItems(e.target.value));
    el("paletteInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        const entries = el("paletteList")._currentEntries || [];
        if (entries.length > 0) {
          el("paletteDialog").close();
          entries[0].action();
        }
      }
    });

    // Prompt Modal Confirm (read returnValue first, then reset to '' per dialog best practices)
    el("promptDialog").addEventListener("close", () => {
      const dlg = el("promptDialog");
      const choice = dlg.returnValue;
      dlg.returnValue = "";
      if (choice === "confirm" && state.promptAction) {
        const val = el("promptDialogInput").value.trim();
        if (val) state.promptAction(val);
      }
      state.promptAction = null;
    });
    el("paletteDialog").addEventListener("close", () => {
      el("paletteDialog").returnValue = "";
    });

    // Drag Resizers
    setupDragResizer(el("sidebarResizer"), (dx) => {
      const sb = el("sidebar");
      sb.style.width = `${Math.max(170, Math.min(520, sb.offsetWidth + dx))}px`;
    }, true);

    setupDragResizer(el("panelResizer"), (dy) => {
      const bp = el("bottomPanel");
      bp.style.height = `${Math.max(110, Math.min(540, bp.offsetHeight - dy))}px`;
      drawMinimap(codeInput.value.split("\n"));
    }, false);

    // Global Keyboard Shortcuts (VS Code parity!)
    window.addEventListener("keydown", (e) => {
      if (e.ctrlKey && e.code === "Space") {
        e.preventDefault();
        scheduleAutocomplete(true);
      } else if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === "p") {
        e.preventDefault();
        openCommandPalette(">");
      } else if (e.ctrlKey && !e.shiftKey && e.key.toLowerCase() === "p") {
        e.preventDefault();
        openCommandPalette("");
      } else if (e.ctrlKey && e.key.toLowerCase() === "s") {
        e.preventDefault();
        saveActiveTab();
      } else if (e.ctrlKey && e.key.toLowerCase() === "n") {
        e.preventDefault();
        promptNewFile();
      } else if (e.ctrlKey && e.key.toLowerCase() === "w") {
        e.preventDefault();
        if (state.activeTabId) closeTab(state.activeTabId);
      } else if (e.ctrlKey && e.key.toLowerCase() === "b") {
        e.preventDefault();
        el("sidebar").classList.toggle("collapsed");
      } else if (e.ctrlKey && e.key.toLowerCase() === "j") {
        e.preventDefault();
        el("bottomPanel").classList.toggle("collapsed");
      } else if (e.shiftKey && e.altKey && e.key.toLowerCase() === "f") {
        e.preventDefault();
        const tab = activeTab();
        if (tab) {
          apiPost("/api/format", { source: codeInput.value, filename: tab.name }).then((res) => {
            if (res.ok && typeof res.formatted === "string" && res.formatted !== codeInput.value) {
              codeInput.value = res.formatted;
              markTabDirty();
              renderEditorOverlay();
              scheduleLint();
            }
          });
        }
      } else if (e.key === "F5") {
        e.preventDefault();
        if (state.paused) apiPost("/api/debug/action", { action: "continue" });
        else startExecution({ useVM: e.ctrlKey, debug: false });
      } else if (e.key === "F6") {
        e.preventDefault();
        startExecution({ debug: true });
      } else if (e.key === "F7") {
        e.preventDefault();
        buildExeForActive();
      } else if (e.key === "F8") {
        e.preventDefault();
        switchSidebarView("compiler");
      } else if (e.key === "F10" && state.paused) {
        e.preventDefault();
        apiPost("/api/debug/action", { action: "next" });
      } else if (e.key === "F11" && state.paused) {
        e.preventDefault();
        apiPost("/api/debug/action", { action: e.shiftKey ? "out" : "step" });
      }
    });

    window.addEventListener("resize", () => drawMinimap(codeInput.value.split("\n")));
  }

  function setupDragResizer(handle, onDelta, horizontal) {
    let dragging = false;
    let lastPos = 0;
    handle.addEventListener("pointerdown", (e) => {
      dragging = true;
      lastPos = horizontal ? e.clientX : e.clientY;
      handle.setPointerCapture(e.pointerId);
    });
    handle.addEventListener("pointermove", (e) => {
      if (!dragging) return;
      const cur = horizontal ? e.clientX : e.clientY;
      onDelta(cur - lastPos);
      lastPos = cur;
    });
    handle.addEventListener("pointerup", () => {
      dragging = false;
    });
  }

  // ==========================================================================
  // Boot Workbench
  // ==========================================================================

  async function init() {
    installDialogFallbacks();
    bindEvents();

    const ws = await apiGet("/api/workspace");
    state.workspace = ws.workspace;
    state.workspaceName = ws.workspace_name;

    el("workspaceLabel").textContent = state.workspaceName;
    el("commandCenterTitle").textContent = `${state.workspaceName} — Search files or '>' commands (Ctrl+P)`;
    el("termPromptPath").textContent = `PS ${state.workspace}> kiddo>`;
    terminalLog.innerHTML = `<div class="out-meta">KIDDO Developer Terminal v${escapeHtml(ws.version)} — Type KIDDO expressions, :vars, :pkg search, or :help</div>`;

    refreshTreeUI(ws.tree);

    if (ws.initial_file) {
      createOrSelectTab({
        name: ws.initial_file.name,
        path: ws.initial_file.path,
        content: ws.initial_file.content,
        dirty: false
      });
    } else {
      createOrSelectTab({
        name: "welcome.kid",
        content: '# Welcome to KIDDO Studio!\nname = ask("What is your name? ")\nrepeat 3 times:\n    show("Hello {name} #{current}!")\n'
      });
    }

    window.addEventListener("pagehide", () => {
      windowUnloading = true;
      try {
        navigator.sendBeacon("/api/window-closed", "{}");
      } catch (_err) {}
    });

    setInterval(() => {
      if (!windowUnloading) {
        fetch("/api/ping", { cache: "no-store" }).catch(() => {});
      }
    }, 3000);

    pollBackendEvents();
  }

  init();
})();

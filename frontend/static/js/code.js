// Coding workspace: file tree, editor with several open files, agent, assistant, patches, sandboxed runs, git and search.
import { RunPanel, newRunForm } from "./agent.js";
import { ApiError, del, download, get, post, put, readSSE, patch as change, api } from "./api.js";
import { refreshProjects, refreshProviders, state } from "./app.js";
import { ChatPanel } from "./chat.js";
import { diffView } from "./diff.js";
import { Editor, textDiff } from "./editor.js";
import { createSample, deleted, indexState, indexStatus, sampleAgain, showSample, updateIndex } from "./indexing.js";
import { projectSettings } from "./routing.js";
import { badge, clear, confirmDialog, drawing, errorToast, fmtBytes, fmtTime, h, menu, modal, prompt, select, statusBadge, toast } from "./ui.js";
import { tabKeys } from "./focus.js";

let ctx = null;

const LANG_BY_EXT = { py: "python", js: "js", mjs: "js", ts: "ts", tsx: "ts", jsx: "js", go: "go", rs: "rust",
  java: "java", c: "c", h: "c", cpp: "c", hpp: "c", sh: "bash", sql: "sql", json: "json",
  yml: "yaml", yaml: "yaml", toml: "toml", ini: "toml", cfg: "toml" };

function langOf(path) { return LANG_BY_EXT[(path.split(".").pop() || "").toLowerCase()] || ""; }

// Open files of every project in this browser tab, with unsaved text: they are still there after a visit to another view.
const OPEN = new Map();
function openFiles(pid) {
  if (!OPEN.has(pid)) {
    const files = new Map();
    for (const k of Object.keys(sessionStorage)) { // text that was not saved before the page was loaded again
      if (!k.startsWith(`unsaved:${pid}:`)) continue;
      try { const f = JSON.parse(sessionStorage.getItem(k)); files.set(f.path, { ...f, dirty: true, top: 0, left: 0 }); } catch { sessionStorage.removeItem(k); }
    }
    OPEN.set(pid, { files, active: [...files.keys()][0] || "" });
  }
  return OPEN.get(pid);
}
/** The text field of a browser knows one kind of line end. A file with the others (Windows) gets them back when it is saved. */
const lines = (content) => ({ text: content.replace(/\r\n?/g, "\n"), ends: /\r(?!\n)/.test(content) ? "mixed" : content.includes("\r\n") ? (/(^|[^\r])\n/.test(content) ? "mixed" : "\r\n") : "\n" });
const asStored = (f, text) => (f.ends === "\r\n" ? text.replace(/\n/g, "\r\n") : text);
const about = (f) => `${fmtBytes(f.size)} · ${langOf(f.path) || "text"}${f.ends === "\r\n" ? " · Windows line ends" : f.ends === "mixed" ? " · mixed line ends: saving makes them alike" : ""}`;

/** Text that was not saved survives a reload of the page, in this tab only. */
function keepText(pid, f) {
  const key = `unsaved:${pid}:${f.path}`;
  try {
    if (f.dirty) sessionStorage.setItem(key, JSON.stringify({ path: f.path, sha256: f.sha256, saved: f.saved, text: f.text, size: f.size, ends: f.ends })); else sessionStorage.removeItem(key);
  } catch { sessionStorage.removeItem(key); /* too long for the browser: the question before leaving the page remains */ }
}
window.addEventListener("airag:forget", () => OPEN.clear()); // it belongs to somebody who has signed out
window.addEventListener("beforeunload", (e) => {
  if ([...OPEN.values()].some((o) => [...o.files.values()].some((f) => f.dirty))) e.preventDefault();
});

class CodeView {
  constructor(root, projectId) {
    this.root = root;
    this.pid = projectId;
    this.open = openFiles(projectId); // files: key -> {path, sha256, text, size, binary, dirty, top, left} or {diff, title}
    this.expanded = new Set(JSON.parse(sessionStorage.getItem(`code.expanded.${projectId}`) || "[]"));
    this.tab = { index: "search" }[sessionStorage.getItem("code.tab")] || sessionStorage.getItem("code.tab") || "assistant";
    this.execAbort = null;
    this.typed = { text: "", q: "" }; // in the two search fields
  }

  get readOnly() { return !!((state.projects.find((p) => p.id === this.pid) || {}).settings || {}).read_only; }

  /** The file that is shown, or null (nothing open, or a difference is shown). */
  get file() { const f = this.open.files.get(this.open.active); return f && !f.title ? f : null; }

  base(p = "") { return `/api/projects/${this.pid}${p}`; }

  async mount() {
    const r = this.root;
    this.treeEl = h("div", { class: "tree", role: "tree", "aria-label": "Files", onkeydown: (e) => this.treeKey(e) });
    this.editorWrap = h("div", { class: "editor-wrap" });
    this.panelEl = h("div", { class: "side-panel" });
    this.usageEl = h("span", { class: "muted small" });
    const fileInput = h("input", { type: "file", hidden: true, multiple: true, onchange: () => this.uploadFiles(fileInput) });
    const zipInput = h("input", { type: "file", hidden: true, accept: ".zip,.tar,.tar.gz,.tgz", onchange: () => this.importArchive(zipInput) });
    this.filterEl = h("input", { type: "search", placeholder: "Find a file (Ctrl+P)", "aria-label": "Find a file", oninput: () => this.renderTree() });
    this.filterEl.addEventListener("keydown", (e) => { if (e.key === "Enter") { const first = this.treeEl.querySelector(".node"); if (first) first.click(); } });
    const explorer = h("aside", { class: "explorer" });
    const layout = h("div", { class: "code-layout" });
    const fold = (hidden) => {
      explorer.classList.toggle("collapsed", hidden);
      layout.classList.toggle("no-explorer", hidden);
      toggle.textContent = hidden ? "»" : "« Hide";
      toggle.title = hidden ? "Show the files" : "Hide the files";
      sessionStorage.setItem("code.explorer", hidden ? "hidden" : "");
    };
    const toggle = h("button", { class: "link explorer-toggle", onclick: () => fold(!explorer.classList.contains("collapsed")) });
    explorer.append(toggle,
        h("div", { class: "row wrap" },
          h("button", { title: "New file", onclick: () => this.newFile() }, "+ File"),
          h("button", { title: "New folder", onclick: () => this.newFolder() }, "+ Folder"),
          h("button", { title: "Upload files", onclick: () => fileInput.click() }, "Upload"), fileInput,
          h("button", { title: "Import ZIP/TAR", onclick: () => zipInput.click() }, "Import"), zipInput,
          h("button", { title: "Download workspace as ZIP", onclick: () => download(this.base("/archive/export"), `${this.pid}.zip`) }, "Export"),
          h("button", { title: "Refresh", onclick: () => { this.loadTree(); this.reloadFiles(); } }, "↻")),
        this.filterEl, this.usageEl, this.treeEl);
    this.outputTitle = h("span", { class: "muted" }, "nothing was run yet");
    this.outputEl = h("pre", { class: "console", "aria-live": "polite" });
    this.outputBox = h("div", { class: "output-panel closed" }, h("div", { class: "bar" }, h("strong", {}, "Output"), this.outputTitle, h("span", { class: "spacer" }),
      h("button", { class: "link", onclick: () => this.outputBox.classList.toggle("closed") }, "Show / hide")), this.outputEl);
    this.centerEl = h("div", { class: "editor-wrap" }, this.tabsEl = tabKeys(h("div", { class: "file-tabs", role: "tablist", "aria-label": "Open files" })), this.editorWrap, this.outputBox);
    this.editorWrap.style.flex = "1";
    layout.append(explorer, this.divider("explorer", explorer, 1), this.centerEl, this.divider("panel", this.panelEl, -1), this.panelEl);
    r.append(layout);
    fold(sessionStorage.getItem("code.explorer") === "hidden");
    this.keys = (e) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "p") { e.preventDefault(); fold(false); this.filterEl.focus(); this.filterEl.select(); }
    };
    document.addEventListener("keydown", this.keys);
    this.renderEditor();
    await this.loadTree();
    this.showBranch();
    this.reloadFiles();
    this.renderPanel();
  }

  /** A line between two parts that can be moved with the mouse or with the arrow keys. */
  divider(name, el, way) {
    const key = `code.width.${name}`, line = h("div", { class: "divider", role: "separator", tabindex: 0, "aria-orientation": "vertical", "aria-label": name === "panel" ? "Width of the panel" : "Width of the file list", title: "Drag, or use the arrow keys. Double click: standard width" });
    const most = () => Math.max(300, window.innerWidth - 500);
    const set = (w) => { const px = Math.round(Math.min(most(), Math.max(name === "panel" ? 280 : 150, w))); el.style.setProperty("--w", `${px}px`); el.classList.add("sized"); localStorage.setItem(key, String(px)); };
    const stored = Number(localStorage.getItem(key));
    if (stored) set(stored);
    line.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      line.setPointerCapture(e.pointerId);
      const from = e.clientX, was = el.getBoundingClientRect().width;
      line.onpointermove = (m) => set(was + way * (m.clientX - from));
    });
    line.addEventListener("pointerup", () => { line.onpointermove = null; });
    line.addEventListener("dblclick", () => { el.classList.remove("sized"); localStorage.removeItem(key); });
    line.addEventListener("keydown", (e) => {
      const d = { ArrowLeft: -20, ArrowRight: 20 }[e.key];
      if (d) { e.preventDefault(); set(el.getBoundingClientRect().width + way * d); }
    });
    return line;
  }

  /** Output with links to the places in files that it names. */
  linked(text) {
    const files = new Set((this.entries || []).filter((e) => e.type !== "dir").map((e) => e.path)), out = [];
    let at = 0;
    for (const m of text.matchAll(/(?:File ")?((?:\.\/|\/workspace\/)?([\w@+-][\w@+./-]*\.\w+))(?:", line |:)(\d+)/g)) {
      if (!files.has(m[2]) || out.length > 1000) continue;
      out.push(text.slice(at, m.index), h("a", { href: "#", onclick: (e) => { e.preventDefault(); this.openFile(m[2], Number(m[3])); } }, m[0]));
      at = m.index + m[0].length;
    }
    return [...out, text.slice(at)];
  }

  showOutput(title, text, running = false) {
    if (running && this.shownRun !== title) this.outputBox.classList.remove("closed");
    this.shownRun = running ? title : "";
    this.outputTitle.textContent = `${title}${running ? " (running)" : ""}`;
    if (running) this.outputEl.textContent = text; else this.outputEl.replaceChildren(...this.linked(text));
    this.outputEl.scrollTop = this.outputEl.scrollHeight;
  }

  // -- tree ---------------------------------------------------------------------------------
  async loadTree() {
    try {
      const t = await get(this.base("/files/tree"));
      this.entries = t.entries;
      this.usageEl.textContent = `${fmtBytes(t.usage.bytes)} of ${fmtBytes(t.usage.quota_bytes)}${t.more ? " · only the first 5,000 entries are shown" : ""}`;
      this.renderTree();
    } catch (e) { errorToast(e); }
  }

  renderTree() {
    const root = clear(this.treeEl);
    const children = new Map();
    for (const e of this.entries) {
      if (e.path === ".git") continue; // nothing in it can be opened; the branch stands beside the name of the project
      const parent = e.path.includes("/") ? e.path.slice(0, e.path.lastIndexOf("/")) : "";
      if (!children.has(parent)) children.set(parent, []);
      children.get(parent).push(e);
    }
    const build = (dir, depth) => {
      const items = (children.get(dir) || []).sort((a, b) => (a.type === b.type ? a.path.localeCompare(b.path) : a.type === "dir" ? -1 : 1));
      for (const e of items) {
        const name = e.path.split("/").pop();
        const isDir = e.type === "dir";
        const open = this.expanded.has(e.path);
        const chosen = Boolean(this.file && this.file.path === e.path);
        const row = h("div", { class: `node ${chosen ? "active" : ""} ${e.readonly ? "muted" : ""}`, "data-key": e.path, "aria-label": name, "aria-level": depth + 1, "aria-selected": String(chosen),
          "aria-expanded": isDir ? String(open) : null, role: "treeitem", tabindex: -1, style: `padding-left:${depth * 14 + 4}px`, title: e.path,
          onclick: () => {
            if (isDir) {
              if (open) this.expanded.delete(e.path); else this.expanded.add(e.path);
              sessionStorage.setItem(`code.expanded.${this.pid}`, JSON.stringify([...this.expanded]));
              this.renderTree();
            } else this.openFile(e.path);
          },
          oncontextmenu: (ev) => { ev.preventDefault(); if (!e.readonly) this.nodeMenu(e); } },
        isDir ? (open ? "▾ " : "▸ ") : "  ", name);
        row.addEventListener("keydown", (ev) => { if (ev.key === "Delete" && !e.readonly) this.deletePath(e.path); });
        root.append(row);
        if (isDir && open && !e.readonly) build(e.path, depth + 1);
      }
    };
    const want = this.filterEl.value.trim().toLowerCase();
    if (want) { // a flat list of files whose path contains the text, names first
      const name = (p) => p.split("/").pop().toLowerCase();
      const hits = this.entries.filter((e) => e.type !== "dir" && e.path.toLowerCase().includes(want))
        .sort((a, b) => (name(b.path).startsWith(want) - name(a.path).startsWith(want)) || (name(b.path).includes(want) - name(a.path).includes(want)) || a.path.length - b.path.length);
      for (const e of hits.slice(0, 200)) root.append(h("div", { class: "node", role: "treeitem", tabindex: -1, "data-key": e.path, "aria-selected": "false", title: e.path, onclick: () => this.openFile(e.path) }, e.path));
      if (!hits.length) root.append(h("p", { class: "muted small" }, "No file has this in its path."));
      this.treeStop();
      return;
    }
    build("", 0);
    this.treeStop();
    if (!this.entries.length) root.append(h("p", { class: "muted small" }, "Empty workspace. Create, upload or import files, or clone a repository from the Git tab."));
  }

  /** One row of the tree can be reached with the Tab key: the one that was used last, or the open file. The arrow keys do the rest. */
  treeStop(row = null) {
    const rows = [...this.treeEl.querySelectorAll(".node")];
    const to = row || rows.find((r) => r.dataset.key === this.treeAt) || rows.find((r) => r.classList.contains("active")) || rows[0];
    for (const r of rows) r.tabIndex = r === to ? 0 : -1;
    if (row) this.treeAt = row.dataset.key;
    return to;
  }

  treeKey(e) {
    const rows = [...this.treeEl.querySelectorAll(".node")], at = rows.indexOf(e.target), row = rows[at];
    if (at < 0 || e.ctrlKey || e.metaKey || e.altKey) return;
    const open = row.getAttribute("aria-expanded"), level = Number(row.getAttribute("aria-level"));
    let to = null;
    if (e.key === "Enter" || e.key === " ") { this.treeAt = row.dataset.key; row.click(); }
    else if (e.key === "ArrowDown") to = rows[at + 1];
    else if (e.key === "ArrowUp") to = rows[at - 1];
    else if (e.key === "Home") to = rows[0];
    else if (e.key === "End") to = rows.at(-1);
    else if (e.key === "ArrowRight" && open !== null) { if (open === "true") to = rows[at + 1]; else { this.treeAt = row.dataset.key; row.click(); } }
    else if (e.key === "ArrowLeft" && open === "true") { this.treeAt = row.dataset.key; row.click(); }
    else if (e.key === "ArrowLeft") to = rows.slice(0, at).reverse().find((r) => Number(r.getAttribute("aria-level")) < level);
    else return;
    e.preventDefault();
    if (to) { this.treeStop(to); to.focus(); to.scrollIntoView({ block: "nearest" }); }
  }

  async nodeMenu(e) {
    const r = await modal(e.path, h("p", { class: "muted" }, e.type === "dir" ? "Folder" : `File · ${fmtBytes(e.size)}`),
      [{ label: "Rename / move", value: "rename" }, { label: "Delete", value: "delete", class: "danger" }]);
    if (r === "rename") await this.move(e.path); else if (r === "delete") await this.deletePath(e.path);
  }

  async move(path) {
    const dst = await prompt("Rename / move", "New path", path);
    if (!dst || dst === path) return;
    try {
      await post(this.base("/files/rename"), { src: path, dst });
      for (const [key, f] of [...this.open.files]) { // open files move along, with their unsaved text
        if (f.title || (key !== path && !key.startsWith(path + "/"))) continue;
        this.open.files.delete(key);
        sessionStorage.removeItem(`unsaved:${this.pid}:${key}`);
        f.path = dst + key.slice(path.length);
        keepText(this.pid, f);
        this.open.files.set(f.path, f);
        if (this.open.active === key) this.open.active = f.path;
      }
      this.renderEditor();
      await this.loadTree();
    } catch (ex) { errorToast(ex); }
  }

  async deletePath(path) {
    const inside = this.entries.filter((e) => e.type !== "dir" && e.path.startsWith(`${path}/`)).length;
    const unsaved = [...this.open.files.values()].filter((f) => f.dirty && (f.path === path || f.path.startsWith(`${path}/`))).map((f) => f.path);
    const typed = unsaved.length ? ` What you typed in ${unsaved.slice(0, 5).join(", ")}${unsaved.length > 5 ? " and others" : ""} was not saved and cannot be brought back.` : "";
    if (!(await confirmDialog("Delete", `Delete ${path}${inside ? ` with ${inside} file${inside > 1 ? "s" : ""}` : ""}? It can be brought back under Patches.${typed}`, "Delete", true))) return;
    try {
      try { await post(this.base("/files/delete"), { path }); toast(`Deleted ${path}. Patches → Revert brings it back.`); } catch (e) {
        if (e.status !== 422) throw e;
        if (!(await confirmDialog("Delete for good?", `${path}: ${e.message}. Delete it for good?`, "Delete for good", true))) return;
        await post(this.base("/files/delete"), { path, forever: true });
      }
      for (const key of [...this.open.files.keys()]) if (key === path || key.startsWith(path + "/")) this.drop(key);
      this.renderEditor();
      await this.loadTree();
    } catch (e) { errorToast(e); }
  }

  async newFile() {
    const path = await prompt("New file", "Path (e.g. src/main.py)");
    if (!path) return;
    try { await put(this.base("/files/content"), { path, content: "", new: true }); await this.loadTree(); await this.openFile(path); } catch (e) { errorToast(e); }
  }

  async newFolder() {
    const path = await prompt("New folder", "Path");
    if (!path) return;
    try { await post(this.base("/files/mkdir"), { path }); this.expanded.add(path); await this.loadTree(); } catch (e) { errorToast(e); }
  }

  async uploadFiles(input) {
    const dir = this.file && this.file.path.includes("/") ? this.file.path.slice(0, this.file.path.lastIndexOf("/")) : "";
    for (const f of input.files) {
      const fd = new FormData();
      fd.append("file", f);
      fd.append("path", dir);
      try {
        try { await post(this.base("/files/upload"), fd); } catch (e) {
          if (e.status !== 409) throw e;
          if (!(await confirmDialog("Replace the file?", `${dir ? `${dir}/` : ""}${f.name} exists already. The file that is there now cannot be brought back, except from a commit.`, "Replace", true))) continue;
          fd.append("replace", "true");
          await post(this.base("/files/upload"), fd);
        }
      } catch (e) { errorToast(e); }
    }
    input.value = "";
    await this.loadTree();
    this.reloadFiles();
  }

  async importArchive(input) {
    const f = input.files[0];
    input.value = "";
    if (!f) return;
    const choice = await modal("Import archive", h("p", {}, `Import ${f.name} into this workspace? Unsafe entries (links, absolute paths, .git, oversized files) are skipped.`),
      [{ label: "Import, keep existing files", value: "keep", class: "primary" }, { label: "Import, overwrite existing", value: "overwrite", class: "danger" }]);
    if (!choice) return;
    const fd = new FormData();
    fd.append("file", f);
    fd.append("overwrite", choice === "overwrite" ? "true" : "false");
    try {
      const rep = await post(this.base("/archive/import"), fd);
      toast(`Imported ${rep.files} file(s); skipped ${rep.skipped_count}.`, rep.skipped_count ? "warn" : "ok");
      await this.loadTree();
      this.reloadFiles();
      if (rep.skipped_count) await modal("Not imported", h("div", {}, h("ul", { class: "small" }, ...rep.skipped.map((x) => h("li", {}, h("code", {}, x.path), ` ${x.reason}`))), rep.skipped_count > rep.skipped.length ? h("p", { class: "muted small" }, `And ${rep.skipped_count - rep.skipped.length} more.`) : ""));
    } catch (e) { errorToast(e); }
  }

  // -- editor -------------------------------------------------------------------------------
  async openFile(path, line = 0) {
    try {
      if (!this.open.files.has(path)) {
        const f = await get(this.base(`/files/content?path=${encodeURIComponent(path)}`));
        const { text, ends } = lines(f.content || "");
        this.open.files.set(path, { path: f.path, sha256: f.sha256, saved: text, text, ends, size: f.size, binary: f.binary, dirty: false, top: 0, left: 0 });
      }
      this.activate(path);
      if (line && this.editor) this.editor.goto(line);
    } catch (e) { errorToast(e); }
  }

  openDiff(title, diff) {
    this.open.files.set(`diff:${title}`, { title, diff });
    this.activate(`diff:${title}`);
  }

  activate(key) {
    this.open.active = key;
    this.renderEditor();
    if (this.entries) this.renderTree();
  }

  drop(key) {
    sessionStorage.removeItem(`unsaved:${this.pid}:${key}`);
    const keys = [...this.open.files.keys()];
    const next = keys[keys.indexOf(key) + 1] || keys[keys.indexOf(key) - 1] || "";
    this.open.files.delete(key);
    if (this.open.active === key) this.open.active = next;
  }

  async closeTab(key) {
    const f = this.open.files.get(key);
    if (f.dirty && !(await confirmDialog("Unsaved changes", `Discard the unsaved changes in ${f.path}?`, "Discard", true))) return;
    this.drop(key);
    this.renderEditor();
    this.renderTree();
  }

  /** Files may have changed on the server (an applied patch, a sandbox run, git). Text that was not saved is left alone. */
  async reloadFiles() {
    let shown = false;
    for (const [key, f] of [...this.open.files]) {
      if (f.title || f.dirty) continue;
      try {
        const now = await get(this.base(`/files/content?path=${encodeURIComponent(f.path)}`));
        if (now.sha256 === f.sha256 || f.dirty) continue;
        const { text, ends } = lines(now.content || "");
        Object.assign(f, { sha256: now.sha256, saved: text, text, ends, size: now.size, binary: now.binary, history: null });
      } catch (e) { if (e.status !== 404) continue; this.drop(key); }
      shown = true;
    }
    if (shown) this.renderEditor();
  }

  renderFileTabs() {
    clear(this.tabsEl).append(...[...this.open.files].map(([key, f]) => {
      const active = key === this.open.active;
      return h("div", { class: `file-tab ${active ? "active" : ""}` },
        h("button", { role: "tab", "data-key": key, tabindex: active ? 0 : -1, "aria-selected": String(active), title: f.title || f.path, onclick: () => this.activate(key), onauxclick: (e) => { if (e.button === 1) this.closeTab(key); } }, f.dirty ? "● " : "", f.title || f.path.split("/").pop()),
        h("button", { class: "close", title: "Close", "aria-label": `Close ${f.title || f.path}`, onclick: () => this.closeTab(key) }, "×"));
    }));
    this.tabsEl.hidden = !this.open.files.size;
  }

  renderEditor() {
    this.renderFileTabs();
    const w = clear(this.editorWrap);
    this.editor = null;
    const shown = this.open.files.get(this.open.active);
    if (!shown) {
      w.append(h("div", { class: "empty" }, h("p", {}, "Open a file from the explorer."),
        h("p", { class: "muted small" }, "Ctrl+P finds a file. In a file: Ctrl+S saves, Ctrl+F finds, Ctrl+H replaces, Ctrl+G goes to a line, Ctrl+Z and Ctrl+Y undo and repeat, Ctrl+/ comments lines. Escape, then Tab leaves the editor.")));
      return;
    }
    if (shown.title) {
      w.append(h("div", { class: "diff-tab" }, diffView(shown.diff)));
      return;
    }
    const f = this.file;
    const status = this.statusEl = h("span", { class: "muted small" }, f.binary ? "binary" : about(f));
    this.saveBtn = h("button", { class: "primary", disabled: f.binary || this.readOnly, onclick: () => this.save() }, "Save");
    const bar = h("div", { class: "editor-bar" }, h("code", { title: f.path }, f.path), this.dirtyEl = h("span", { class: "dirty" }, f.dirty ? "● unsaved" : ""), h("span", { class: "spacer" }));
    w.append(bar);
    if (f.binary) {
      bar.append(status);
      w.append(h("div", { class: "empty" }, h("p", {}, "Binary file — not editable in the browser."), h("p", { class: "muted small" }, `SHA-256 ${f.sha256}`)));
      return;
    }
    let later = 0;
    const ed = this.editor = new Editor(f, langOf(f.path), { readOnly: this.readOnly, onSave: () => this.save(), onChange: () => {
      const dirty = f.text !== f.saved;
      if (dirty !== f.dirty) { f.dirty = dirty; this.dirtyEl.textContent = dirty ? "● unsaved" : ""; this.renderFileTabs(); }
      clearTimeout(later);
      later = setTimeout(() => keepText(this.pid, f), 500);
    } });
    bar.append(ed.where, status, h("button", { class: "link", title: "Ask the assistant about the selected lines, or about the whole file", onclick: () => this.ask() }, "Ask"),
      menu("⋯", [
        { label: "Find", run: () => ed.openFind() }, { label: "Go to line", run: () => ed.askLine() },
        { label: "Compare with the saved file", run: () => this.compare(f) },
        { label: "Compare with the last commit", run: () => this.compareWithCommit(f) },
        { label: "Commits of this file", run: () => this.fileHistory(f.path) },
        { label: "Rename or move", run: () => this.move(f.path) },
        { label: "Delete", danger: true, run: () => this.deletePath(f.path) },
      ], { title: "More about this file" }), this.saveBtn);
    if (this.readOnly) w.append(h("div", { class: "info-box small" }, "This project is set to read only. Nothing in it is changed until you switch that off above."));
    w.append(ed.el);
    ed.shown();
  }

  /** The next questions to the assistant are about these lines. */
  async ask() {
    const f = this.file, lines = this.editor && this.editor.selectedLines();
    if (f.dirty) {
      if (this.readOnly || !(await confirmDialog("Save first?", "The assistant gets the file as it is saved. Save your changes now?", "Save"))) return;
      await this.save();
      if (f.dirty) return;
    }
    this.tab = "assistant";
    sessionStorage.setItem("code.tab", "assistant");
    this.about = { filename: f.path, ...(lines ? { start: lines[0], end: lines[1] } : {}) };
    this.renderPanel();
  }

  compare(f) {
    if (!f.dirty) { toast("There are no changes that are not saved."); return; }
    this.openDiff(`${f.path.split("/").pop()} (not saved)`, textDiff(f.path, f.saved, f.text));
  }

  async compareWithCommit(f) {
    try {
      const d = (await get(this.base(`/git/diff?path=${encodeURIComponent(f.path)}`))).diff;
      if (d) this.openDiff(`${f.path.split("/").pop()} (since the last commit)`, d); else toast("The saved file is the same as in the last commit, or git does not know it yet.");
    } catch (e) { errorToast(e); }
  }

  async showCommit(sha) {
    try {
      const c = await get(this.base(`/git/commits/${sha}`));
      this.openDiff(`${sha.slice(0, 8)} ${c.message.split("\n")[0].slice(0, 40)}`, `${c.message}\n${c.author}, ${fmtTime(c.time)}\n\n${c.diff}`);
      if (c.shortened) toast("This commit is very large. Only its beginning is shown.", "warn");
    } catch (e) { errorToast(e); }
  }

  commitList(log) {
    return h("ul", { class: "plain small commits" }, ...log.map((c) => h("li", {}, h("button", { class: "link", title: "Show what this commit changed", onclick: () => this.showCommit(c.sha) }, h("code", {}, c.sha.slice(0, 8)), " ", c.subject),
      h("span", { class: "muted" }, ` — ${c.author}, ${fmtTime(c.time)}`))));
  }

  async fileHistory(path) {
    try {
      const log = await get(this.base(`/git/log?limit=100&path=${encodeURIComponent(path)}`));
      const list = this.commitList(log);
      list.addEventListener("click", (e) => { if (e.target.closest("button")) list.closest(".modal").querySelector(".modal-actions button:last-child").click(); });
      await modal(`Commits of ${path}`, log.length ? list : h("p", {}, "No commit has changed this file."));
    } catch (e) { errorToast(e); }
  }

  async save(force = false, f = this.file) {
    if (!f || f.binary || this.readOnly) return;
    if (f.saving) { f.again = true; return; } // two at once would take each other for a change by somebody else
    f.saving = true;
    try { await this.store(f, force); } finally { f.saving = false; }
    if (f.again) { f.again = false; if (f.dirty && this.open.files.get(f.path) === f) await this.save(false, f); }
  }

  async store(f, force) {
    const content = f.text;
    try {
      const r = await put(this.base("/files/content"), { path: f.path, content: asStored(f, content), expected_sha256: force ? null : f.sha256 });
      if (f.ends === "mixed") f.ends = "\n";
      Object.assign(f, { sha256: r.sha256, saved: content, size: r.size, dirty: f.text !== content }); // typed on while it was being saved
      keepText(this.pid, f);
      this.renderFileTabs();
      if (this.file === f) {
        this.dirtyEl.textContent = f.dirty ? "● unsaved" : "";
        this.statusEl.textContent = about(f);
      }
      toast("Saved", "ok", 1500);
      this.loadTree();
      this.showBranch();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const now = await get(this.base(`/files/content?path=${encodeURIComponent(f.path)}`)).catch(() => null);
        const choice = await modal("File changed on the server", h("div", {}, h("p", {}, now ? "This file changed since you opened it (another tab, an applied patch or a sandbox run). This is what your text would change in it now:" : "This file is no longer there. Saving creates it again."),
          now && !now.binary ? diffView(textDiff(f.path, lines(now.content).text, content)) : null),
        [{ label: "Save mine over it", value: "overwrite", class: "danger" }, { label: "Take the other one (discard mine)", value: "reload" }]);
        if (choice === "overwrite") return this.store(f, true);
        if (choice === "reload") { this.drop(f.path); return this.openFile(f.path); }
      } else errorToast(e);
    }
  }

  // -- side panel ---------------------------------------------------------------------------
  renderPanel(given) {
    if (this.runPanel) this.runPanel.stop();
    this.runPanel = null;
    const p = clear(this.panelEl);
    const tabs = [["agent", "Agent"], ["assistant", "Assistant"], ["patches", "Patches"], ["run", "Run"], ["git", "Git"], ["search", "Search"]];
    p.append(tabKeys(h("div", { class: "tabs", role: "tablist", "aria-label": "Tools" }, ...tabs.map(([k, label]) =>
      h("button", { role: "tab", class: this.tab === k ? "active" : "", tabindex: this.tab === k ? 0 : -1, "aria-selected": String(this.tab === k), onclick: () => {
        this.tab = k; sessionStorage.setItem("code.tab", k); this.renderPanel();
      } }, label)))));
    const body = h("div", { class: "tab-body", role: "tabpanel", "aria-label": Object.fromEntries(tabs)[this.tab] || "Tools" });
    p.append(body);
    const fn = { agent: this.tabAgent, assistant: this.tabAssistant, patches: this.tabPatches, run: this.tabRun, git: this.tabGit, search: this.tabSearch }[this.tab] || this.tabAssistant;
    fn.call(this, body, given).catch(errorToast);
  }

  /** Runs of this project next to the editor: the same view as under "Agent", with differences in the middle. */
  async tabAgent(body) {
    const runs = await get(`/api/agent/runs?project_id=${this.pid}`);
    if (!body.isConnected) return;
    const known = sessionStorage.getItem(`code.run.${this.pid}`);
    const id = known === "new" ? "" : (runs.find((r) => r.id === known) || runs.find((r) => r.group !== "finished") || runs[0] || {}).id || "";
    const sel = select([{ value: "", label: "— new run —" }, ...runs.map((r) => ({ value: r.id, label: `${r.title} (${r.state.toLowerCase().replaceAll("_", " ")})` }))], id, { "aria-label": "Run" });
    const show = (value) => { sessionStorage.setItem(`code.run.${this.pid}`, value || "new"); this.renderPanel(); };
    sel.addEventListener("change", () => show(sel.value));
    const holder = h("div");
    body.append(h("div", { class: "row" }, sel, id ? h("a", { href: `#/agent/run/${id}`, class: "small" }, "Large view") : null), holder);
    if (!id) {
      await newRunForm(holder, { projectId: this.pid, files: this.file ? [this.file.path] : [], onCreated: (run) => show(run.id) });
      return;
    }
    this.runPanel = new RunPanel(holder, id, { compact: true, showDiff: (t, d) => this.openDiff(t, d), showOutput: (...x) => this.showOutput(...x), onGone: () => show("new"),
      onChange: async (run) => {
        if (run.state === "COMPLETED") { await this.loadTree(); await this.reloadFiles(); }
        const opt = [...sel.options].find((o) => o.value === run.id);
        if (opt) opt.textContent = `${run.title} (${run.state.toLowerCase().replaceAll("_", " ")})`;
      } });
    await this.runPanel.load();
  }

  async tabAssistant(body) {
    if (this.chat) this.chat.destroy();
    const convs = await get(`/api/conversations?project_id=${this.pid}&mode=code`);
    if (!body.isConnected) return; // drawn again meanwhile: a second assistant that nobody sees would take what is chosen here
    const sel = select([{ value: "", label: "— new session —" }, ...convs.map((c) => ({ value: c.id, label: `${c.title} (${fmtTime(c.updated_at)})` }))],
      sessionStorage.getItem(`code.conv.${this.pid}`) || (convs[0] && convs[0].id) || "", { "aria-label": "Session with the assistant" });
    const holder = h("div", { class: "assistant-pane" });
    body.append(h("div", { class: "row" }, sel), holder);
    this.chat = new ChatPanel(holder, { mode: "code", projectId: this.pid, compact: true, onOpenFile: (a) => this.openFile(a.filename, a.start || 1),
      onPatchFromMessage: async (m) => {
        try {
          const patchRec = await post(this.base(`/patches/from-message/${m.id}`));
          toast("Patch proposed. Review the diff before approving.", "ok");
          this.tab = "patches";
          this.selectedPatch = patchRec.id;
          this.renderPanel();
        } catch (e) { errorToast(e); }
      } });
    sel.addEventListener("change", async () => {
      sessionStorage.setItem(`code.conv.${this.pid}`, sel.value);
      if (sel.value) await this.chat.open(sel.value); else await this.chat.newConversation();
    });
    if (sel.value) await this.chat.open(sel.value); else if (this.about) await this.chat.newConversation(); else this.chat.render();
    if (this.about && this.chat.conv && this.chat.input) { this.chat.about(this.about); this.about = null; }
  }

  async tabPatches(body) {
    const list = await get(this.base("/patches"));
    const detail = h("div", { class: "patch-detail" });
    const ul = h("ul", { class: "plain" });
    for (const p of list) {
      ul.append(h("li", { class: this.selectedPatch === p.id ? "active" : "" },
        h("a", { href: "#", onclick: (e) => { e.preventDefault(); this.selectedPatch = p.id; this.renderPanel(); } }, p.title),
        " ", statusBadge(p.status), h("div", { class: "muted small" }, `${p.files.length} file(s) · ${p.origin} · ${fmtTime(p.created_at)}`)));
    }
    body.append(h("p", { class: "muted small" }, "Proposed changes are never written until you approve them. Approval checks that files have not changed since the proposal."),
      list.length ? ul : h("p", { class: "muted" }, "No patches yet. Ask the assistant for a change and use “Propose patch”."), detail);
    if (this.selectedPatch) await this.showPatch(detail, this.selectedPatch);
  }

  async showPatch(box, id) {
    let p;
    try { p = await get(this.base(`/patches/${id}`)); } catch (e) { errorToast(e); return; }
    clear(box);
    box.append(h("h3", {}, p.title, " ", statusBadge(p.status)));
    if (p.description) box.append(h("p", { class: "muted" }, p.description));
    if (p.error) box.append(h("p", { class: "error" }, p.error));
    if (p.stale_files && p.stale_files.length) box.append(h("p", { class: "warn-box" }, `Stale: ${p.stale_files.join(", ")} changed since this patch was generated. It cannot be applied.`));
    const several = p.status === "proposed" && p.files.length > 1, ticks = new Map();
    const count = () => { const n = several ? [...ticks.values()].filter((t) => t.checked).length : p.files.length; if (several) go.textContent = n === p.files.length ? "Approve & apply" : `Approve & apply ${n} of ${p.files.length}`; go.disabled = !n || !!(p.stale_files && p.stale_files.length) || this.readOnly; };
    box.append(h("ul", { class: "plain small" }, ...p.files.map((f) => {
      const tick = several ? h("input", { type: "checkbox", checked: true, "aria-label": `Take ${f.path}`, onchange: () => count() }) : null;
      if (tick) ticks.set(f.path, tick);
      return h("li", {}, tick, " ", badge(f.op), " ", h("code", {}, f.path));
    })), several ? h("p", { class: "muted small" }, "Files that you do not take stay as a proposal of their own.") : "");
    const actions = h("div", { class: "row wrap" });
    const go = h("button", { class: "primary", onclick: async () => {
      const take = several ? [...ticks].filter(([, t]) => t.checked).map(([path]) => path) : p.files.map((f) => f.path);
      const unsaved = take.filter((path) => (this.open.files.get(path) || {}).dirty);
      if (!(await confirmDialog("Apply patch", `Write ${take.length} file change(s) to the workspace? A backup is kept so it can be reverted.${unsaved.length ? ` You have text in ${unsaved.join(", ")} that is not saved: it stays in the editor, and saving it will ask you.` : ""}`, "Apply"))) return;
      try {
        if (take.length < p.files.length) await post(this.base(`/patches/${id}/split`), { paths: take });
        await post(this.base(`/patches/${id}/decision`), { approve: true });
        toast("Patch applied", "ok");
        await this.loadTree();
        this.reloadFiles();
        this.showBranch();
      } catch (e) {
        errorToast(e);
        if (e.outcome === "partial") { await this.loadTree(); this.reloadFiles(); } // some files are changed all the same
      }
      this.renderPanel();
    } }, "Approve & apply");
    count();
    if (p.status === "proposed") {
      actions.append(go,
        h("button", { class: "danger", onclick: async () => {
          try { await post(this.base(`/patches/${id}/decision`), { approve: false }); this.renderPanel(); } catch (e) { errorToast(e); }
        } }, "Reject"));
    }
    if (p.status === "applied") {
      actions.append(h("button", { onclick: async () => {
        if (!(await confirmDialog("Revert patch", "Restore the files as they were before this patch?", "Revert"))) return;
        try { await post(this.base(`/patches/${id}/revert`)); toast("Reverted", "ok"); await this.loadTree(); this.reloadFiles(); this.renderPanel(); } catch (e) { errorToast(e); if (e.outcome === "partial") { await this.loadTree(); this.reloadFiles(); this.renderPanel(); } }
      } }, "Revert"));
    }
    if (p.status === "applying" && p.error) { // interrupted, and not all files could be put back
      actions.append(h("button", { class: "primary", title: "The server tries this by itself every few seconds. Files that were changed since are not touched.", onclick: async () => {
        try { const done = await post(this.base(`/patches/${id}/finish`)); toast(`Patch: ${done.error || done.status}`, "info", 8000); } catch (e) { errorToast(e); }
        await this.loadTree(); this.reloadFiles(); this.renderPanel();
      } }, "Put the files back"));
    }
    actions.append(h("button", { title: "Several models look at this change without seeing each other. Nothing is sent before you confirm it.", onclick: () => {
      sessionStorage.setItem("review.start", JSON.stringify({ project: this.pid, patch: id, title: `Patch: ${p.title}`.slice(0, 200) }));
      location.hash = "#/reviews/new";
    } }, "Review by several models…"));
    box.append(actions, diffView(p.diff_text));
  }

  async tabRun(body) {
    const info = await get(this.base("/executions"));
    if (!info.enabled) {
      body.append(h("div", { class: "info-box" }, h("p", {}, "Code execution is disabled on this server."),
        h("p", { class: "small" }, "An administrator can enable the isolated sandbox (sandbox.backend = \"broker\"). See docs/SECURITY_MODEL.md. Containers reduce risk but are not a perfect security boundary.")));
    }
    const cmd = h("input", { placeholder: "e.g. python -m pytest -q", "aria-label": "Command", disabled: !info.enabled });
    const run = async () => {
      if (!cmd.value.trim()) return;
      try {
        const ex = await post(this.base("/executions"), { command: cmd.value });
        this.watchExecution(ex.id, cmd.value);
        this.renderRunList(listEl, info.enabled);
      } catch (e) { errorToast(e); }
    };
    cmd.addEventListener("keydown", (e) => { if (e.key === "Enter") run(); });
    const listEl = h("div");
    body.append(h("div", { class: "row" }, cmd, h("button", { class: "primary", disabled: !info.enabled, onclick: run }, "Run")),
      h("p", { class: "muted small" }, `Runs in an isolated container: no network, limited CPU/memory/time, workspace mounted, .git read-only. The output appears below the editor.`),
      listEl);
    this.renderRunList(listEl, info.enabled, info.items);
  }

  async renderRunList(el, enabled, items) {
    items = items || (await get(this.base("/executions"))).items;
    clear(el).append(h("h4", {}, "History"));
    for (const x of items) {
      const row = h("div", { class: "exec-row", dataset: { row: x.id } }, statusBadge(x.status), " ", h("code", {}, x.command.display || ""),
        x.exit_code !== null && x.exit_code !== undefined ? h("span", { class: "muted small" }, ` exit ${x.exit_code}`) : null,
        h("span", { class: "muted small" }, ` · ${x.origin} · ${fmtTime(x.created_at)}`));
      if (x.status === "pending_approval") {
        row.append(h("span", { class: "warn small" }, " Requested by a model — review before running. "),
          h("button", { class: "primary", onclick: async () => {
            if (!(await confirmDialog("Run model-requested command", `Run "${x.command.display}" in the sandbox?`, "Run"))) return;
            await post(this.base(`/executions/${x.id}/decision`), { approve: true }).catch(errorToast);
            this.renderRunList(el, enabled);
          } }, "Approve"),
          h("button", { onclick: async () => { await post(this.base(`/executions/${x.id}/decision`), { approve: false }).catch(errorToast); this.renderRunList(el, enabled); } }, "Reject"));
      }
      if (["running", "queued"].includes(x.status)) {
        row.append(h("button", { class: "link danger", onclick: async () => { await post(this.base(`/executions/${x.id}/cancel`)).catch(errorToast); } }, "Stop"));
      }
      row.append(h("button", { class: "link", onclick: async () => {
        const d = await get(this.base(`/executions/${x.id}`));
        modal(d.command.display, h("pre", { class: "console" }, d.output || "(no output)", d.output_truncated ? "\n[output truncated]" : "", d.error ? `\n[${d.error}]` : ""));
      } }, "Output"));
      el.append(row);
    }
  }

  async watchExecution(id, title) {
    if (this.execAbort) this.execAbort.abort();
    this.execAbort = new AbortController();
    let text = "";
    this.showOutput(title, "", true);
    try {
      const resp = await api("GET", this.base(`/executions/${id}/stream`), undefined, { raw: true, signal: this.execAbort.signal });
      await readSSE(resp, (ev) => {
        if (ev.type === "output") text += ev.data;
        else if (ev.type === "end") text += `\n[${ev.status}${ev.exit_code !== null && ev.exit_code !== undefined ? ", exit " + ev.exit_code : ""}${ev.truncated ? ", output truncated" : ""}]\n`;
        this.showOutput(title, text, ev.type !== "end");
      }, this.execAbort.signal);
    } catch (e) { if (e.name !== "AbortError") errorToast(e); }
    await this.loadTree();
    this.reloadFiles();
  }

  async tabGit(body) {
    let st = null;
    try { st = await get(this.base("/git/status")); } catch (e) {
      if (e.status === 404) {
        const url = h("input", { placeholder: "https://github.com/owner/repo.git", "aria-label": "Repository URL" });
        body.append(h("p", {}, "This workspace is not a git repository."),
          h("button", { onclick: async () => { try { await post(this.base("/git/init")); this.renderPanel(); } catch (ex) { errorToast(ex); } } }, "Initialize repository"),
          h("h4", {}, "Clone (empty workspace only)"), h("div", { class: "row" }, url,
            h("button", { onclick: async () => {
              try { await post(this.base("/git/clone"), { url: url.value }); toast("Cloned", "ok"); await this.loadTree(); this.renderPanel(); } catch (ex) { errorToast(ex); }
            } }, "Clone")),
          h("p", { class: "muted small" }, "Only HTTPS remotes on allow-listed hosts. Cloned repositories are treated as untrusted: hooks and dangerous configuration are removed."));
        return;
      }
      if (e.status === 409) {
        body.append(h("p", { class: "warn-box" }, e.message),
          h("button", { class: "danger", onclick: async () => {
            if (!(await confirmDialog("Sanitize repository", "Reset .git/config to a minimal safe configuration and remove hooks?", "Sanitize", true))) return;
            try { await post(this.base("/git/sanitize")); this.renderPanel(); } catch (ex) { errorToast(ex); }
          } }, "Sanitize repository"));
        return;
      }
      throw e;
    }
    const ticks = new Map();
    const files = h("ul", { class: "plain small" }, ...st.files.map((f) => {
      const tick = h("input", { type: "checkbox", checked: !f.unusable, disabled: !!f.unusable, "aria-label": `Commit ${f.path}` });
      ticks.set(f.path, tick);
      return h("li", {}, tick, " ", h("code", { title: "What git says about it" }, f.xy), " ", h("button", { class: "link", title: "Open", onclick: () => (f.path.endsWith("/") ? null : this.openFile(f.path)) }, f.path),
        f.unusable ? h("span", { class: "warn small" }, ` cannot be committed here (${f.unusable}). Rename the file, or commit it with git on the server.`) : null);
    }), st.more ? h("li", { class: "warn" }, `${st.more} more changed file(s) are not listed and do not belong to this commit. Commit these first, then the next ones appear.`) : "");
    const msg = h("textarea", { rows: 3, placeholder: "Commit message" });
    const diffBox = h("div");
    const branches = await get(this.base("/git/branches")).catch(() => []);
    const brSel = select(branches.map((b) => ({ value: b.name, label: b.name + (b.current ? " (current)" : "") })), st.branch, { "aria-label": "Branch" });
    body.append(
      h("p", {}, "Branch ", h("strong", {}, st.branch || "(detached)"), st.upstream ? ` → ${st.upstream} (+${st.ahead}/−${st.behind})` : "", " ", st.clean ? badge("clean", "ok") : badge(`${st.files.length} changed`, "warn")),
      files,
      h("div", { class: "row wrap" },
        h("button", { onclick: async () => { clear(diffBox).append(diffView((await get(this.base("/git/diff"))).diff || "(no unstaged changes)")); } }, "Show diff"),
        h("button", { onclick: async () => {
          const name = await prompt("New branch", "Branch name");
          if (!name) return;
          try { await post(this.base("/git/branches"), { name, checkout: true }); this.renderPanel(); } catch (e) { errorToast(e); }
        } }, "New branch"),
        brSel, h("button", { onclick: async () => { try { await post(this.base("/git/checkout"), { name: brSel.value }); await this.loadTree(); this.reloadFiles(); this.renderPanel(); } catch (e) { errorToast(e); } } }, "Checkout")),
      h("h4", {}, "Commit the ticked files"), msg,
      h("div", { class: "row" },
        h("button", { class: "primary", onclick: async () => {
          if (!msg.value.trim()) return toast("Enter a commit message", "warn");
          const take = [...ticks].filter(([, t]) => t.checked).map(([path]) => path);
          if (!take.length) return toast("Tick the files that belong to the commit", "warn");
          try { await post(this.base("/git/commit"), { message: msg.value, paths: take }); toast("Committed", "ok"); this.showBranch(); this.renderPanel(); } catch (e) { errorToast(e); }
        } }, "Commit"),
        h("button", { disabled: !state.user.may_push, title: state.user.may_push ? "" : "Pushing uses the credential of this server, which belongs to its owner. An administrator can allow it for your account.", onclick: async () => {
          const ok = await confirmDialog("Push branch", `Push "${st.branch}" to origin? Protected branches (e.g. main) are refused; nothing is merged.`, "Push");
          if (!ok) return;
          try { await post(this.base("/git/push"), { branch: st.branch, confirm: true }); toast("Pushed", "ok"); } catch (e) { errorToast(e); }
        } }, "Push…"),
        h("button", { onclick: async () => {
          const baseBr = await prompt("Pull request draft", "Base branch", "main");
          if (!baseBr) return;
          try {
            const d = await get(this.base(`/git/pr-draft?base=${encodeURIComponent(baseBr)}&head=${encodeURIComponent(st.branch)}`));
            modal("Pull request draft (not submitted)", h("div", {}, h("h3", {}, d.title), h("pre", { class: "console" }, d.body)));
          } catch (e) { errorToast(e); }
        } }, "PR draft")),
      state.user.may_push ? "" : h("p", { class: "muted small" }, "You can commit here. Pushing uses the credential of this server, which belongs to its owner: an administrator can allow it for your account."),
      diffBox);
    const holder = h("div"), more = async (n) => {
      const log = await get(this.base(`/git/log?limit=${n}`)).catch(() => []);
      clear(holder).append(this.commitList(log), log.length === n && n < 500 ? h("button", { class: "link", onclick: () => more(n * 5) }, "Older commits") : "");
    };
    body.append(h("h4", {}, "History"), holder);
    await more(20);
    this.showBranch(st);
  }

  async tabSearch(body, given) {
    const st = given || await indexStatus(this.pid);
    if (!body.isConnected) return; // drawn again meanwhile: this one must not take the results of the next search
    const text = h("input", { type: "search", placeholder: "Exact text in all files", "aria-label": "Text in files" });
    const hits = h("div");
    const find = async () => {
      if (!text.value) { text.focus(); return; }
      try {
        const r = await get(this.base(`/find?q=${encodeURIComponent(text.value)}`));
        clear(hits).append(h("p", { class: "muted small" }, r.hits.length ? `${r.hits.length}${r.more ? " or more" : ""} line(s)` : "Not found."),
          ...r.hits.map((x) => h("div", { class: "hit" }, h("a", { href: "#", onclick: (e) => { e.preventDefault(); this.openFile(x.path, x.line); } }, `${x.path}:${x.line}`), " ", h("code", {}, x.text))));
      } catch (e) { errorToast(e); }
    };
    text.addEventListener("keydown", (e) => { if (e.key === "Enter") find(); });
    body.append(h("h4", {}, "Find text"), h("div", { class: "row" }, text, h("button", { onclick: find }, "Find")), hits, h("h4", {}, "Search the index"));
    const q = h("input", { type: "search", placeholder: "Search code and documents", "aria-label": "Search" });
    const mode = select([{ value: "hybrid", label: "hybrid" }, { value: "keyword", label: "keyword" }, { value: "vector", label: "vector" }], "hybrid", { "aria-label": "Way of searching" });
    // An index that is ready draws this part again. What was typed meanwhile stays.
    text.value = this.typed.text; q.value = this.typed.q; mode.value = this.typed.mode || "hybrid";
    mode.addEventListener("change", () => { this.typed.mode = mode.value; });
    text.addEventListener("input", () => { this.typed.text = text.value; });
    q.addEventListener("input", () => { this.typed.q = q.value; });
    const results = h("div");
    const show = this.showFound = (r, old) => { // the field of the latest drawing, also if this part was drawn again during the search
      clear(results);
      if (old) results.append(h("p", { class: "muted small" }, "Found before this page was brought up to date. ", h("button", { class: "link", onclick: () => doSearch() }, "Search again")));
      else if (mode.value !== "keyword" && r.info.vector_skipped) results.append(h("p", { class: "warn-box small wrap-any" }, `Searched by keywords only: ${r.info.vector_skipped}.`));
      if (r.info.pending_documents) results.append(h("p", { class: "warn-box small" }, `${r.info.pending_documents} new or changed file${r.info.pending_documents === 1 ? " is" : "s are"} not in the index yet, so what is in ${r.info.pending_documents === 1 ? "it" : "them"} is not found. "Update index" reads ${r.info.pending_documents === 1 ? "it" : "them"}.`));
      if (!r.results.length) results.append(h("p", { class: "muted" }, "No results."));
      for (const x of r.results) {
        results.append(h("div", { class: "source" },
          h("a", { href: "#", onclick: (e) => { e.preventDefault(); if (x.path && !x.path.startsWith("upload:")) this.openFile(x.path, x.start_line); } }, h("code", {}, x.path)),
          h("span", { class: "muted small" }, x.start_line ? ` lines ${x.start_line}-${x.end_line}` : "", x.symbol ? ` · ${x.symbol}` : ""),
          h("pre", { class: "snippet" }, x.text.slice(0, 600))));
      }
    };
    const doSearch = async () => {
      if (!q.value.trim()) { q.focus(); return; }
      this.typed.before = false;
      try {
        const r = await post(`/api/projects/${this.pid}/search`, { query: q.value, mode: mode.value });
        this.typed.found = r;
        this.showFound(r, this.typed.before); // looked up only now: this part may have been drawn again during the search
      } catch (e) { errorToast(e); }
    };
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") doSearch(); });
    // Not asked again by itself: the question may go to an embedding model elsewhere, and nobody has sent it a second time.
    if (this.typed.found) show(this.typed.found, this.typed.before);
    // Without options that are asked for, only what is shown is brought up to date.
    // The state is fetched first and the part drawn in one go: with an empty part in between, a key pressed in that moment was lost.
    const update = async (options) => {
      try {
        if (options !== null) await updateIndex(this.pid, options);
        this.typed.before = true; // what was found until now; a search from here on sees the new index
        const now = await indexStatus(this.pid);
        if (this.tab === "search") this.renderPanel(now);
      } catch (e) { errorToast(e); }
    };
    const again = (st.embedding || {}).outside ? " The text of the whole project is sent to the embedding model again." : "";
    body.append(...h("div", {}, indexState(st, update, this.pid),
      st.outdated_documents ? h("p", { class: "warn-box small" }, `${st.outdated_documents} documents were indexed by an older version or with other settings. Search still works; "Update index" rebuilds them.`) : null,
      st.error ? h("p", { class: "error" }, st.error) : null,
      h("div", { class: "row" },
        h("button", { class: "primary", onclick: () => update() }, "Update index"),
        h("button", { onclick: async () => { if (await confirmDialog("Rebuild index", `Read, divide and embed all documents again?${again}`, "Rebuild")) update({ force: true }); } }, "Rebuild")),
      h("div", { class: "row" }, q, mode, h("button", { onclick: doSearch }, "Search")), results).childNodes);
  }

  /** Branch and number of changed files, next to the name of the project. */
  async showBranch(st = null) {
    if (!this.branchEl) return;
    if (!st && !(this.entries || []).some((e) => e.path === ".git")) { clear(this.branchEl); return; }
    try { st = st || await get(this.base("/git/status")); } catch { clear(this.branchEl); return; }
    clear(this.branchEl).append(h("button", { class: "link", title: "Open the Git tab", onclick: () => { this.tab = "git"; sessionStorage.setItem("code.tab", "git"); this.renderPanel(); } },
      `⎇ ${st.branch || "(detached)"}${st.clean ? "" : ` · ${st.files.length} changed`}`));
  }

  async setReadOnly(on) {
    try {
      await change(`/api/projects/${this.pid}`, { settings: { read_only: on } });
      await refreshProjects();
      toast(on ? "Nothing in this project is changed now: not by you, not by a patch, not by a command or an agent run." : "The project can be changed again.", "ok");
      this.renderEditor();
      this.renderPanel();
    } catch (e) { errorToast(e); }
  }

  destroy() {
    if (this.chat) this.chat.destroy();
    if (this.execAbort) this.execAbort.abort();
    if (this.runPanel) this.runPanel.stop();
    document.removeEventListener("keydown", this.keys);
  }
}

export async function mount(view) {
  const current = drawing(view);
  await Promise.all([refreshProviders(), refreshProjects()]);
  if (!current()) return;
  const stored = sessionStorage.getItem("code.project");
  const samples = state.projects.filter((p) => (p.settings || {}).sample);
  const sample = async (ev) => {
    ev.currentTarget.disabled = true;
    try {
      if (samples.length) { // one is enough; whoever wants a fresh one deletes it first
        if (sel.value !== samples[0].id) { sessionStorage.setItem("code.project", samples[0].id); await mount(clear(view)); }
        await sampleAgain();
        ev.target.disabled = false;
        return;
      }
      const p = await createSample();
      sessionStorage.setItem("code.project", p.id);
      await mount(clear(view));
      await showSample(p);
    } catch (e) { errorToast(e); if (view.isConnected) await mount(clear(view)); }
  };
  const pid = (state.projects.find((p) => p.id === stored) || state.projects[0] || {}).id;
  const sel = select(state.projects.map((p) => ({ value: p.id, label: p.name })), pid, { "aria-label": "Project" });
  const top = h("div", { class: "toolbar" }, h("strong", {}, "Project "), sel,
    h("button", { class: "link", onclick: async () => {
      const name = await prompt("New project", "Project name");
      if (!name) return;
      try { const p = await post("/api/projects", { name }); sessionStorage.setItem("code.project", p.id); await mount(clear(view)); } catch (e) { errorToast(e); }
    } }, "New project"),
    h("button", { class: "link", title: "An invented project for trying everything out, and what you can ask it", onclick: sample }, "Sample project"),
    pid ? h("button", { class: "link", title: "Name, class of the data, which provider is asked, test command", onclick: async () => { if (await projectSettings(pid)) await mount(clear(view)); } }, "Settings") : null,
    pid ? h("button", { class: "link danger", onclick: async () => {
      const p = state.projects.find((x) => x.id === sel.value);
      if (!(await confirmDialog("Delete project", `Delete project "${p.name}", its workspace, documents and conversations? This cannot be undone.`, "Delete project", true))) return;
      try { deleted(await del(`/api/projects/${p.id}`), `“${p.name}” was deleted`); sessionStorage.removeItem("code.project"); await mount(clear(view)); } catch (e) { errorToast(e); }
    } }, "Delete project") : null);
  const branch = h("span", { class: "branch" }), lock = h("input", { type: "checkbox", checked: !!((state.projects.find((p) => p.id === pid) || {}).settings || {}).read_only });
  lock.addEventListener("change", () => ctx && ctx.setReadOnly(lock.checked));
  if (pid) sel.after(branch);
  if (pid) top.append(h("span", { class: "spacer" }), h("label", { class: "inline small", title: "Protects the files of this project from every change until you switch it off" }, lock, " Read only"));
  view.append(top);
  if (!pid) {
    view.append(h("div", { class: "empty" }, h("p", {}, "Create a project to start, or take the sample project to try everything out first."),
      h("button", { class: "primary", onclick: sample }, "Create the sample project")));
    return;
  }
  sel.addEventListener("change", () => { sessionStorage.setItem("code.project", sel.value); mount(clear(view)); });
  const area = h("div", { class: "code-area" });
  view.append(area);
  if (ctx) ctx.destroy();
  ctx = new CodeView(area, pid);
  ctx.branchEl = branch;
  await ctx.mount();
  const wanted = sessionStorage.getItem("code.open"); // another page sent the user here for this file
  sessionStorage.removeItem("code.open");
  if (wanted && ctx) await ctx.openFile(wanted);
}

export function unmount() { if (ctx) ctx.destroy(); ctx = null; }

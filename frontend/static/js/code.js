// Coding workspace: file tree, editor with several open files, agent, assistant, patches, sandboxed runs, git and search.
import { RunPanel, newRunForm } from "./agent.js";
import { ApiError, del, download, get, post, put, readSSE, api } from "./api.js";
import { refreshProjects, refreshProviders, state } from "./app.js";
import { ChatPanel } from "./chat.js";
import { diffView } from "./diff.js";
import { highlightInto } from "./highlight.js";
import { createSample, indexState, indexStatus, sampleAgain, showSample, updateIndex } from "./indexing.js";
import { badge, clear, confirmDialog, drawing, errorToast, fmtBytes, fmtTime, h, modal, prompt, select, statusBadge, toast } from "./ui.js";

let ctx = null;

const LANG_BY_EXT = { py: "python", js: "js", mjs: "js", ts: "ts", tsx: "ts", jsx: "js", go: "go", rs: "rust",
  java: "java", c: "c", h: "c", cpp: "c", hpp: "c", sh: "bash", sql: "sql", json: "json",
  yml: "yaml", yaml: "yaml", toml: "toml", ini: "toml", cfg: "toml" };

function langOf(path) { return LANG_BY_EXT[(path.split(".").pop() || "").toLowerCase()] || ""; }

// Open files of every project in this browser tab, with unsaved text: they are still there after a visit to another view.
const OPEN = new Map();
function openFiles(pid) {
  if (!OPEN.has(pid)) OPEN.set(pid, { files: new Map(), active: "" });
  return OPEN.get(pid);
}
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
  }

  /** The file that is shown, or null (nothing open, or a difference is shown). */
  get file() { const f = this.open.files.get(this.open.active); return f && !f.title ? f : null; }

  base(p = "") { return `/api/projects/${this.pid}${p}`; }

  async mount() {
    const r = this.root;
    this.treeEl = h("div", { class: "tree", role: "tree" });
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
    this.centerEl = h("div", { class: "editor-wrap" }, this.tabsEl = h("div", { class: "file-tabs", role: "tablist", "aria-label": "Open files" }), this.editorWrap, this.outputBox);
    this.editorWrap.style.flex = "1";
    layout.append(explorer, this.centerEl, this.panelEl);
    r.append(layout);
    fold(sessionStorage.getItem("code.explorer") === "hidden");
    this.keys = (e) => {
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "p") { e.preventDefault(); fold(false); this.filterEl.focus(); this.filterEl.select(); }
    };
    document.addEventListener("keydown", this.keys);
    this.renderEditor();
    await this.loadTree();
    this.reloadFiles();
    this.renderPanel();
  }

  showOutput(title, text, running = false) {
    if (running && this.shownRun !== title) this.outputBox.classList.remove("closed");
    this.shownRun = running ? title : "";
    this.outputTitle.textContent = `${title}${running ? " (running)" : ""}`;
    this.outputEl.textContent = text;
    this.outputEl.scrollTop = this.outputEl.scrollHeight;
  }

  // -- tree ---------------------------------------------------------------------------------
  async loadTree() {
    try {
      const t = await get(this.base("/files/tree"));
      this.entries = t.entries;
      this.usageEl.textContent = `${fmtBytes(t.usage.bytes)} of ${fmtBytes(t.usage.quota_bytes)}`;
      this.renderTree();
    } catch (e) { errorToast(e); }
  }

  renderTree() {
    const root = clear(this.treeEl);
    const children = new Map();
    for (const e of this.entries) {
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
        const row = h("div", { class: `node ${this.file && this.file.path === e.path ? "active" : ""} ${e.readonly ? "muted" : ""}`,
          role: "treeitem", tabindex: 0, style: `padding-left:${depth * 14 + 4}px`, title: e.path,
          onclick: () => {
            if (isDir) {
              if (open) this.expanded.delete(e.path); else this.expanded.add(e.path);
              sessionStorage.setItem(`code.expanded.${this.pid}`, JSON.stringify([...this.expanded]));
              this.renderTree();
            } else this.openFile(e.path);
          },
          oncontextmenu: (ev) => { ev.preventDefault(); if (!e.readonly) this.nodeMenu(e); } },
        isDir ? (open ? "▾ " : "▸ ") : "  ", name);
        row.addEventListener("keydown", (ev) => { if (ev.key === "Enter") row.click(); if (ev.key === "Delete" && !e.readonly) this.deletePath(e.path); });
        root.append(row);
        if (isDir && open && !e.readonly) build(e.path, depth + 1);
      }
    };
    const want = this.filterEl.value.trim().toLowerCase();
    if (want) { // a flat list of files whose path contains the text, names first
      const name = (p) => p.split("/").pop().toLowerCase();
      const hits = this.entries.filter((e) => e.type !== "dir" && e.path.toLowerCase().includes(want))
        .sort((a, b) => (name(b.path).startsWith(want) - name(a.path).startsWith(want)) || (name(b.path).includes(want) - name(a.path).includes(want)) || a.path.length - b.path.length);
      for (const e of hits.slice(0, 200)) root.append(h("div", { class: "node", role: "treeitem", tabindex: 0, title: e.path, onclick: () => this.openFile(e.path), onkeydown: (ev) => { if (ev.key === "Enter") this.openFile(e.path); } }, e.path));
      if (!hits.length) root.append(h("p", { class: "muted small" }, "No file has this in its path."));
      return;
    }
    build("", 0);
    if (!this.entries.length) root.append(h("p", { class: "muted small" }, "Empty workspace. Create, upload or import files, or clone a repository from the Git tab."));
  }

  async nodeMenu(e) {
    const r = await modal(e.path, h("p", { class: "muted" }, e.type === "dir" ? "Folder" : `File · ${fmtBytes(e.size)}`),
      [{ label: "Rename / move", value: "rename" }, { label: "Delete", value: "delete", class: "danger" }]);
    if (r === "rename") {
      const dst = await prompt("Rename / move", "New path", e.path);
      if (dst && dst !== e.path) {
        try {
          await post(this.base("/files/rename"), { src: e.path, dst });
          for (const [key, f] of [...this.open.files]) { // open files move along, with their unsaved text
            if (f.title || (key !== e.path && !key.startsWith(e.path + "/"))) continue;
            this.open.files.delete(key);
            f.path = dst + key.slice(e.path.length);
            this.open.files.set(f.path, f);
            if (this.open.active === key) this.open.active = f.path;
          }
          this.renderEditor();
          await this.loadTree();
        } catch (ex) { errorToast(ex); }
      }
    } else if (r === "delete") this.deletePath(e.path);
  }

  async deletePath(path) {
    if (!(await confirmDialog("Delete", `Delete ${path}? This cannot be undone.`, "Delete", true))) return;
    try {
      await post(this.base("/files/delete"), { path });
      for (const key of [...this.open.files.keys()]) if (key === path || key.startsWith(path + "/")) this.drop(key);
      this.renderEditor();
      await this.loadTree();
    } catch (e) { errorToast(e); }
  }

  async newFile() {
    const path = await prompt("New file", "Path (e.g. src/main.py)");
    if (!path) return;
    try { await put(this.base("/files/content"), { path, content: "" }); await this.loadTree(); await this.openFile(path); } catch (e) { errorToast(e); }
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
      try { await post(this.base("/files/upload"), fd); } catch (e) { errorToast(e); }
    }
    input.value = "";
    await this.loadTree();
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
      if (rep.skipped_count) console.info("skipped entries", rep.skipped);
      await this.loadTree();
    } catch (e) { errorToast(e); }
  }

  // -- editor -------------------------------------------------------------------------------
  async openFile(path, line = 0) {
    try {
      if (!this.open.files.has(path)) {
        const f = await get(this.base(`/files/content?path=${encodeURIComponent(path)}`));
        this.open.files.set(path, { path: f.path, sha256: f.sha256, text: f.content, size: f.size, binary: f.binary, dirty: false, top: 0, left: 0 });
      }
      this.activate(path);
      if (line && this.textarea) {
        const before = this.textarea.value.split("\n").slice(0, line - 1).join("\n").length + (line > 1 ? 1 : 0);
        const end = this.textarea.value.indexOf("\n", before);
        this.textarea.focus();
        this.textarea.setSelectionRange(before, end < 0 ? this.textarea.value.length : end);
        this.textarea.scrollTop = Math.max(0, (line - 6) * 19.5);
      }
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
        Object.assign(f, { sha256: now.sha256, text: now.content, size: now.size, binary: now.binary });
      } catch (e) { if (e.status !== 404) continue; this.drop(key); }
      shown = true;
    }
    if (shown) this.renderEditor();
  }

  renderFileTabs() {
    clear(this.tabsEl).append(...[...this.open.files].map(([key, f]) => {
      const active = key === this.open.active;
      return h("div", { class: `file-tab ${active ? "active" : ""}` },
        h("button", { role: "tab", "aria-selected": String(active), title: f.title || f.path, onclick: () => this.activate(key), onauxclick: (e) => { if (e.button === 1) this.closeTab(key); } }, f.dirty ? "● " : "", f.title || f.path.split("/").pop()),
        h("button", { class: "close", title: "Close", "aria-label": `Close ${f.title || f.path}`, onclick: () => this.closeTab(key) }, "×"));
    }));
    this.tabsEl.hidden = !this.open.files.size;
  }

  renderEditor() {
    this.renderFileTabs();
    const w = clear(this.editorWrap);
    this.textarea = null;
    const shown = this.open.files.get(this.open.active);
    if (!shown) {
      w.append(h("div", { class: "empty" }, h("p", {}, "Open a file from the explorer.")));
      return;
    }
    if (shown.title) {
      w.append(h("div", { class: "diff-tab" }, diffView(shown.diff)));
      return;
    }
    const f = this.file;
    const status = this.statusEl = h("span", { class: "muted small" }, f.binary ? "binary" : `${fmtBytes(f.size)} · ${langOf(f.path) || "text"}`);
    const saveBtn = h("button", { class: "primary", disabled: f.binary, onclick: () => this.save() }, "Save");
    w.append(h("div", { class: "editor-bar" }, h("code", {}, f.path), this.dirtyEl = h("span", { class: "dirty" }, f.dirty ? "● unsaved" : ""), h("span", { class: "spacer" }), status, saveBtn));
    if (f.binary) {
      w.append(h("div", { class: "empty" }, h("p", {}, "Binary file — not editable in the browser."), h("p", { class: "muted small" }, `SHA-256 ${f.sha256}`)));
      return;
    }
    const gutter = h("pre", { class: "gutter", "aria-hidden": "true" });
    const hl = h("pre", { class: "highlight-layer", "aria-hidden": "true" }, h("code"));
    const ta = h("textarea", { class: "editor", spellcheck: "false", wrap: "off", "aria-label": `Editor for ${f.path}`, value: f.text });
    const lang = langOf(f.path);
    const refresh = () => {
      const n = ta.value.split("\n").length;
      gutter.textContent = Array.from({ length: n }, (_, i) => i + 1).join("\n");
      const code = clear(hl.firstChild);
      if (ta.value.length < 200_000) highlightInto(code, ta.value + "\n", lang); else code.textContent = ta.value;
    };
    ta.addEventListener("input", () => {
      f.text = ta.value;
      if (!f.dirty) { f.dirty = true; this.dirtyEl.textContent = "● unsaved"; this.renderFileTabs(); }
      refresh();
    });
    ta.addEventListener("scroll", () => { gutter.scrollTop = f.top = ta.scrollTop; hl.scrollTop = ta.scrollTop; hl.scrollLeft = f.left = ta.scrollLeft; });
    ta.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); this.save(); }
      if (e.key === "Tab" && !e.ctrlKey && !e.metaKey && !e.altKey) {
        e.preventDefault();
        const s = ta.selectionStart;
        ta.setRangeText("    ", s, ta.selectionEnd, "end");
        ta.dispatchEvent(new Event("input"));
      }
    });
    this.textarea = ta;
    w.append(h("div", { class: "editor-grid" }, gutter, h("div", { class: "editor-stack" }, hl, ta)));
    refresh();
    [ta.scrollTop, ta.scrollLeft] = [f.top, f.left];
  }

  async save(force = false) {
    const f = this.file;
    if (!f || f.binary) return;
    const content = f.text;
    try {
      const r = await put(this.base("/files/content"), { path: f.path, content, expected_sha256: force ? null : f.sha256 });
      Object.assign(f, { sha256: r.sha256, size: r.size, dirty: f.text !== content }); // typed on while it was being saved
      this.renderFileTabs();
      if (this.file === f) {
        this.dirtyEl.textContent = f.dirty ? "● unsaved" : "";
        this.statusEl.textContent = `${fmtBytes(r.size)} · ${langOf(f.path) || "text"}`;
      }
      toast("Saved", "ok", 1500);
      this.loadTree();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const choice = await modal("File changed on the server", h("p", {}, "This file changed since you opened it (another tab, an applied patch or a sandbox run)."),
          [{ label: "Overwrite", value: "overwrite", class: "danger" }, { label: "Reload (discard mine)", value: "reload" }]);
        if (choice === "overwrite") return this.save(true);
        if (choice === "reload") { this.open.files.delete(f.path); return this.openFile(f.path); }
      } else errorToast(e);
    }
  }

  // -- side panel ---------------------------------------------------------------------------
  renderPanel() {
    if (this.runPanel) this.runPanel.stop();
    this.runPanel = null;
    const p = clear(this.panelEl);
    const tabs = [["agent", "Agent"], ["assistant", "Assistant"], ["patches", "Patches"], ["run", "Run"], ["git", "Git"], ["search", "Search"]];
    p.append(h("div", { class: "tabs", role: "tablist" }, ...tabs.map(([k, label]) =>
      h("button", { role: "tab", class: this.tab === k ? "active" : "", "aria-selected": String(this.tab === k), onclick: () => {
        this.tab = k; sessionStorage.setItem("code.tab", k); this.renderPanel();
      } }, label))));
    const body = h("div", { class: "tab-body" });
    p.append(body);
    const fn = { agent: this.tabAgent, assistant: this.tabAssistant, patches: this.tabPatches, run: this.tabRun, git: this.tabGit, search: this.tabSearch }[this.tab] || this.tabAssistant;
    fn.call(this, body).catch(errorToast);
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
    const sel = select([{ value: "", label: "— new session —" }, ...convs.map((c) => ({ value: c.id, label: `${c.title} (${fmtTime(c.updated_at)})` }))],
      sessionStorage.getItem(`code.conv.${this.pid}`) || (convs[0] && convs[0].id) || "");
    const holder = h("div", { class: "assistant-pane" });
    body.append(h("div", { class: "row" }, sel), holder);
    this.chat = new ChatPanel(holder, { mode: "code", projectId: this.pid, compact: true,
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
    if (sel.value) await this.chat.open(sel.value); else this.chat.render();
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
    box.append(h("ul", { class: "plain small" }, ...p.files.map((f) => h("li", {}, badge(f.op), " ", h("code", {}, f.path)))));
    const actions = h("div", { class: "row" });
    if (p.status === "proposed") {
      actions.append(
        h("button", { class: "primary", disabled: !!(p.stale_files && p.stale_files.length), onclick: async () => {
          if (!(await confirmDialog("Apply patch", `Write ${p.files.length} file change(s) to the workspace? A backup is kept so it can be reverted.`, "Apply"))) return;
          try { await post(this.base(`/patches/${id}/decision`), { approve: true }); toast("Patch applied", "ok"); await this.loadTree(); this.reloadFiles(); this.renderPanel(); } catch (e) { errorToast(e); this.renderPanel(); }
        } }, "Approve & apply"),
        h("button", { class: "danger", onclick: async () => {
          try { await post(this.base(`/patches/${id}/decision`), { approve: false }); this.renderPanel(); } catch (e) { errorToast(e); }
        } }, "Reject"));
    }
    if (p.status === "applied") {
      actions.append(h("button", { onclick: async () => {
        if (!(await confirmDialog("Revert patch", "Restore the files as they were before this patch?", "Revert"))) return;
        try { await post(this.base(`/patches/${id}/revert`)); toast("Reverted", "ok"); await this.loadTree(); this.reloadFiles(); this.renderPanel(); } catch (e) { errorToast(e); }
      } }, "Revert"));
    }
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
      const row = h("div", { class: "exec-row" }, statusBadge(x.status), " ", h("code", {}, x.command.display || ""),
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
    const files = h("ul", { class: "plain small" }, ...st.files.map((f) => h("li", {}, h("code", {}, f.xy), " ", f.path)));
    const msg = h("textarea", { rows: 3, placeholder: "Commit message" });
    const diffBox = h("div");
    const branches = await get(this.base("/git/branches")).catch(() => []);
    const brSel = select(branches.map((b) => ({ value: b.name, label: b.name + (b.current ? " (current)" : "") })), st.branch);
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
      h("h4", {}, "Commit all changes"), msg,
      h("div", { class: "row" },
        h("button", { class: "primary", onclick: async () => {
          if (!msg.value.trim()) return toast("Enter a commit message", "warn");
          try { await post(this.base("/git/commit"), { message: msg.value }); toast("Committed", "ok"); this.renderPanel(); } catch (e) { errorToast(e); }
        } }, "Commit"),
        h("button", { onclick: async () => {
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
      diffBox);
    const log = await get(this.base("/git/log?limit=20")).catch(() => []);
    body.append(h("h4", {}, "History"), h("ul", { class: "plain small" }, ...log.map((c) => h("li", {}, h("code", {}, c.sha.slice(0, 8)), " ", c.subject, h("span", { class: "muted" }, ` — ${c.author}, ${fmtTime(c.time)}`)))));
  }

  async tabSearch(body) {
    const st = await indexStatus(this.pid);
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
    const mode = select([{ value: "hybrid", label: "hybrid" }, { value: "keyword", label: "keyword" }, { value: "vector", label: "vector" }], "hybrid");
    const results = h("div");
    const doSearch = async () => {
      if (!q.value.trim()) { q.focus(); return; }
      try {
        const r = await post(`/api/projects/${this.pid}/search`, { query: q.value, mode: mode.value });
        clear(results);
        if (mode.value !== "keyword" && r.info.vector_skipped) results.append(h("p", { class: "warn-box small wrap-any" }, `Searched by keywords only: ${r.info.vector_skipped}.`));
        if (!r.results.length) results.append(h("p", { class: "muted" }, "No results."));
        for (const x of r.results) {
          results.append(h("div", { class: "source" },
            h("a", { href: "#", onclick: (e) => { e.preventDefault(); if (x.path && !x.path.startsWith("upload:")) this.openFile(x.path, x.start_line); } }, h("code", {}, x.path)),
            h("span", { class: "muted small" }, x.start_line ? ` lines ${x.start_line}-${x.end_line}` : "", x.symbol ? ` · ${x.symbol}` : ""),
            h("pre", { class: "snippet" }, x.text.slice(0, 600))));
        }
      } catch (e) { errorToast(e); }
    };
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") doSearch(); });
    // Without options that are asked for, only what is shown is brought up to date.
    const update = async (options) => { try { if (options !== null) await updateIndex(this.pid, options); this.renderPanel(); } catch (e) { errorToast(e); } };
    const again = (st.embedding || {}).outside ? " The text of the whole project is sent to the embedding model again." : "";
    body.append(...h("div", {}, indexState(st, update, this.pid),
      st.outdated_documents ? h("p", { class: "warn-box small" }, `${st.outdated_documents} documents were indexed by an older version or with other settings. Search still works; "Update index" rebuilds them.`) : null,
      st.error ? h("p", { class: "error" }, st.error) : null,
      h("div", { class: "row" },
        h("button", { class: "primary", onclick: () => update() }, "Update index"),
        h("button", { onclick: async () => { if (await confirmDialog("Rebuild index", `Read, divide and embed all documents again?${again}`, "Rebuild")) update({ force: true }); } }, "Rebuild")),
      h("div", { class: "row" }, q, mode, h("button", { onclick: doSearch }, "Search")), results).childNodes);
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
    pid ? h("button", { class: "link danger", onclick: async () => {
      const p = state.projects.find((x) => x.id === sel.value);
      if (!(await confirmDialog("Delete project", `Delete project "${p.name}", its workspace, documents and conversations? This cannot be undone.`, "Delete project", true))) return;
      try { await del(`/api/projects/${p.id}`); sessionStorage.removeItem("code.project"); await mount(clear(view)); } catch (e) { errorToast(e); }
    } }, "Delete project") : null);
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
  await ctx.mount();
}

export function unmount() { if (ctx) ctx.destroy(); ctx = null; }

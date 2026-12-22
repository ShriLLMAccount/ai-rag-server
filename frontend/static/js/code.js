// Coding workspace: file tree, editor, AI assistant, patch review, sandboxed runs, git and index.
import { ApiError, del, download, get, post, put, readSSE, api } from "./api.js";
import { refreshProjects, refreshProviders, state } from "./app.js";
import { ChatPanel } from "./chat.js";
import { highlightInto } from "./highlight.js";
import { badge, clear, confirmDialog, drawing, errorToast, fmtBytes, fmtTime, h, modal, prompt, select, statusBadge, toast } from "./ui.js";

let ctx = null;

const LANG_BY_EXT = { py: "python", js: "js", mjs: "js", ts: "ts", tsx: "ts", jsx: "js", go: "go", rs: "rust",
  java: "java", c: "c", h: "c", cpp: "c", hpp: "c", sh: "bash", sql: "sql", json: "json" };

function langOf(path) { return LANG_BY_EXT[(path.split(".").pop() || "").toLowerCase()] || ""; }

class CodeView {
  constructor(root, projectId) {
    this.root = root;
    this.pid = projectId;
    this.file = null; // {path, sha256, content, binary}
    this.dirty = false;
    this.expanded = new Set(JSON.parse(sessionStorage.getItem(`code.expanded.${projectId}`) || "[]"));
    this.tab = sessionStorage.getItem("code.tab") || "assistant";
    this.execAbort = null;
  }

  base(p = "") { return `/api/projects/${this.pid}${p}`; }

  async mount() {
    const r = this.root;
    this.treeEl = h("div", { class: "tree", role: "tree" });
    this.editorWrap = h("div", { class: "editor-wrap" });
    this.panelEl = h("div", { class: "side-panel" });
    this.usageEl = h("span", { class: "muted small" });
    const fileInput = h("input", { type: "file", hidden: true, multiple: true, onchange: () => this.uploadFiles(fileInput) });
    const zipInput = h("input", { type: "file", hidden: true, accept: ".zip,.tar,.tar.gz,.tgz", onchange: () => this.importArchive(zipInput) });
    r.append(h("div", { class: "code-layout" },
      h("aside", { class: "explorer" },
        h("div", { class: "row wrap" },
          h("button", { title: "New file", onclick: () => this.newFile() }, "+ File"),
          h("button", { title: "New folder", onclick: () => this.newFolder() }, "+ Folder"),
          h("button", { title: "Upload files", onclick: () => fileInput.click() }, "Upload"), fileInput,
          h("button", { title: "Import ZIP/TAR", onclick: () => zipInput.click() }, "Import"), zipInput,
          h("button", { title: "Download workspace as ZIP", onclick: () => download(this.base("/archive/export"), `${this.pid}.zip`) }, "Export"),
          h("button", { title: "Refresh", onclick: () => this.loadTree() }, "↻")),
        this.usageEl, this.treeEl),
      this.editorWrap,
      this.panelEl));
    this.renderEditor();
    await this.loadTree();
    this.renderPanel();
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
    build("", 0);
    if (!this.entries.length) root.append(h("p", { class: "muted small" }, "Empty workspace. Create, upload or import files, or clone a repository from the Git tab."));
  }

  async nodeMenu(e) {
    const r = await modal(e.path, h("p", { class: "muted" }, e.type === "dir" ? "Folder" : `File · ${fmtBytes(e.size)}`),
      [{ label: "Rename / move", value: "rename" }, { label: "Delete", value: "delete", class: "danger" }]);
    if (r === "rename") {
      const dst = await prompt("Rename / move", "New path", e.path);
      if (dst && dst !== e.path) {
        try { await post(this.base("/files/rename"), { src: e.path, dst }); await this.loadTree(); } catch (ex) { errorToast(ex); }
      }
    } else if (r === "delete") this.deletePath(e.path);
  }

  async deletePath(path) {
    if (!(await confirmDialog("Delete", `Delete ${path}? This cannot be undone.`, "Delete", true))) return;
    try {
      await post(this.base("/files/delete"), { path });
      if (this.file && (this.file.path === path || this.file.path.startsWith(path + "/"))) { this.file = null; this.renderEditor(); }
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
  async openFile(path) {
    if (this.dirty && !(await confirmDialog("Unsaved changes", "Discard unsaved changes?", "Discard", true))) return;
    try {
      this.file = await get(this.base(`/files/content?path=${encodeURIComponent(path)}`));
      this.dirty = false;
      this.renderEditor();
      this.renderTree();
    } catch (e) { errorToast(e); }
  }

  renderEditor() {
    const w = clear(this.editorWrap);
    if (!this.file) {
      w.append(h("div", { class: "empty" }, h("p", {}, "Open a file from the explorer.")));
      return;
    }
    const f = this.file;
    const status = this.statusEl = h("span", { class: "muted small" }, f.binary ? "binary" : `${fmtBytes(f.size)} · ${langOf(f.path) || "text"}`);
    const saveBtn = h("button", { class: "primary", disabled: f.binary, onclick: () => this.save() }, "Save");
    w.append(h("div", { class: "editor-bar" }, h("code", {}, f.path), this.dirtyEl = h("span", { class: "dirty" }, ""), h("span", { class: "spacer" }), status, saveBtn));
    if (f.binary) {
      w.append(h("div", { class: "empty" }, h("p", {}, "Binary file — not editable in the browser."), h("p", { class: "muted small" }, `SHA-256 ${f.sha256}`)));
      return;
    }
    const gutter = h("pre", { class: "gutter", "aria-hidden": "true" });
    const hl = h("pre", { class: "highlight-layer", "aria-hidden": "true" }, h("code"));
    const ta = h("textarea", { class: "editor", spellcheck: "false", wrap: "off", "aria-label": `Editor for ${f.path}`, value: f.content });
    const lang = langOf(f.path);
    const refresh = () => {
      const n = ta.value.split("\n").length;
      gutter.textContent = Array.from({ length: n }, (_, i) => i + 1).join("\n");
      const code = clear(hl.firstChild);
      if (ta.value.length < 200_000) highlightInto(code, ta.value + "\n", lang); else code.textContent = ta.value;
    };
    ta.addEventListener("input", () => { this.dirty = true; this.dirtyEl.textContent = "● unsaved"; refresh(); });
    ta.addEventListener("scroll", () => { gutter.scrollTop = ta.scrollTop; hl.scrollTop = ta.scrollTop; hl.scrollLeft = ta.scrollLeft; });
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
  }

  async save(force = false) {
    if (!this.file || this.file.binary) return;
    const content = this.textarea.value;
    try {
      const r = await put(this.base("/files/content"), { path: this.file.path, content, expected_sha256: force ? null : this.file.sha256 });
      this.file = { ...this.file, content, sha256: r.sha256, size: r.size };
      this.dirty = false;
      this.dirtyEl.textContent = "";
      if (this.statusEl) this.statusEl.textContent = `${fmtBytes(r.size)} · ${langOf(this.file.path) || "text"}`;
      toast("Saved", "ok", 1500);
      this.loadTree();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const choice = await modal("File changed on the server", h("p", {}, "This file changed since you opened it (another tab, an applied patch or a sandbox run)."),
          [{ label: "Overwrite", value: "overwrite", class: "danger" }, { label: "Reload (discard mine)", value: "reload" }]);
        if (choice === "overwrite") return this.save(true);
        if (choice === "reload") { this.dirty = false; return this.openFile(this.file.path); }
      } else errorToast(e);
    }
  }

  // -- side panel ---------------------------------------------------------------------------
  renderPanel() {
    const p = clear(this.panelEl);
    const tabs = [["assistant", "Assistant"], ["patches", "Patches"], ["run", "Run"], ["git", "Git"], ["index", "Index"]];
    p.append(h("div", { class: "tabs", role: "tablist" }, ...tabs.map(([k, label]) =>
      h("button", { role: "tab", class: this.tab === k ? "active" : "", "aria-selected": String(this.tab === k), onclick: () => {
        this.tab = k; sessionStorage.setItem("code.tab", k); this.renderPanel();
      } }, label))));
    const body = h("div", { class: "tab-body" });
    p.append(body);
    const fn = { assistant: this.tabAssistant, patches: this.tabPatches, run: this.tabRun, git: this.tabGit, index: this.tabIndex }[this.tab];
    fn.call(this, body).catch(errorToast);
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
          try { await post(this.base(`/patches/${id}/decision`), { approve: true }); toast("Patch applied", "ok"); await this.loadTree(); this.renderPanel(); } catch (e) { errorToast(e); this.renderPanel(); }
        } }, "Approve & apply"),
        h("button", { class: "danger", onclick: async () => {
          try { await post(this.base(`/patches/${id}/decision`), { approve: false }); this.renderPanel(); } catch (e) { errorToast(e); }
        } }, "Reject"));
    }
    if (p.status === "applied") {
      actions.append(h("button", { onclick: async () => {
        if (!(await confirmDialog("Revert patch", "Restore the files as they were before this patch?", "Revert"))) return;
        try { await post(this.base(`/patches/${id}/revert`)); toast("Reverted", "ok"); await this.loadTree(); this.renderPanel(); } catch (e) { errorToast(e); }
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
    const out = h("pre", { class: "console", "aria-live": "polite" });
    const run = async () => {
      if (!cmd.value.trim()) return;
      try {
        const ex = await post(this.base("/executions"), { command: cmd.value });
        this.watchExecution(ex.id, out);
        this.renderRunList(listEl, info.enabled);
      } catch (e) { errorToast(e); }
    };
    cmd.addEventListener("keydown", (e) => { if (e.key === "Enter") run(); });
    const listEl = h("div");
    body.append(h("div", { class: "row" }, cmd, h("button", { class: "primary", disabled: !info.enabled, onclick: run }, "Run")),
      h("p", { class: "muted small" }, `Runs in an isolated container: no network, limited CPU/memory/time, workspace mounted, .git read-only.`),
      out, listEl);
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

  async watchExecution(id, out) {
    if (this.execAbort) this.execAbort.abort();
    this.execAbort = new AbortController();
    clear(out);
    try {
      const resp = await api("GET", this.base(`/executions/${id}/stream`), undefined, { raw: true, signal: this.execAbort.signal });
      await readSSE(resp, (ev) => {
        if (ev.type === "output") out.append(document.createTextNode(ev.data));
        else if (ev.type === "end") out.append(document.createTextNode(`\n[${ev.status}${ev.exit_code !== null && ev.exit_code !== undefined ? ", exit " + ev.exit_code : ""}${ev.truncated ? ", output truncated" : ""}]\n`));
        out.scrollTop = out.scrollHeight;
      }, this.execAbort.signal);
    } catch (e) { if (e.name !== "AbortError") errorToast(e); }
    this.loadTree();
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
        brSel, h("button", { onclick: async () => { try { await post(this.base("/git/checkout"), { name: brSel.value }); await this.loadTree(); this.renderPanel(); } catch (e) { errorToast(e); } } }, "Checkout")),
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

  async tabIndex(body) {
    const st = await get(`/api/projects/${this.pid}/index`);
    const q = h("input", { type: "search", placeholder: "Search code and documents", "aria-label": "Search" });
    const mode = select([{ value: "hybrid", label: "hybrid" }, { value: "keyword", label: "keyword" }, { value: "vector", label: "vector" }], "hybrid");
    const results = h("div");
    const doSearch = async () => {
      if (!q.value.trim()) { q.focus(); return; }
      try {
        const r = await post(`/api/projects/${this.pid}/search`, { query: q.value, mode: mode.value });
        clear(results);
        if (!r.results.length) results.append(h("p", { class: "muted" }, "No results."));
        for (const x of r.results) {
          results.append(h("div", { class: "source" },
            h("a", { href: "#", onclick: (e) => { e.preventDefault(); if (x.path && !x.path.startsWith("upload:")) this.openFile(x.path); } }, h("code", {}, x.path)),
            h("span", { class: "muted small" }, x.start_line ? ` lines ${x.start_line}-${x.end_line}` : "", x.symbol ? ` · ${x.symbol}` : ""),
            h("pre", { class: "snippet" }, x.text.slice(0, 600))));
        }
      } catch (e) { errorToast(e); }
    };
    q.addEventListener("keydown", (e) => { if (e.key === "Enter") doSearch(); });
    body.append(
      h("p", {}, "Status: ", statusBadge(st.status), ` · ${st.chunks} chunks · embedder ${st.embedder || "none"}`),
      st.embedder_semantic === false ? h("p", { class: "info-box small" }, "The active embedder is a deterministic hash embedder (lexical, not semantic). Configure an embedding provider for semantic search.") : null,
      st.outdated_documents ? h("p", { class: "warn-box small" }, `${st.outdated_documents} documents were indexed by an older version or with other settings. Search still works; "Update index" rebuilds them.`) : null,
      st.error ? h("p", { class: "error" }, st.error) : null,
      h("div", { class: "row" },
        h("button", { class: "primary", onclick: async () => { try { const r = await post(`/api/projects/${this.pid}/index`); toast(`Indexed ${r.indexed}, unchanged ${r.unchanged}, skipped ${r.skipped}, errors ${r.errors}`, "ok"); this.renderPanel(); } catch (e) { errorToast(e); } } }, "Update index"),
        h("button", { onclick: async () => { if (await confirmDialog("Rebuild index", "Re-chunk and re-embed everything?", "Rebuild")) { try { await post(`/api/projects/${this.pid}/index?force=true`); this.renderPanel(); } catch (e) { errorToast(e); } } } }, "Rebuild")),
      h("div", { class: "row" }, q, mode, h("button", { onclick: doSearch }, "Search")), results);
  }

  destroy() {
    if (this.chat) this.chat.destroy();
    if (this.execAbort) this.execAbort.abort();
  }
}

export function diffView(text) {
  const pre = h("pre", { class: "diff" });
  for (const line of String(text || "").split("\n")) {
    const cls = line.startsWith("+++") || line.startsWith("---") ? "d-file" : line.startsWith("@@") ? "d-hunk" : line.startsWith("+") ? "d-add" : line.startsWith("-") ? "d-del" : "";
    pre.append(h("span", { class: cls }, line + "\n"));
  }
  return pre;
}

export async function mount(view) {
  const current = drawing(view);
  await Promise.all([refreshProviders(), refreshProjects()]);
  if (!current()) return;
  const stored = sessionStorage.getItem("code.project");
  const pid = (state.projects.find((p) => p.id === stored) || state.projects[0] || {}).id;
  const sel = select(state.projects.map((p) => ({ value: p.id, label: p.name })), pid, { "aria-label": "Project" });
  const top = h("div", { class: "toolbar" }, h("strong", {}, "Project "), sel,
    h("button", { class: "link", onclick: async () => {
      const name = await prompt("New project", "Project name");
      if (!name) return;
      try { const p = await post("/api/projects", { name }); sessionStorage.setItem("code.project", p.id); await mount(clear(view)); } catch (e) { errorToast(e); }
    } }, "New project"),
    pid ? h("button", { class: "link danger", onclick: async () => {
      const p = state.projects.find((x) => x.id === sel.value);
      if (!(await confirmDialog("Delete project", `Delete project "${p.name}", its workspace, documents and conversations? This cannot be undone.`, "Delete project", true))) return;
      try { await del(`/api/projects/${p.id}`); sessionStorage.removeItem("code.project"); await mount(clear(view)); } catch (e) { errorToast(e); }
    } }, "Delete project") : null);
  view.append(top);
  if (!pid) {
    view.append(h("div", { class: "empty" }, h("p", {}, "Create a project to start.")));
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

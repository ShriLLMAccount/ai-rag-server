// Chat view and a reusable ChatPanel (also used by the Code view in "code" mode).
import { del, download, get, patch, post, stream } from "./api.js";
import { refreshProjects, refreshProviders, state } from "./app.js";
import { jobActions } from "./batch.js";
import { MODES, citationStates, renderEvidence, summary } from "./evidence.js";
import { renderMarkdown } from "./markdown.js";
import { destination, modelIds, nextStep, providerBadge } from "./providers.js";
import { CLASSIFICATIONS, badge, clear, confirmDialog, drawing, errorToast, fmtTime, h, modal, prompt, select, statusBadge, toast } from "./ui.js";

function providerOptions(classification) {
  return state.providers.filter((p) => p.enabled).map((p) => {
    const ok = p.approved_classifications.includes(classification);
    return { value: p.id, label: `${p.display_name}${ok ? "" : " (not approved for " + classification + ")"}`, disabled: !ok };
  });
}

const nameOf = (id) => (state.providers.find((p) => p.id === id) || { display_name: id }).display_name;
/** The job for a notebook whose result a message waits for. */
// Has the server stored this message although it was not heard of? ``before``: the messages that were there when it was sent.
const isStored = (conv, { content, before }) => conv.messages.some((m) => m.role === "user" && m.content === content && !before.some((b) => b.id === m.id));

const waiting = (m) => ((m.grounding || {}).outcome === "pending" && m.status === "complete" && m.grounding.job_id) || null;

export class ChatPanel {
  constructor(root, { mode = "chat", projectId = null, onPatchFromMessage = null, compact = false } = {}) {
    this.root = root;
    this.mode = mode;
    this.projectId = projectId;
    this.onPatchFromMessage = onPatchFromMessage;
    this.compact = compact;
    this.conv = null;
    this.abort = null;
    this.streamingId = null;
    this.pendingAttachments = [];
    this.drafts = new Map(); // what is typed and attached, per conversation: drawing it again must not lose that
    this.updating = null;
  }

  async open(conversationId) {
    if (this.abort) this.abort.abort();
    const wanted = this.wanted = {}; // of two that overlap, the later one is shown, whichever arrives first
    const conv = conversationId ? await get(`/api/conversations/${conversationId}`) : null;
    if (this.wanted !== wanted) return;
    this.conv = conv;
    this.render();
    // Recover a response that was still streaming (e.g. after a page reload).
    const live = this.conv && this.conv.messages.find((m) => m.status === "streaming");
    if (live) this.attach(live.id);
  }

  async newConversation() {
    const providers = state.providers.length ? state.providers : await refreshProviders();
    const cls = this.projectId ? ((state.projects.find((p) => p.id === this.projectId) || {}).classification || "private") : "private";
    const first = providers.find((p) => p.enabled && p.approved_classifications.includes(cls));
    const conv = await post("/api/conversations", {
      title: this.mode === "code" ? "Code session" : "New conversation", mode: this.mode,
      project_id: this.projectId || null, classification: cls, provider_id: first ? first.id : null,
    });
    await this.open(conv.id);
    return conv;
  }

  render() {
    const focus = this.root.contains(document.activeElement) ? document.activeElement.getAttribute("aria-label") : null;
    const same = this.conv && this.drawn === this.conv.id;
    if (this.drawn && this.input) this.drafts.set(this.drawn, { text: this.input.value, files: this.pendingAttachments, at: [this.input.selectionStart, this.input.selectionEnd] });
    this.drawn = this.conv ? this.conv.id : null;
    const root = clear(this.root);
    if (!this.conv) {
      root.append(h("div", { class: "empty" }, h("p", {}, "Select a conversation or start a new one."),
        h("button", { class: "primary", onclick: () => this.newConversation().catch(errorToast) }, "New conversation")));
      return;
    }
    const c = this.conv;
    const provSel = select([{ value: "", label: "— choose provider —" }, ...providerOptions(c.classification)], c.provider_id || "",
      { "aria-label": "Provider", onchange: async () => { await this.update({ provider_id: provSel.value || null, model: null }); } });
    const prov = state.providers.find((p) => p.id === c.provider_id);
    const ids = modelIds(prov), standard = prov && (((prov.config || {}).default_model) || (prov.status || {}).model);
    if (c.model && !ids.includes(c.model)) ids.unshift(c.model);
    const modelSel = select([{ value: "", label: standard ? `default: ${standard}` : "default model" }, ...ids.map((m) => ({ value: m, label: m }))], c.model || "",
      { "aria-label": "Model", onchange: () => this.update({ model: modelSel.value || null }) });
    const clsSel = select(CLASSIFICATIONS.map((x) => ({ value: x, label: x })), c.classification,
      { "aria-label": "Data classification", title: "Data classification controls which providers may receive this conversation",
        onchange: () => this.update({ classification: clsSel.value }) });
    const modes = MODES.map((x) => ({ ...x, disabled: x.value !== "general" && (!c.project_id || (x.value === "strict" && c.mode === "code")) }));
    const modeSel = select(modes, c.grounding, { "aria-label": "Answer mode",
      title: c.project_id ? MODES.map((x) => `${x.label}: ${x.hint}`).join("\n") : "Assisted and strict answers need a project with documents",
      onchange: () => this.update({ settings: { grounding: modeSel.value } }) });
    const title = h("h2", { class: "conv-title", title: "Click to rename", tabindex: 0, onclick: async () => {
      const t = await prompt("Rename conversation", "Title", c.title);
      if (t) await this.update({ title: t });
    } }, c.title);
    const header = h("div", { class: "chat-header" }, title,
      h("div", { class: "row wrap" },
        h("label", { class: "inline" }, "Provider ", provSel),
        h("label", { class: "inline" }, "Model ", modelSel),
        h("label", { class: "inline" }, "Data ", clsSel),
        h("label", { class: "inline" }, "Answers ", modeSel),
        h("button", { class: "link", onclick: () => this.editSettings() }, "Settings"),
        this.compact ? null : h("button", { class: "link", onclick: () => download(`/api/conversations/${c.id}/export?format=markdown`, `${c.title}.md`) }, "Export .md"),
        this.compact ? null : h("button", { class: "link", onclick: () => download(`/api/conversations/${c.id}/export?format=json`, `${c.title}.json`) }, "Export .json"),
        h("button", { class: "link danger", onclick: () => this.remove() }, "Delete")));
    if (prov && !prov.approved_classifications.includes(c.classification)) {
      header.append(h("p", { class: "warn-box" }, `The selected provider is not approved for ${c.classification} data. Messages will be refused rather than sent.`));
    }
    if (prov && prov.kind !== "simulated") {
      header.append(h("p", { class: "small wrap-any where" }, providerBadge(prov), " ", h("span", { class: "muted" }, destination(prov))));
      if (["no_credential", "auth_failed", "offline", "rate_limited", "quota", "charged", "unusable"].includes((prov.status || {}).state)) header.append(h("p", { class: "warn-box small wrap-any" }, nextStep(prov)));
    }
    if (prov && !standard && !c.model && !["worker_pool", "simulated"].includes(prov.kind)) header.append(h("p", { class: "warn-box small" }, "No model is chosen. Pick one under Model, or set one for this provider in the administration."));
    if (c.grounding === "strict") {
      header.append(h("p", { class: "info-box" }, h("strong", {}, "Strict answers are experimental. "), MODES.find((x) => x.value === "strict").hint));
    }
    if (prov && prov.kind === "simulated") {
      header.append(h("p", { class: "info-box" }, "Simulated provider: responses are generated offline and are not real model output."));
    }
    this.list = h("div", { class: "messages", role: "log", "aria-live": "polite" });
    for (const m of c.messages) this.list.append(this.messageEl(m));
    this.sources = h("aside", { class: "sources", hidden: true });
    const last = c.messages.at(-1), no = this.refused && this.refused.id === c.id ? this.refused : null;
    // A message that the server did not store is in the field below. One that it did store may even have an answer by now.
    const stored = no && (no.content === undefined || isStored(c, no));
    if (last && last.role === "user") {
      this.list.append(h("div", { class: "msg warn-box small wrap-any" }, stored ? `Not answered: ${no.why}` : "This message has no answer.", " ",
        h("button", { class: "link", onclick: () => this.regenerate() }, "Try again")));
    }
    if (no && !stored) this.list.append(h("div", { class: "msg warn-box small wrap-any" }, `Your last message was not taken: ${no.why}. It is in the field below.`));
    const input = h("textarea", { rows: 3, placeholder: "Message… (Enter to send, Shift+Enter for a new line)", "aria-label": "Message" });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); this.send(); }
    });
    this.input = input;
    const fileInput = h("input", { type: "file", multiple: true, hidden: true, onchange: () => this.attachFiles(fileInput) });
    this.attachList = h("div", { class: "attachments" });
    this.sendBtn = h("button", { class: "primary", onclick: () => this.send() }, "Send");
    this.cancelBtn = h("button", { class: "danger", hidden: true, onclick: () => this.cancel() }, "Stop");
    const composer = h("div", { class: "composer" }, this.attachList, input,
      h("div", { class: "row" }, h("button", { onclick: () => fileInput.click(), title: "Attach files or screenshots" }, "Attach"), fileInput,
        h("span", { class: "spacer" }), this.cancelBtn, this.sendBtn));
    root.append(h("div", { class: "chat" }, header, h("div", { class: "chat-body" }, this.list, this.sources), composer));
    const draft = this.drafts.get(c.id) || { text: "", files: [] };
    input.value = draft.text;
    this.pendingAttachments = draft.files;
    this.renderAttachments();
    if (same && focus) {
      const again = [...root.querySelectorAll("[aria-label]")].find((e) => e.getAttribute("aria-label") === focus);
      if (again) again.focus({ preventScroll: true });
      if (again === input && draft.at) input.setSelectionRange(...draft.at);
    }
    this.scroll();
  }

  scroll() {
    if (!this.list) return;
    this.list.scrollTop = this.list.scrollHeight;
    // On a phone the whole page scrolls instead of the list.
    const page = this.root.closest(".layout");
    if (page) page.scrollTop = page.scrollHeight;
  }

  messageEl(m) {
    const body = h("div", { class: "msg-body" });
    const showSources = (n) => this.showSources(m, n);
    const codeActions = this.onPatchFromMessage && m.role === "assistant" ? () => [] : null;
    if (m.role === "assistant") body.append(renderMarkdown(m.content || "", { onCitation: showSources, codeActions, citationStates: citationStates(m.grounding) }));
    else body.append(renderMarkdown(m.content || ""));
    const meta = h("div", { class: "msg-meta" },
      h("span", { class: "role" }, m.role === "user" ? "You" : (m.provider_id ? `${m.provider_id}${m.model ? " / " + m.model : ""}`
        : ((m.routing || {}).answered_by === "application" ? "Application" : "Assistant"))),
      m.status && m.status !== "complete" ? statusBadge(m.status) : null,
      h("span", { class: "muted small" }, fmtTime(m.created_at)));
    const actions = h("div", { class: "msg-actions" },
      h("button", { class: "link", onclick: () => navigator.clipboard.writeText(m.content || "").then(() => toast("Copied")) }, "Copy"));
    if (m.role === "assistant") {
      if ((m.citations || []).length || (m.grounding && m.grounding.mode !== "general")) actions.append(h("button", { class: "link", onclick: () => showSources(null) }, `Sources (${(m.citations || []).length})`));
      if (["interrupted", "error", "cancelled", "complete"].includes(m.status)) {
        actions.append(h("button", { class: "link", onclick: () => this.regenerate(waiting(m)) }, m.status === "complete" ? "Regenerate" : "Retry"));
      }
      if (this.onPatchFromMessage && m.status === "complete") {
        actions.append(h("button", { class: "link", title: "Turn file edits in this answer into a patch proposal (not applied)", onclick: () => this.onPatchFromMessage(m) }, "Propose patch"));
      }
    }
    actions.append(h("button", { class: "link danger", onclick: async () => {
      if (!(await confirmDialog("Delete message", "Delete this message?", "Delete", true))) return;
      try { await del(`/api/messages/${m.id}`); await this.open(this.conv.id); } catch (e) { errorToast(e); }
    } }, "Delete"));
    const err = m.error ? h("div", { class: "error small" }, m.error) : null;
    const attach = (m.attachments || []).length ? h("div", { class: "muted small" }, `Attachments: ${m.attachments.map((a) => a.filename || a.id).join(", ")}`) : null;
    const cut = (m.routing || {}).finish_reason === "length"
      ? h("div", { class: "warn-box small" }, "This answer was cut off at the output limit. Raise \"Max output tokens\" in Settings to get all of it.") : null;
    const brought = (m.routing || {}).imported_batch;
    const imported = !brought ? null : brought.other_model
      ? h("div", { class: "warn-box small wrap-any" }, `Imported from a notebook. It was written by ${brought.model}, not by the model you asked for.`)
      : h("div", { class: "small" }, badge("imported from a notebook", "muted"));
    const job = waiting(m), over = Object.entries((m.routing || {}).passed_over || {});
    const instead = m.role === "assistant" && m.provider_id && over.length
      ? h("div", { class: "warn-box small wrap-any" }, `Answered by ${nameOf(m.provider_id)}, which this conversation names as a fallback. ${over.map(([id, why]) => `${nameOf(id)} was not used: ${why}`).join(". ")}`) : null;
    const carry = job ? jobActions(job, () => this.open(this.conv.id).catch(errorToast)) : null;
    const grounding = m.role === "assistant" && m.status !== "streaming" ? summary(m, () => showSources(null)) : null;
    const node = h("article", { class: `msg ${m.role}`, dataset: { id: m.id } }, meta, attach, body, carry, instead, imported, cut, err, grounding, actions);
    node._msg = m;
    node._body = body;
    return node;
  }

  showSources(m, n) { renderEvidence(this.sources, m, n); }

  // True if this change and those before it were stored. A message waits for it: it must not go to the provider before.
  update(fields) {
    const id = this.conv.id, before = this.updating;
    const mine = this.updating = (async () => {
      let ok = !before || await before;
      try {
        const stored = await patch(`/api/conversations/${id}`, fields);
        if (!this.conv || this.conv.id !== id) return ok;
        this.conv = { ...this.conv, ...stored, messages: this.conv.messages };
      } catch (e) { errorToast(e); ok = false; }
      // An answer that is arriving is part of this view; at its end the view is drawn again anyway.
      if (this.conv && this.conv.id === id && !this.abort) this.render();
      return ok;
    })();
    mine.finally(() => { if (this.updating === mine) this.updating = null; });
    return mine;
  }

  async editSettings() {
    const c = this.conv;
    const sys = h("textarea", { rows: 6, value: c.system_prompt || "" });
    const fallbacks = h("select", { multiple: true, size: 4 });
    for (const p of state.providers.filter((x) => x.enabled && x.id !== c.provider_id)) {
      const ok = p.approved_classifications.includes(c.classification);
      const o = h("option", { value: p.id }, `${p.display_name}${ok ? "" : " (not approved)"}`);
      o.selected = (c.settings.fallbacks || []).includes(p.id);
      o.disabled = !ok;
      fallbacks.append(o);
    }
    const params = c.settings.params || {};
    const maxTok = h("input", { type: "number", min: 1, max: 32768, value: params.max_tokens || 1024 });
    const temp = h("input", { type: "number", min: 0, max: 2, step: 0.1, value: params.temperature ?? 0.2 });
    const localOnly = h("input", { type: "checkbox", checked: !!c.settings.local_only });
    const r = await modal("Conversation settings", h("div", {},
      h("label", {}, "System instructions", sys),
      h("label", {}, "Explicit fallback providers (used only if the selected provider fails before output starts)", fallbacks),
      h("label", {}, "Max output tokens (Gemini models that think get up to 8192 more, for thinking)", maxTok),
      h("label", {}, "Temperature (has no effect on newer Gemini models)", temp),
      h("label", { class: "inline" }, localOnly, " Local providers only")), [{ label: "Save", value: "ok", class: "primary" }]);
    if (r !== "ok") return;
    await this.update({ system_prompt: sys.value, settings: { ...c.settings,
      fallbacks: [...fallbacks.selectedOptions].map((o) => o.value),
      params: { max_tokens: Number(maxTok.value), temperature: Number(temp.value) },
      local_only: localOnly.checked } });
  }

  async remove() {
    if (!(await confirmDialog("Delete conversation", `Delete "${this.conv.title}" and all its messages?`, "Delete", true))) return;
    try {
      await del(`/api/conversations/${this.conv.id}`);
      this.conv = null;
      this.render();
      this.root.dispatchEvent(new CustomEvent("conversations-changed", { bubbles: true }));
    } catch (e) { errorToast(e); }
  }

  async attachFiles(fileInput) {
    const c = this.conv;
    for (const f of [...fileInput.files]) {
      const fd = new FormData();
      fd.append("file", f);
      fd.append("conversation_id", c.id);
      if (c.project_id) fd.append("project_id", c.project_id);
      fd.append("kind", "attachment");
      try {
        const rec = await post("/api/files", fd);
        const files = this.drawn === c.id ? this.pendingAttachments : (this.drafts.get(c.id) || {}).files;
        if (files) files.push(rec);
      } catch (e) { errorToast(e); }
    }
    fileInput.value = "";
    this.renderAttachments();
  }

  renderAttachments() {
    clear(this.attachList);
    for (const a of this.pendingAttachments) {
      this.attachList.append(h("span", { class: "chip" }, a.filename, " ",
        h("button", { class: "link", "aria-label": `Remove ${a.filename}`, onclick: () => {
          this.pendingAttachments = this.pendingAttachments.filter((x) => x.id !== a.id);
          this.renderAttachments();
        } }, "×")));
    }
  }

  setBusy(busy) {
    if (this.sendBtn) this.sendBtn.hidden = busy;
    if (this.cancelBtn) this.cancelBtn.hidden = !busy;
  }

  async send() {
    const id = this.conv.id;
    if (this.updating && !(await this.updating)) return;
    if (!this.conv || this.conv.id !== id) return;
    const input = this.input, content = input.value.trim();
    if (!content || this.abort) return;
    input.value = "";
    const c = this.conv;
    const userMsg = { id: "pending-user", role: "user", content, created_at: Date.now() / 1000, status: "complete",
      attachments: this.pendingAttachments };
    this.list.append(this.messageEl(userMsg));
    const body = { content, attachment_ids: this.pendingAttachments.map((a) => a.id), ...this.requestOptions() };
    this.pendingAttachments = [];
    this.renderAttachments();
    const files = userMsg.attachments;
    if (await this.runStream("POST", `/api/conversations/${c.id}/messages`, body)) return;
    // Refused, or the server did not answer. What it has not stored goes back into the field.
    if (!this.conv || this.conv.id !== c.id || isStored(this.conv, { content, before: c.messages })) return;
    // Whoever has begun the next message meanwhile keeps both.
    this.input.value = this.input.value.trim() ? `${content}\n\n${this.input.value}` : content;
    this.pendingAttachments = [...files, ...this.pendingAttachments];
    this.renderAttachments();
  }

  // Per-request options from the conversation settings; shared by Send and Retry so they cannot drift apart.
  requestOptions() {
    const s = this.conv.settings;
    return { fallbacks: s.fallbacks || [], params: s.params || undefined,
      local_only: !!s.local_only };
  }

  async regenerate(job = null) {
    if (this.abort) return;
    if (job && !(await confirmDialog("Prepare a new job?", "The job file that you already have becomes invalid: its result can no longer be imported.", "Prepare a new job", true))) return;
    await this.runStream("POST", `/api/conversations/${this.conv.id}/regenerate`, this.requestOptions());
  }

  async attach(messageId) {
    // Re-attach to a response still being generated on the server.
    const node = [...this.list.children].find((n) => n.dataset.id === messageId);
    if (node) node.remove();
    await this.runStream("GET", `/api/messages/${messageId}/stream`, undefined);
  }

  /** True if the server took the request. */
  async runStream(method, path, body) {
    const id = this.conv.id, before = this.conv.messages;
    let taken = false;
    this.refused = null;
    const assistant = { id: "pending", role: "assistant", content: "", status: "streaming", created_at: Date.now() / 1000, citations: [] };
    const node = this.messageEl(assistant);
    this.list.append(node);
    this.scroll();
    this.abort = new AbortController();
    this.setBusy(true);
    const status = h("div", { class: "muted small", role: "status" }, "Waiting for the model…");
    node._body.before(status);
    let raf = 0;
    const rerender = () => {
      raf = 0;
      clear(node._body).append(renderMarkdown(assistant.content, { onCitation: (n) => this.showSources(assistant, n) }));
      this.scroll();
    };
    try {
      await stream(method, path, body, (ev) => {
        taken = true;
        if (ev.type === "meta") {
          assistant.id = ev.message_id;
          assistant.provider_id = ev.provider_id;
          assistant.model = ev.model;
          assistant.citations = ev.citations || [];
          this.streamingId = ev.message_id;
          node.dataset.id = ev.message_id;
        } else if (ev.type === "delta" || ev.type === "snapshot") {
          status.remove();
          assistant.content += ev.text || "";
          if (!raf) raf = requestAnimationFrame(rerender);
        } else if (ev.type === "fallback") {
          assistant.citations = ev.citations || assistant.citations;
          toast(`Using explicitly configured fallback provider ${ev.provider_id}`, "warn");
        } else if (ev.type === "citations") {
          assistant.citations = ev.citations;
        } else if (ev.type === "status") {
          status.textContent = ev.stage === "checking" ? "Checking the answer against your documents…"
            : `Writing a draft (${ev.chars} characters). It is shown after it was checked against your documents.`;
          if (ev.stage === "checking" && assistant.content) node._body.after(status);
        } else if (ev.type === "end") {
          assistant.status = ev.status;
          assistant.error = ev.error;
        }
      }, this.abort.signal);
    } catch (e) {
      if (e.name === "AbortError") taken = true;
      else { errorToast(e); if (!taken) this.refused = { id, why: e.message.replace(/\.$/, ""), content: body && body.content, before }; }
    } finally {
      this.abort = null;
      this.streamingId = null;
      this.setBusy(false);
      if (raf) cancelAnimationFrame(raf);
      await refreshProviders(); // what has just been seen of the provider is shown above the conversation
      if (this.conv) await this.open(this.conv.id).catch(errorToast);
      this.root.dispatchEvent(new CustomEvent("conversations-changed", { bubbles: true }));
    }
    return taken;
  }

  async cancel() {
    const id = this.streamingId;
    try { if (id) await post(`/api/messages/${id}/cancel`); } catch (e) { errorToast(e); }
    if (this.abort) this.abort.abort();
  }

  destroy() { if (this.abort) this.abort.abort(); }
}

// ---------------------------------------------------------------------------------------------
let panel = null;
let reloadList = null;

export async function mount(view) {
  const current = drawing(view);
  await Promise.all([refreshProviders(), refreshProjects()]);
  if (!current()) return;
  const projSel = select([{ value: "", label: "All conversations" }, { value: "none", label: "No project" },
    ...state.projects.map((p) => ({ value: p.id, label: `Project: ${p.name}` }))], sessionStorage.getItem("chat.project") || "");
  const search = h("input", { type: "search", placeholder: "Filter…", "aria-label": "Filter conversations" });
  const list = h("ul", { class: "conv-list" });
  const main = h("section", { class: "chat-main" });
  panel = new ChatPanel(main);
  const newProject = h("button", { class: "link", onclick: async () => {
    const name = await prompt("New project", "Project name");
    if (!name) return;
    try {
      const p = await post("/api/projects", { name });
      await refreshProjects();
      sessionStorage.setItem("chat.project", p.id);
      mount(clear(view));
    } catch (e) { errorToast(e); }
  } }, "New project");
  async function loadList() {
    const pid = projSel.value;
    const q = pid && pid !== "none" ? `?project_id=${encodeURIComponent(pid)}&mode=chat` : "?mode=chat";
    let convs = [];
    try { convs = await get(`/api/conversations${q}`); } catch (e) { errorToast(e); }
    if (!panel || !current()) return;
    if (pid === "none") convs = convs.filter((c) => !c.project_id);
    const f = search.value.toLowerCase();
    clear(list);
    for (const c of convs.filter((x) => !f || x.title.toLowerCase().includes(f))) {
      list.append(h("li", { class: panel.conv && panel.conv.id === c.id ? "active" : "" },
        h("a", { href: `#/chat/${c.id}` }, c.title), h("div", { class: "muted small" }, fmtTime(c.updated_at), " · ", c.classification)));
    }
  }
  projSel.addEventListener("change", () => { sessionStorage.setItem("chat.project", projSel.value); panel.projectId = projSel.value && projSel.value !== "none" ? projSel.value : null; loadList(); });
  search.addEventListener("input", loadList);
  panel.projectId = projSel.value && projSel.value !== "none" ? projSel.value : null;
  main.addEventListener("conversations-changed", loadList);
  view.append(h("div", { class: "layout" },
    h("aside", { class: "sidebar" },
      h("button", { class: "primary block", onclick: async () => {
        try { const c = await panel.newConversation(); location.hash = `#/chat/${c.id}`; loadList(); } catch (e) { errorToast(e); }
      } }, "New conversation"),
      projSel, newProject, search, list), main));
  reloadList = loadList;
  const id = location.hash.split("/")[2];
  await panel.open(id || null).catch(errorToast);
  await loadList();
}

// Called by the router for hash changes within the chat view (e.g. #/chat/<id>) instead of a full remount,
// so an in-flight response is not interrupted by navigation inside the view.
export async function onRoute(hash) {
  if (!panel) return false;
  const id = hash.split("/")[2] || null;
  if ((panel.conv && panel.conv.id) !== id && !panel.abort) await panel.open(id).catch(errorToast);
  if (reloadList) await reloadList();
  return true;
}

export function unmount() { if (panel) panel.destroy(); panel = null; reloadList = null; }

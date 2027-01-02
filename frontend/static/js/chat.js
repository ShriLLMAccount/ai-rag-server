// Chat view and a reusable ChatPanel (also used by the Code view in "code" mode).
import { ApiError, del, download, get, patch, post, put, stream } from "./api.js";
import { refreshProjects, refreshProviders, state } from "./app.js";
import { jobActions } from "./batch.js";
import { MODES, basisLine, citationStates, renderEvidence, roomView, summary } from "./evidence.js";
import { along, fileChip, isImage, sendFiles } from "./files.js";
import { deleted } from "./indexing.js";
import { renderMarkdown } from "./markdown.js";
import { destination, modelIds, nextStep, providerBadge } from "./providers.js";
import { openResearch } from "./research.js";
import { CLASSIFICATIONS, announce, badge, clear, confirmDialog, copyText, drawing, errorToast, fmtTime, h, menu, modal, prompt, select, statusBadge, toast } from "./ui.js";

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

// What is typed survives a reload of the page. It is kept in this tab only, and is gone when the tab is closed or the user signs out.
const DRAFT = "draft:";
const readDraft = (id) => { try { return JSON.parse(sessionStorage.getItem(DRAFT + id)) || null; } catch { return null; } };
function keepDraft(id, draft) {
  try {
    if (draft.text || draft.files.length || draft.sending || draft.edit) sessionStorage.setItem(DRAFT + id, JSON.stringify({ ...draft, at: undefined }));
    else sessionStorage.removeItem(DRAFT + id);
  } catch { /* full or not allowed: then it lives as long as the page */ }
}

/** What stands in the field. A message that was sent, but whose arrival nobody has confirmed (``sending``), is in the conversation by now, or the
 * server is still looking for passages for it, or it is text that was typed and goes back into the field. */
function draftOf(draft, conv) {
  const { text = "", files = [], sending = null } = draft || {};
  if (!sending || isStored(conv, sending)) return { ...draft, text, files, sending: null };
  if ((conv.searching || []).includes(sending.request)) return { ...draft, text, files };
  // Were it still on its way to the server, it would be answered there while it can be changed here.
  if (sending.request) post(`/api/conversations/${conv.id}/withdraw`, { request_id: sending.request }).catch(() => {});
  return { ...draft, text: [sending.content, text].filter((x) => x.trim()).join("\n\n"), files: [...sending.files, ...files], at: null, sending: null };
}

const pause = (ms) => new Promise((done) => { const t = setTimeout(end, ms); function end() { clearTimeout(t); window.removeEventListener("online", end); done(); } window.addEventListener("online", end); });

const nameRequest = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;

const waiting = (m) => ((m.grounding || {}).outcome === "pending" && m.status === "complete" && m.grounding.job_id) || null;

export class ChatPanel {
  constructor(root, { mode = "chat", projectId = null, onPatchFromMessage = null, onOpenFile = null, compact = false } = {}) {
    this.root = root;
    this.mode = mode;
    this.projectId = projectId;
    this.onPatchFromMessage = onPatchFromMessage;
    this.onOpenFile = onOpenFile;
    this.compact = compact;
    this.conv = null;
    this.abort = null;
    this.streamingId = null;
    this.pendingAttachments = [];
    this.drafts = new Map(); // what is typed and attached, per conversation: drawing it again must not lose that
    this.updating = null;
    this.unsent = null; // what was sent and not yet confirmed: {id: of the conversation, content, files, before}
  }

  async open(conversationId) {
    const left = this.abort && this.conv && this.conv.id !== conversationId ? this.conv.id : null;
    if (this.abort) this.abort.abort();
    const wanted = this.wanted = {}; // of two that overlap, the later one is shown, whichever arrives first
    let conv = null;
    try { if (conversationId) conv = await get(`/api/conversations/${conversationId}`); } catch (e) {
      // The one that is still shown was left in the middle of an answer: it goes on there, and its address stands above again.
      if (left && this.wanted === wanted && !this.gone) { if (!this.compact) history.replaceState(null, "", `#/chat/${left}`); this.reopen(left); }
      throw e;
    }
    if (this.wanted !== wanted) return;
    this.lost = false; // whatever was waited for in another conversation: there is a connection
    this.conv = conv;
    const layout = this.root.closest(".layout");
    if (layout) layout.classList.toggle("open", !!conv); // on a phone: either the list or the conversation
    if (!conv && this.unsent) { this.keep(); this.unsent = null; }
    this.render();
    // Recover a response that was still streaming (e.g. after a page reload).
    const live = this.conv && this.conv.messages.find((m) => m.status === "streaming");
    if (live) this.attach(live.id); else if (conv && (conv.searching || []).length) this.follow(conv.searching[0]);
  }

  /** A question was asked before this page was left or loaded again, and the server is still looking for passages: there is no answer to follow yet. */
  async follow(request) {
    const id = this.conv.id, wanted = this.wanted, asked = this.unsent && this.unsent.request === request ? this.unsent : null, stop = this.abort = new AbortController();
    this.requestId = request;
    if (asked) this.list.append(this.messageEl({ id: "pending-user", role: "user", content: asked.content, created_at: Date.now() / 1000, status: "complete", attachments: asked.files }));
    this.list.append(h("div", { class: "muted small", role: "status" }, "Your question has arrived. Passages for it are still being looked for…"));
    this.setBusy(true);
    this.list.scrollTop = this.list.scrollHeight;
    while (!stop.signal.aborted) {
      await new Promise((done) => { const t = setTimeout(done, 700); stop.signal.addEventListener("abort", () => { clearTimeout(t); done(); }, { once: true }); });
      // Whoever leaves does not wait for this look: until it ended, nothing could be sent in the other conversation.
      const now = stop.signal.aborted ? null : await Promise.race([get(`/api/conversations/${id}`).catch(() => null), new Promise((done) => stop.signal.addEventListener("abort", () => done(null), { once: true }))]);
      if (now && !(now.searching || []).includes(request)) break;
    }
    if (this.abort !== stop) return;
    this.abort = this.requestId = null;
    this.setBusy(false);
    if (!this.gone && this.wanted === wanted) await this.reopen(id);
  }

  async newConversation() {
    if (!state.providers.length) await refreshProviders();
    const cls = this.projectId ? ((state.projects.find((p) => p.id === this.projectId) || {}).classification || "private") : "private";
    const conv = await post("/api/conversations", {
      title: this.mode === "code" ? "Code session" : "New conversation", mode: this.mode,
      project_id: this.projectId || null, classification: cls, choose_provider: true,
    });
    await this.open(conv.id);
    return conv;
  }

  render() {
    const place = this.list && this.list.isConnected && !this.atEnd() ? [this.list.scrollTop, (this.root.closest(".layout") || {}).scrollTop] : null; // somebody reads further up
    const active = this.root.contains(document.activeElement) ? document.activeElement : null, focus = active && active.getAttribute("aria-label");
    const caret = active && active.localName === "textarea" ? [active.selectionStart, active.selectionEnd] : null;
    const same = this.conv && this.drawn === this.conv.id;
    if (this.drawn && this.input) this.keep();
    this.drawn = this.conv ? this.conv.id : null;
    const root = clear(this.root);
    if (!this.conv) {
      root.append(h("div", { class: "empty" }, h("p", {}, "Select a conversation or start a new one."),
        h("button", { class: "primary", onclick: () => this.newConversation().catch(errorToast) }, "New conversation"), h("p", { class: "small" }, "New here? ", h("a", { href: "#/start" }, "First steps"))));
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
    const rename = async () => {
      const t = await prompt("Rename conversation", "Title", c.title);
      if (t) await this.update({ title: t });
    };
    const title = h(this.compact ? "h2" : "h1", { class: "conv-title" }, h("button", { title: "Rename", onclick: rename }, c.title));
    const project = c.project_id && state.projects.find((p) => p.id === c.project_id);
    const more = menu("⋯", [
      { label: c.pinned_at ? "Unpin" : "Pin to the top of the list", run: () => this.update({ pinned: !c.pinned_at }) },
      { label: "Rename", run: rename },
      c.mode === "chat" ? { label: "Move to a project", run: () => this.move() } : null,
      { label: "Show what would be sent", run: () => this.preview() },
      c.messages.length > 5 || c.summary ? { label: c.summary ? "Summary of the beginning" : "Summarize the beginning", run: () => this.summary() } : null,
      { label: "Export as Markdown", run: () => download(`/api/conversations/${c.id}/export?format=markdown`, `${c.title}.md`) },
      { label: "Export as JSON", run: () => download(`/api/conversations/${c.id}/export?format=json`, `${c.title}.json`) },
      { label: "Delete conversation", danger: true, run: () => this.remove() },
    ], { title: "More about this conversation" });
    // On a phone the choices are behind one line that says what is chosen; elsewhere they are always there.
    const chosen = [prov ? prov.display_name.replace(/ \(.*/, "") : "no provider", c.model || standard || null, c.classification, (MODES.find((x) => x.value === c.grounding) || {}).label].filter(Boolean).join(" · ");
    const fold = h("button", { class: "fold", "aria-expanded": String(!!this.unfolded || !prov), onclick: () => {
      this.unfolded = fold.getAttribute("aria-expanded") !== "true";
      fold.setAttribute("aria-expanded", String(this.unfolded));
    } }, chosen);
    const header = h("div", { class: "chat-header" }, h("a", { class: "back small", href: "#/chat" }, "← All conversations"), h("div", { class: "row title-row" }, title, c.pinned_at ? badge("pinned", "muted") : null,
      project && !this.compact ? badge(project.name, "info") : null,
      c.forked_from ? h("span", { class: "muted small" }, "continued from ", c.forked_from_title ? h("a", { href: `#/chat/${c.forked_from}` }, c.forked_from_title) : "a deleted conversation") : null),
      fold, h("div", { class: "row wrap" },
        h("label", { class: "inline" }, "Provider ", provSel),
        h("label", { class: "inline" }, "Model ", modelSel),
        h("label", { class: "inline" }, "Data ", clsSel),
        h("label", { class: "inline" }, "Answers ", modeSel),
        h("button", { class: "link", onclick: () => this.editSettings() }, "Settings"), more));
    if (prov && !prov.approved_classifications.includes(c.classification)) {
      header.append(h("p", { class: "warn-box" }, `The selected provider is not approved for ${c.classification} data. Messages will be refused rather than sent.`));
    }
    if (prov && prov.kind !== "simulated") {
      header.append(h("p", { class: "small wrap-any where" }, providerBadge(prov), " ", h("span", { class: "muted" }, destination(prov))));
      if (["no_credential", "auth_failed", "offline", "rate_limited", "quota", "charged", "unusable"].includes((prov.status || {}).state)) header.append(h("p", { class: "warn-box small wrap-any" }, nextStep(prov)));
    }
    if (prov && !standard && !c.model && !["worker_pool", "simulated"].includes(prov.kind)) header.append(h("p", { class: "warn-box small" }, "No model is chosen. Pick one under Model, or set one for this provider in the administration."));
    const known = [...c.messages].reverse().map((m) => (m.routing || {}).classification).find(Boolean);
    if (known && CLASSIFICATIONS.indexOf(known) > CLASSIFICATIONS.indexOf(c.classification)) {
      header.append(h("p", { class: "info-box small" }, `Treated as ${known}: the project, a document or an attachment that this conversation is based on needs that protection.`));
    }
    if (c.grounding === "strict") {
      header.append(h("details", { class: "info-box", open: !c.messages.length }, h("summary", {}, h("strong", {}, "Strict answers are experimental.")), MODES.find((x) => x.value === "strict").hint));
    }
    if (prov && prov.kind === "simulated") {
      header.append(h("p", { class: "info-box" }, "Simulated provider: responses are generated offline and are not real model output."));
    }
    // Not read out by itself: an answer comes in hundreds of pieces. It is said once, when it is complete (see runStream).
    this.list = h("div", { class: "messages", role: "log", "aria-live": "off", "aria-label": "Messages" });
    for (const m of c.messages) this.list.append(this.messageEl(m));
    this.sources = h("aside", { class: "sources", hidden: true });
    const last = c.messages.at(-1), no = this.refused && this.refused.id === c.id ? this.refused : null;
    // A message that the server did not store is in the field below. One that it did store may even have an answer by now.
    const stored = no && (no.content === undefined || isStored(c, no));
    if (last && last.role === "user") {
      this.list.append(h("div", { class: "msg warn-box small wrap-any" }, stored ? `Not answered: ${no.why}` : "This message has no answer.", " ",
        h("button", { class: "link", onclick: () => this.regenerate() }, "Try again")));
    }
    if (no && !stored && !(c.searching || []).includes(no.request)) this.list.append(h("div", { class: "msg warn-box small wrap-any" }, `Your last message was not taken: ${no.why}. It is in the field below.`));
    const omitted = last && last.role === "assistant" ? ((last.routing || {}).prompt || {}).history_omitted : 0;
    if (omitted && c.mode === "chat") {
      this.list.append(h("div", { class: "msg info-box small" }, `The model did not see the first ${omitted} messages: they no longer fit. `,
        h("button", { class: "link", onclick: () => this.summary() }, c.summary ? "Renew the summary" : "Send a summary of them instead")));
    }
    const input = h("textarea", { rows: 3, placeholder: "Message… (Enter to send, Shift+Enter for a new line)", "aria-label": "Message" });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); this.send(); }
    });
    input.addEventListener("input", () => { clearTimeout(this.keeping); this.keeping = setTimeout(() => this.keep(), 400); });
    input.addEventListener("paste", (e) => { const f = [...(e.clipboardData || {}).files || []]; if (f.length) { e.preventDefault(); this.attachFiles(f); } });
    this.input = input;
    const fileInput = h("input", { type: "file", multiple: true, hidden: true, onchange: async () => { await this.attachFiles([...fileInput.files]); fileInput.value = ""; } });
    this.sending = h("div", { class: "attachments" });
    this.attachList = h("div", { class: "attachments" });
    this.sendBtn = h("button", { class: "primary", onclick: () => this.send() }, "Send");
    this.cancelBtn = h("button", { class: "danger", hidden: true, onclick: () => this.cancel() }, "Stop");
    this.fits = h("div", { class: "small", role: "status" });
    const composer = h("div", { class: "composer", ondragover: (e) => { if ([...e.dataTransfer.types].includes("Files")) { e.preventDefault(); composer.classList.add("drop"); } },
      ondragleave: () => composer.classList.remove("drop"), ondrop: (e) => { composer.classList.remove("drop"); if (e.dataTransfer.files.length) { e.preventDefault(); this.attachFiles([...e.dataTransfer.files]); } } },
      this.sending, this.attachList, this.fits, input,
      h("div", { class: "row" }, h("button", { onclick: () => fileInput.click(), title: "Attach files or screenshots. You can also drop files here or paste a picture." }, "Attach"), fileInput,
        h("button", { onclick: () => openResearch(this), title: "Excerpts from web pages: enter one yourself, or approve a question to a search service" }, "From the web"),
        h("span", { class: "spacer" }), this.cancelBtn, this.sendBtn));
    root.append(h("div", { class: "chat" }, header, h("div", { class: "chat-body" }, this.list, this.sources), composer));
    const draft = draftOf(this.drafts.get(c.id) || readDraft(c.id), c); // what was sent from another conversation stands in the draft of that one
    this.unsent = draft.sending;
    this.changing = draft.edit || null;
    input.value = draft.text;
    this.pendingAttachments = draft.files;
    this.renderAttachments();
    const old = this.changing && c.messages.find((m) => m.id === this.changing.id);
    if (!old) this.changing = null; else if (!(c.searching || []).includes(this.changing.request)) this.edit(old, this.changing.text, this.changing.files, false);
    if (same && focus) { // after the field for changing a question was opened again: whoever writes the next question goes on writing that
      const again = [...root.querySelectorAll("[aria-label]")].find((e) => e.getAttribute("aria-label") === focus);
      if (again) again.focus({ preventScroll: true });
      if (again && caret && again.localName === "textarea") again.setSelectionRange(...(again === input && draft.at) || caret);
    }
    this.keep();
    if (this.lost) this.setBusy(false);
    if (same && place) { this.list.scrollTop = place[0]; if (place[1]) this.root.closest(".layout").scrollTop = place[1]; } else this.scroll();
  }

  /** What is typed now, for the next drawing and for a reload. */
  keep() {
    if (!this.drawn || !this.input) return;
    const draft = { text: this.input.value, files: this.pendingAttachments, at: [this.input.selectionStart, this.input.selectionEnd],
      sending: this.unsent && this.unsent.id === this.drawn ? this.unsent : null, edit: this.changing };
    this.drafts.set(this.drawn, draft);
    keepDraft(this.drawn, draft);
  }

  /** Is the end of the conversation in sight? Only then the page follows an answer that is being written. */
  atEnd() {
    const near = (e) => !e || e.scrollHeight - e.scrollTop - e.clientHeight < 60;
    return near(this.list) && near(this.root.closest(".layout"));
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
      m.stored === false ? badge("not stored yet", "warn") : null,
      h("span", { class: "muted small" }, fmtTime(m.created_at)));
    const stored = !String(m.id).startsWith("pending");
    const actions = h("div", { class: "msg-actions" },
      h("button", { class: "link", onclick: () => copyText(m.content || "") }, "Copy"));
    if (m.role === "assistant") {
      if ((m.citations || []).length || (m.grounding && m.grounding.mode !== "general")) actions.append(h("button", { class: "link", onclick: () => showSources(null) }, `Sources (${(m.citations || []).length})`));
      if (["interrupted", "error", "cancelled", "complete"].includes(m.status) && this.conv.messages.findLast((x) => x.role === "assistant") === m) {
        actions.append(h("button", { class: "link", title: "The present answer is kept as an earlier version", onclick: () => this.regenerate(waiting(m)) }, m.status === "complete" ? "Regenerate" : "Retry"));
      }
      if (this.onPatchFromMessage && m.status === "complete") {
        actions.append(h("button", { class: "link", title: "Turn file edits in this answer into a patch proposal (not applied)", onclick: () => this.onPatchFromMessage(m) }, "Propose patch"));
      }
    } else if (stored) {
      actions.append(h("button", { class: "link", title: "Change this message and send it again", onclick: () => this.edit(m) }, "Edit"));
      if (m.versions) actions.append(h("button", { class: "link", onclick: () => this.versions(m) }, `Earlier versions (${m.versions})`));
    }
    if (stored) {
      actions.append(menu("More", [
        { label: "Continue from here in a new conversation", run: () => this.fork(m.id) },
        this.conv.project_id ? { label: "Save to the project memory", run: () => this.remember(m) } : null,
        { label: m.role === "user" ? "Delete with its answer" : "Delete", danger: true, run: () => this.removeMessage(m) },
      ], { title: "More about this message" }));
    }
    const err = m.error ? h("div", { class: "error small" }, m.error) : null;
    const attach = (m.attachments || []).length ? h("div", { class: "attachments" }, m.attachments.map((a) => fileChip(a, null, this.onOpenFile))) : null;
    const cut = (m.routing || {}).finish_reason === "length"
      ? h("div", { class: "warn-box small" }, ((m.routing || {}).prompt || {}).answer_cut_to ? "This answer was cut off because the window of the model is full: the question, its passages and the conversation left no more room. Ask in a new conversation, or choose a model with a larger window."
        : "This answer was cut off at the output limit. Raise \"Max output tokens\" in Settings to get all of it.") : /filter|safety|recitation|prohibit|blocklist|abort/.test((m.routing || {}).finish_reason || "")
        ? h("div", { class: "warn-box small" }, `The provider ended this answer itself and gives "${m.routing.finish_reason}" as the reason. It may be incomplete.`) : null;
    const brought = (m.routing || {}).imported_batch;
    const imported = !brought ? null : brought.other_model
      ? h("div", { class: "warn-box small wrap-any" }, `Imported from a notebook. It was written by ${brought.model}, not by the model you asked for.`)
      : h("div", { class: "small" }, badge("imported from a notebook", "muted"));
    const job = waiting(m), over = Object.entries((m.routing || {}).passed_over || {});
    const instead = m.role === "assistant" && m.provider_id && over.length
      ? h("div", { class: "warn-box small wrap-any" }, `Answered by ${nameOf(m.provider_id)}, which this conversation names as a fallback. ${over.map(([id, why]) => `${nameOf(id)} was not used: ${why}`).join(". ")}`) : null;
    const carry = job ? jobActions(job, () => this.open(this.conv.id).catch(errorToast)) : null;
    const grounding = m.role === "assistant" && m.status !== "streaming" ? summary(m, () => showSources(null)) : null;
    const node = h("article", { class: `msg ${m.role}`, dataset: { id: m.id } }, meta, attach, body, carry, instead, imported, cut, err, m.role === "assistant" ? basisLine(m, () => showSources(null)) : null, grounding, actions);
    node._msg = m;
    node._body = body;
    return node;
  }

  showSources(m, n) { renderEvidence(this.sources, m, n); }

  /** Change an earlier question in its place. ``text`` and ``given``: what was typed and attached before the conversation was drawn again.
   * ``now``: somebody has just pressed Edit and wants to write here. */
  edit(m, text = m.content, given = m.attachments || [], now = true) {
    const node = [...this.list.children].find((x) => x.dataset.id === m.id);
    if (!node || this.abort) return;
    const at = this.conv.messages.indexOf(m), after = this.conv.messages.length - at - 1;
    const field = h("textarea", { rows: Math.min(12, text.split("\n").length + 1), "aria-label": "Change the message", value: text });
    let files = [...given], later = 0;
    const note = () => { this.changing = { id: m.id, text: field.value, files }; clearTimeout(later); later = setTimeout(() => this.keep(), 400); };
    const chips = h("div", { class: "attachments" });
    const draw = () => clear(chips).append(...files.map((f) => fileChip(f, () => { files = files.filter((x) => x !== f); draw(); note(); }, this.onOpenFile)));
    draw();
    field.addEventListener("input", note);
    this.changing = { id: m.id, text, files };
    const close = () => { this.changing = null; this.keep(); node.replaceWith(this.messageEl(m)); };
    const send = async () => {
      const content = field.value.trim();
      if (!content || this.abort) return;
      if (this.updating && !(await this.updating)) return;
      if (!(await this.mayAskAgain())) return;
      this.changing = { id: m.id, text: content, files, request: nameRequest() };
      this.keep();
      for (const x of [...this.list.children]) if (x === node || node.compareDocumentPosition(x) & Node.DOCUMENT_POSITION_FOLLOWING) x.remove();
      this.list.append(this.messageEl({ ...m, id: "pending-user", content, attachments: files }));
      if (await this.runStream("POST", `/api/messages/${m.id}/edit`, { content, ...along(files), ...this.requestOptions(), request_id: this.changing.request })) this.changing = null;
    };
    field.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); close(); } if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send(); });
    clear(node).append(chips, field,
      h("p", { class: "small muted" }, `${after ? `What follows (${after} message${after > 1 ? "s" : ""}) was an answer to the old text. It is set aside together with it` : "The old text is kept"} and can be read under "Earlier versions". To keep both, continue in a new conversation instead.`),
      h("div", { class: "row" }, h("button", { class: "primary", onclick: send }, "Send again"), h("button", { onclick: close }, "Cancel")));
    if (now) field.focus();
  }

  async versions(m) {
    try {
      const all = await get(`/api/messages/${m.id}/versions`);
      let left = false;
      await modal("Earlier versions", h("div", {}, h("p", { class: "small muted" }, "These are not part of the conversation any more and are not sent to a model."),
        all.map((v, i) => h("details", { open: i === 0 }, h("summary", {}, `Until ${fmtTime(v.replaced_at)}: ${v.messages[0].content.slice(0, 80)}`),
          v.messages.map((x) => h("article", { class: `msg ${x.role}` }, h("div", { class: "msg-meta" }, h("span", { class: "role" }, x.role === "user" ? "You" : [x.provider_id, x.model].filter(Boolean).join(" / ") || "Application"),
            x.status !== "complete" ? statusBadge(x.status) : null, h("span", { class: "muted small" }, fmtTime(x.created_at))),
          h("div", { class: "msg-body" }, renderMarkdown(x.content || "")), basisLine(x, () => {}),
          h("div", { class: "msg-actions" }, h("button", { class: "link", onclick: () => { left = true; this.fork(x.id); } }, "Continue from here in a new conversation"))))))));
      return left;
    } catch (e) { errorToast(e); return false; }
  }

  async fork(messageId) {
    try {
      const c = await post(`/api/messages/${messageId}/fork`);
      if (this.compact) await this.open(c.id); else location.hash = `#/chat/${c.id}`;
      this.root.dispatchEvent(new CustomEvent("conversations-changed", { bubbles: true }));
      toast("A new conversation goes on from there. The old one is unchanged.");
    } catch (e) { errorToast(e); }
  }

  /** Only what a person has read and confirmed becomes part of the memory. */
  async remember(m) {
    const marked = String(window.getSelection() || "").trim();
    const pid = this.conv.project_id;
    try {
      const { kinds } = await get(`/api/projects/${pid}/memory`);
      const kind = select(Object.entries(kinds).map(([value, label]) => ({ value, label })), "decision", { "aria-label": "Kind" });
      const text = h("textarea", { rows: 6, value: (marked && m.content.includes(marked.slice(0, 40)) ? marked : m.content).slice(0, 1500) });
      await modal("Save to the project memory", h("div", {},
        h("p", { class: "small" }, "Shorten it to one statement that is true. It is given to models as something that you have confirmed, in every conversation and agent run of this project."),
        m.role === "assistant" ? h("p", { class: "warn-box small" }, "A model wrote this. Check it before you confirm it.") : null,
        h("label", {}, "Kind", kind), h("label", {}, "Statement", text)),
      [{ label: "Confirm and save", class: "primary", run: async () => { await post(`/api/projects/${pid}/memory`, { kind: kind.value, text: text.value }); toast("Saved. You can change it under Agent, Project memory.", "ok"); return true; } }]);
    } catch (e) { errorToast(e); }
  }

  async removeMessage(m) {
    const user = m.role === "user", versions = m.versions ? ` and its earlier versions (${m.versions})` : "";
    if (!(await confirmDialog("Delete message", user ? `Delete this message, its answer${versions}? What was attached to it goes as well, unless another message uses it, and so does a summary that covers it. What was said later stays, even where it refers to it.` : "Delete this answer?", "Delete", true))) return;
    try { deleted(await del(`/api/messages/${m.id}`), ""); await this.open(this.conv.id); } catch (e) { errorToast(e); }
  }

  async move() {
    const c = this.conv;
    const to = select([{ value: "", label: "No project" }, ...state.projects.map((p) => ({ value: p.id, label: `${p.name} (${p.classification})` }))], c.project_id || "", { "aria-label": "Project" });
    const r = await modal("Move to a project", h("div", {}, h("label", {}, "Project", to),
      h("p", { class: "small muted" }, "In a project, answers can use its documents and its memory. The protection of the data only ever becomes stricter by moving, never weaker.")),
    [{ label: "Move", value: "ok", class: "primary" }]);
    if (r === "ok") { await this.update({ project_id: to.value || null }); this.root.dispatchEvent(new CustomEvent("conversations-changed", { bubbles: true })); }
  }

  /** Every word that the model would get for what stands in the field now. Nothing is sent for it. */
  async preview() {
    const text = this.input.value.trim();
    if (!text) { toast("Type a message first. Then you can look at what would be sent with it."); return; }
    try {
      const p = await post(`/api/conversations/${this.conv.id}/preview`, { content: text, ...along(this.pendingAttachments), ...this.requestOptions() });
      await modal("What would be sent", h("div", {},
        p.answer !== null ? h("p", { class: "info-box small" }, `No model would be asked. The application would answer: ${p.answer}`)
          : h("p", { class: "small" }, "To ", h("strong", {}, `${nameOf(p.provider_id)} / ${p.model || "its default model"}`), ", as ", badge(p.classification), ". Nothing has been sent.",
            p.fallbacks.length ? ` If it fails before it answers, to ${p.fallbacks.map(nameOf).join(", ")}.` : ""),
        p.note ? h("p", { class: "info-box small" }, p.note) : null, roomView(p.info),
        p.messages.map((x) => h("details", { open: p.messages.length < 4 }, h("summary", {}, { system: "Instructions", user: "You", assistant: "Earlier answer" }[x.role] || x.role), h("pre", { class: "snippet tall" }, x.content)))));
    } catch (e) { errorToast(e); }
  }

  async summary() {
    const c = this.conv, url = `/api/conversations/${c.id}/summary`;
    const write = async () => { await post(url); return true; };
    const text = c.summary ? h("textarea", { rows: 12, value: c.summary.text, "aria-label": "Summary" }) : null;
    const r = await modal("Summary of the beginning", h("div", {},
      h("p", { class: "small" }, "A summary is sent instead of the first messages, so that a long conversation still fits. Nothing is deleted. It can leave out or distort something: read it."),
      c.summary ? h("p", { class: "small muted" }, `Stands for ${c.summary.message_ids.length} messages. ${c.summary.simulated ? "Simulated text" : `Written by ${nameOf(c.summary.provider_id)} / ${c.summary.model}`}${c.summary.edited ? ", changed by you" : ""}, ${fmtTime(c.summary.updated_at)}.`)
        : h("p", { class: "small" }, "The model of this conversation is asked for it. That is one more request, with its cost."), text),
    [c.summary ? { label: "Save", class: "primary", value: "saved", run: async () => { await put(url, { text: text.value }); return true; } } : null,
      { label: c.summary ? "Write it again" : "Ask for a summary", class: c.summary ? "" : "primary", value: "written", run: write },
      c.summary ? { label: "Remove", class: "danger", value: "removed", run: async () => { await del(url); return true; } } : null].filter(Boolean));
    if (r) { await this.open(c.id); if (r === "written") await this.summary(); }
  }

  /** The provider may have been paid for an answer that never came. */
  async mayAskAgain() {
    const last = this.conv.messages.findLast((m) => m.role === "assistant"), p = state.providers.find((x) => x.id === this.conv.provider_id);
    if (!last || !["interrupted", "error", "cancelled"].includes(last.status) || !p || p.cost_rule !== "may_cost") return true;
    return confirmDialog("Ask again?", `${p.display_name} may have charged for the answer that did not finish. Asking again is a new request.`, "Ask again");
  }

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
    if (!(await confirmDialog("Delete conversation", `Delete "${this.conv.title}" and all its messages? What was attached to it goes as well. An answer that is being written is stopped.`, "Delete", true))) return;
    try {
      deleted(await del(`/api/conversations/${this.conv.id}`), "");
      this.drafts.delete(this.conv.id);
      this.drawn = null;
      sessionStorage.removeItem(DRAFT + this.conv.id);
      this.wanted = {};
      if (this.abort) this.abort.abort();
      this.conv = null;
      this.render();
      this.root.dispatchEvent(new CustomEvent("conversations-changed", { bubbles: true }));
    } catch (e) { errorToast(e); }
  }

  async attachFiles(files) {
    const c = this.conv;
    await sendFiles(files, { conversation_id: c.id, project_id: c.project_id, kind: "attachment" }, this.sending, (rec) => {
      if (this.drawn === c.id) { this.pendingAttachments.push(rec); this.renderAttachments(); this.keep(); return; }
      const draft = this.drafts.get(c.id) || readDraft(c.id) || { text: "", files: [] }; // the user went on to another conversation meanwhile
      draft.files.push(rec);
      this.drafts.set(c.id, draft);
      keepDraft(c.id, draft);
    });
  }

  renderAttachments() {
    clear(this.attachList).append(...this.pendingAttachments.map((a) => fileChip(a, () => {
      this.pendingAttachments = this.pendingAttachments.filter((x) => x !== a);
      this.renderAttachments();
      this.keep();
    }, this.onOpenFile)));
    if (this.pendingAttachments.some((a) => a.workspace)) this.attachList.append(h("span", { class: "small muted" }, "goes along with every message until you remove it"));
    const t = this.conv.target, pictures = this.pendingAttachments.some(isImage);
    clear(this.fits);
    if (pictures && t && !t.vision) this.fits.append(h("p", { class: "warn-box" }, `${t.model || "The model of this provider"} is not known to accept pictures, so this message would be refused. Choose another model, or remove the picture. The application itself does not read what is in it.`));
  }

  /** An excerpt from the web goes along with the next question, or no longer does. */
  webExcerpt(x, along = true) {
    const others = this.pendingAttachments.filter((a) => !(a.web && a.id === x.id));
    if (along && others.filter((a) => a.web).length >= 8) { toast("At most 8 excerpts go along with a message.", "warn"); return false; }
    this.pendingAttachments = along ? [...others, { web: true, id: x.id, filename: x.title, url: x.url, size: x.text.length }] : others;
    this.renderAttachments();
    this.keep();
    return true;
  }

  /** Lines of a file of the project, or all of it, that the next questions are about. */
  about(file) {
    const same = (a) => a.workspace && a.filename === file.filename && a.start === file.start && a.end === file.end;
    if (this.pendingAttachments.filter((a) => a.workspace).length >= 8) { toast("At most 8 files go along with a message. Remove one first.", "warn"); return; }
    if (!this.pendingAttachments.some(same)) this.pendingAttachments.push({ workspace: true, id: "", ...file });
    this.renderAttachments();
    this.keep();
    this.input.focus();
  }

  setBusy(busy) {
    if (this.sendBtn) { this.sendBtn.hidden = busy; this.sendBtn.disabled = !!this.lost; }
    if (this.cancelBtn) {
      if (!busy && document.activeElement === this.cancelBtn) this.input.focus({ preventScroll: true });
      this.cancelBtn.hidden = !busy;
    }
  }

  async send() {
    const id = this.conv.id;
    if (this.updating && !(await this.updating)) return;
    if (!this.conv || this.conv.id !== id) return;
    const input = this.input, content = input.value.trim();
    if (!content || this.abort || this.lost) return;
    if (this.sending.querySelector("progress")) { toast("A file is still on its way. Send the message when it has arrived.", "warn"); return; }
    input.value = "";
    const c = this.conv;
    const userMsg = { id: "pending-user", role: "user", content, created_at: Date.now() / 1000, status: "complete",
      attachments: this.pendingAttachments };
    this.list.append(this.messageEl(userMsg));
    const body = { content, ...along(this.pendingAttachments), ...this.requestOptions(), request_id: nameRequest() };
    // Refused, stopped, or no answer: what the server has not stored goes back into the field when the conversation is drawn again.
    this.unsent = { id: c.id, request: body.request_id, content, files: this.pendingAttachments.filter((a) => !a.workspace), before: c.messages.map((m) => ({ id: m.id })) };
    this.pendingAttachments = this.pendingAttachments.filter((a) => a.workspace); // the next question is probably about the same lines
    this.renderAttachments();
    this.keep();
    await this.runStream("POST", `/api/conversations/${c.id}/messages`, body);
  }

  // Per-request options from the conversation settings; shared by Send and Retry so they cannot drift apart.
  requestOptions() {
    const s = this.conv.settings;
    return { fallbacks: s.fallbacks || [], params: s.params || undefined,
      local_only: !!s.local_only };
  }

  async regenerate(job = null) {
    if (this.abort) return;
    if (!(await this.mayAskAgain())) return;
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
    const id = this.conv.id, before = this.conv.messages, wanted = this.wanted;
    let taken = false;
    this.requestId = body ? body.request_id || nameRequest() : null;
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
      const follow = this.atEnd();
      clear(node._body).append(renderMarkdown(assistant.content, { onCitation: (n) => this.showSources(assistant, n) }));
      if (follow) this.scroll();
    };
    try {
      await stream(method, path, body && { ...body, request_id: this.requestId }, (ev) => {
        if (!taken && this.unsent && this.unsent.request === this.requestId) { this.unsent = null; this.keep(); } // the server has stored it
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
          if (ev.stored === false) toast("The answer could not be stored: the server's storage does not take it at present. Copy it if you need it. It is stored later if the server runs on and there is room again.", "error", 15000);
        }
      }, this.abort.signal);
    } catch (e) {
      if (e.name !== "AbortError") {
        // A message that was not taken is shown with its reason in the conversation; a second notice would only cover something.
        if (e instanceof ApiError && !(!taken && path.endsWith("/messages") && this.conv && this.conv.id === id)) errorToast(e);
        // Answered: it is not on its way any more. But a proxy that lost patience knows nothing about that, and a server whose storage failed half way
        // may have the message: ``reopen`` looks, as it does after a lost connection.
        if (!taken && e instanceof ApiError && !e.away && !["partial", "unknown"].includes(e.outcome) && this.unsent) this.unsent.request = null;
        if (!taken) this.refused = { id, why: e.message.replace(/\.$/, ""), content: body && body.content, before, request: this.requestId };
      }
    } finally {
      this.abort = null;
      this.streamingId = this.requestId = null;
      this.setBusy(false);
      if (raf) cancelAnimationFrame(raf);
      await refreshProviders(); // what has just been seen of the provider is shown above the conversation
      if (this.conv && this.wanted === wanted) { // otherwise another conversation was chosen
        await this.reopen(this.conv.id);
        const said = this.list && [...this.list.querySelectorAll(".msg.assistant .msg-body")].at(-1);
        if (taken && said) announce(`Answer${assistant.status === "complete" ? "" : ", not complete"}: ${said.textContent}`);
      }
      this.root.dispatchEvent(new CustomEvent("conversations-changed", { bubbles: true }));
    }
    return taken;
  }

  /** Draw the conversation as the server has it. Without a connection, wait for one: an answer goes on being written there, and whether the
   * last message arrived can only be said once the server is asked. Nothing is sent a second time by itself. */
  async reopen(id) {
    const wanted = this.wanted;
    let note = null;
    for (let wait = 1000; ; wait = Math.min(wait * 2, 15_000)) {
      try { this.lost = false; await this.open(id); return; } catch (e) {
        // A proxy whose server is away, for example while it starts again, is no answer either.
        if ((e instanceof ApiError && !e.away) || this.gone) { if (!this.gone) errorToast(e); return; }
        this.lost = true;
        this.setBusy(false);
        if (!note && this.list) { note = h("div", { class: "msg warn-box small", role: "status" }, "No connection to AIRAG. An answer that was begun goes on being written there; this page shows it as soon as the connection is back."); this.list.append(note); this.scroll(); }
      }
      await pause(wait);
      if (this.gone || !this.conv || this.conv.id !== id || (wanted && this.wanted !== wanted && !this.lost)) return;
    }
  }

  async cancel() {
    const id = this.streamingId;
    this.refused = null; // whoever stops it knows why there is no answer
    try {
      if (id) await post(`/api/messages/${id}/cancel`);
      else if (this.requestId && this.conv) await post(`/api/conversations/${this.conv.id}/withdraw`, { request_id: this.requestId }); // it has no answer yet that could be stopped
    } catch (e) { errorToast(e); }
    if (this.abort) this.abort.abort();
  }

  destroy() { this.keep(); this.gone = true; if (this.abort) this.abort.abort(); }
}

// ---------------------------------------------------------------------------------------------
let panel = null;
let reloadList = null;

/** ``hash``: the address this page was opened with. After a wait the bar can already name another page, and its parts are not ours. */
export async function mount(view, hash = location.hash) {
  const current = drawing(view);
  await Promise.all([refreshProviders(), refreshProjects()]);
  if (!current()) return;
  const projSel = select([{ value: "", label: "All conversations" }, { value: "none", label: "No project" },
    ...state.projects.map((p) => ({ value: p.id, label: `Project: ${p.name}` }))], sessionStorage.getItem("chat.project") || "", { "aria-label": "Conversations of" });
  const search = h("input", { type: "search", placeholder: "Search titles and messages…", "aria-label": "Search conversations" });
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
  let asked = 0;
  async function loadList() {
    const pid = projSel.value, words = search.value.trim(), mine = ++asked;
    const q = new URLSearchParams({ mode: "chat", ...(pid && pid !== "none" ? { project_id: pid } : {}), ...(words ? { q: words } : {}) });
    let convs = [];
    try { convs = await get(`/api/conversations?${q}`); } catch (e) { if (e instanceof ApiError) errorToast(e); return; }
    if (!panel || !current() || mine !== asked) return;
    if (pid === "none") convs = convs.filter((c) => !c.project_id);
    clear(list);
    if (!convs.length) list.append(h("li", { class: "muted small empty-list" }, words ? "Nothing was found." : "No conversations yet."));
    const day = (c) => { const d = (Date.now() / 1000 - c.updated_at) / 86400; return c.pinned_at ? "Pinned" : d < 1 ? "Last 24 hours" : d < 7 ? "Last 7 days" : d < 30 ? "Last 30 days" : "Older"; };
    let group = null;
    for (const c of convs) {
      if (day(c) !== group) { group = day(c); list.append(h("li", { class: "group", role: "presentation" }, group)); }
      list.append(h("li", { class: panel.conv && panel.conv.id === c.id ? "active" : "" },
        h("a", { href: `#/chat/${c.id}`, title: c.title }, c.title),
        h("div", { class: "muted small" }, fmtTime(c.updated_at), " · ", c.classification, c.project_name && !pid ? ` · ${c.project_name}` : ""),
        c.found ? h("div", { class: "small found" }, c.found.text) : null));
    }
  }
  let typing = 0;
  projSel.addEventListener("change", () => { sessionStorage.setItem("chat.project", projSel.value); panel.projectId = projSel.value && projSel.value !== "none" ? projSel.value : null; loadList(); });
  search.addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(loadList, 200); });
  panel.projectId = projSel.value && projSel.value !== "none" ? projSel.value : null;
  main.addEventListener("conversations-changed", loadList);
  view.append(h("div", { class: "layout" },
    h("aside", { class: "sidebar" },
      h("button", { class: "primary block", onclick: async () => {
        try { const c = await panel.newConversation(); location.hash = `#/chat/${c.id}`; loadList(); } catch (e) { errorToast(e); }
      } }, "New conversation"),
      projSel, newProject, search, list), main));
  reloadList = loadList;
  const id = hash.split("/")[2];
  await panel.open(id || null).catch(errorToast);
  await loadList();
}

// Called by the router for hash changes within the chat view (e.g. #/chat/<id>) instead of a full remount. An answer that is arriving goes on
// being written on the server when another conversation is chosen, and is shown again when one comes back.
export async function onRoute(hash) {
  if (!panel) return false;
  const id = hash.split("/")[2] || null;
  if ((panel.conv && panel.conv.id) !== id) {
    await panel.open(id).catch(errorToast);
    // Whoever opened a conversation wants to read or to write; on a touch screen the keyboard would cover it.
    if (panel && panel.input && id && !window.matchMedia("(pointer: coarse)").matches) panel.input.focus({ preventScroll: true });
  }
  if (reloadList) await reloadList();
  return true;
}

export function unmount() { if (panel) panel.destroy(); panel = null; reloadList = null; }

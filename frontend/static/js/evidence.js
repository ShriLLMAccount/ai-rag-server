// How an answer relates to its sources: summary line, statement check, retrieved passages, diagnostics.
import { badge, clear, fmtTime, h } from "./ui.js";

export const MODES = [
  { value: "general", label: "General chat", hint: "Your documents are not used." },
  { value: "assisted", label: "Assisted", hint: "Uses your documents and the model's general knowledge. Statements found in the documents are marked." },
  { value: "strict", label: "Strict (experimental)", hint: "Only statements confirmed in your documents are shown. The check compares words and facts, it does not understand them: right answers are often withheld, above all from small models, and a wrong one can pass." },
];

const REASONS = {
  no_project: "no project", no_documents: "no indexed documents", no_results: "nothing related found",
  not_mentioned: "the documents never mention it", model_abstained: "the passages do not state it",
  nothing_supported: "the draft could not be confirmed", off_topic: "the passages are about something else",
  verification_failed: "the check failed",
};
const CLAIM = {
  supported: ["ok", "confirmed"], uncertain: ["warn", "uncertain"], unsupported: ["error", "not in the documents"],
  not_a_claim: ["muted", "not checked"],
};
const STATE = {
  moved: ["info", "document changed or renamed, passage unchanged"], changed: ["warn", "passage changed since this answer"],
  deleted: ["warn", "document no longer in the project"], unknown: ["muted", "older answer: no stored copy to compare"],
};

const count = (g, status) => (g.claims || []).filter((c) => c.status === status).length;

/** Every citation the server found in the answer: `[number, state, start, end]`. `undefined`: not checked. */
export function citationStates(g) {
  const states = g && g.markers && g.markers.states;
  return states && states.every((s) => s.length === 4) ? states : undefined;
}

/** What the answer was checked against: with excerpts from the web, "your documents" would be wrong. */
function checkedAgainst(m) {
  const web = (m.citations || []).some((c) => c.kind === "web"), own = (m.citations || []).some((c) => c.kind !== "web");
  return !web ? "your documents" : own ? "your documents or the web excerpts" : "the web excerpts";
}

/** One line under an answer. `null` when there is nothing to say (general chat, user messages, old answers). */
export function summary(m, onOpen) {
  const g = m.grounding;
  if (!g || g.mode === "general") return null;
  const ok = count(g, "supported");
  const total = ok + count(g, "uncertain") + count(g, "unsupported");
  const held = (g.withheld || []).length;
  const old = (g.notices || []).some((n) => n.kind === "outdated" && n.used);
  const why = REASONS[g.reason] || "", from = checkedAgainst(m);
  const states = {
    answered: ["ok", "Confirmed", "every statement was found in your documents"],
    partial: ["warn", "Partly confirmed", held ? `${held} statement${held > 1 ? "s" : ""} withheld` : "part of the question is not covered"],
    quoted: ["warn", "Closest passage", why], abstained: ["muted", "Not answered", why],
    supported: [ok === total ? "ok" : "info", "Checked", `${ok} of ${total} statements found in ${from}`],
    mixed: ["warn", "Checked", `${ok} of ${total} statements found in ${from}`],
    unsupported: ["warn", `Not from ${from}`, total ? "no statement could be confirmed" : "there was nothing to check"],
    no_sources: ["warn", "Not from your documents", "nothing related was found"],
    pending: ["muted", "Not checked yet", "the answer is checked when the result is imported"],
    check_failed: ["warn", "Not checked", "the check failed"], not_checked: ["muted", "Not checked", "the answer did not finish"],
  };
  const [kind, label, detail] = states[g.outcome] || ["muted", g.outcome, ""];
  const disagree = (g.conflicts || []).length > 0;
  return h("div", { class: "grounding small", dataset: { outcome: g.outcome } },
    badge(`${g.mode === "strict" ? "Strict (experimental)" : g.mode === "web" ? "From the web" : "Assisted"}: ${label}`, disagree && kind === "ok" ? "warn" : kind), h("span", { class: "muted" }, detail),
    disagree ? badge("documents disagree", "warn") : null,
    old ? badge("uses an outdated document", "warn") : null,
    h("button", { class: "link", onclick: onOpen }, "Details"));
}

const SHOWN = { documents: ["passage from documents", "passages from documents"], source_code: ["passage from source code", "passages from source code"],
  attachment: ["attached file", "attached files"], web: ["excerpt from the web", "excerpts from the web"],
  memory: ["entry of the project memory", "entries of the project memory"], summary: ["summary of earlier messages", "summaries"] };

/** What an answer is based on: what the model was shown is a fact, that it kept to it is not. */
export function basisLine(m, onOpen) {
  const b = m.basis;
  if (!b || m.status === "streaming") return null;
  if (b.by === "application") return h("div", { class: "basis small" }, badge("Application", "muted"), " No model was asked.");
  const shown = Object.entries(b.shown).map(([k, n]) => `${n} ${SHOWN[k][n === 1 ? 0 : 1]}`);
  const missing = ((m.routing || {}).retrieval || {}).pending_documents || 0;
  const own = b.own_knowledge ? (shown.length ? " and the model's own knowledge" : "The model's own knowledge; none of your documents were shown to it") : "";
  return h("div", { class: "basis small" }, b.simulated ? [badge("Simulated", "warn"), " No real model was asked. "] : null,
    shown.length || own ? h("span", { class: "muted" }, "Based on: ") : null,
    shown.length ? h("button", { class: "link", onclick: onOpen }, shown.join(", ")) : null, h("span", { class: "muted" }, own),
    missing ? [" ", badge(`${missing} new or changed file${missing === 1 ? "" : "s"} not searched yet`, "warn")] : null);
}

function where(c) {
  const at = c.start_line ? `lines ${c.start_line}-${c.end_line}` : (c.page ? `page ${c.page}` : "");
  return [h("code", {}, c.path), " ", h("span", { class: "muted small" }, at)];
}

/** A date as the service gives it, without a time of day that says nothing. */
export const dated = (x) => x.published.replace(/^(\d{4}-\d\d-\d\d)T[\d:.]+(Z|[+-]\d\d:?\d\d)?$/, "$1");

/** Where an excerpt from the web comes from, as far as anybody knows. The date of a page is what the service or the page says. */
export function webOrigin(x) {
  return [x.url, x.service ? `excerpt from ${x.service}` : "copied out of the page by you", `${x.service ? "found" : "entered"} ${fmtTime(x.retrieved_at)}`, x.published ? `dated ${dated(x)}` : null].filter(Boolean).join(" · ");
}

function claimEl(c) {
  const [kind, label] = CLAIM[c.status] || CLAIM.not_a_claim;
  return h("div", { class: "claim" }, h("div", {}, badge(label, kind), " ", c.text),
    (c.sources || []).map((s) => h("blockquote", { class: "small" }, `[${s.n}] `, s.quote,
      s.lines ? h("span", { class: "muted" }, ` (line ${s.lines[0]})`) : null)),
    (c.issues || []).map((i) => h("div", { class: "muted small" }, i)));
}

function section(title, open, ...children) {
  return h("details", { open }, h("summary", {}, title), ...children);
}

function sourceEl(c, g, highlighted) {
  const cited = ((g && g.markers && g.markers.valid) || []).includes(c.n);
  const confirms = ((g && g.claims) || []).some((x) => x.status === "supported" && (x.sources || []).some((s) => s.n === c.n));
  const notices = ((g && g.notices) || []).filter((x) => x.n === c.n);
  const state = STATE[c.state];
  return h("div", { class: `source ${highlighted ? "highlight" : ""}`, dataset: { n: c.n } },
    h("div", {}, badge(`[${c.n}]`), " ", ...(c.kind === "web" ? [badge("web", "info"), " ", h("a", { href: c.url, target: "_blank", rel: "noopener noreferrer" }, c.path)] : where(c)), " ",
      g ? (confirms ? badge("confirms a statement", "ok") : (cited ? badge("named by the model, not confirmed", "warn") : badge("found, not used", "muted"))) : null,
      state ? badge(state[1], state[0]) : null),
    c.kind === "attachment" ? h("div", { class: "muted small" }, "attached file") : null,
    c.kind === "web" ? h("div", { class: "muted small wrap-any" }, webOrigin(c)) : null,
    c.symbol ? h("div", { class: "muted small" }, `section or symbol: ${c.symbol}`) : null,
    c.now ? h("div", { class: "muted small" }, "now at ", ...where(c.now)) : null,
    notices.map((x) => h("div", { class: "warn-box small" }, x.kind === "outdated"
      ? `The document describes itself as not current: “${x.detail}”`
      : `Contains text addressed to an AI assistant. It was ignored as evidence: “${x.detail}”`)),
    c.text || c.snippet ? h("details", { open: highlighted }, h("summary", { class: "small" }, "Passage as given to the model"),
      h("pre", { class: "snippet" }, c.text || c.snippet)) : null);
}

function diagnostics(m) {
  const r = m.routing || {};
  const s = r.retrieval || {};
  const last = (r.attempts || []).at(-1) || {};
  const ms = (x) => (x === undefined || x === null ? null : (x >= 1000 ? `${(x / 1000).toFixed(1)} s` : `${Math.round(x)} ms`));
  const rows = [
    ["Answered by", r.answered_by === "application" ? "the application, without asking a model" : [m.provider_id, m.model].filter(Boolean).join(" / ")],
    ["Model as the provider names it", r.served_model && r.served_model !== m.model ? r.served_model : null],
    ["Not used", Object.entries(r.passed_over || {}).map(([id, why]) => `${id}: ${why}`).join("; ") || null],
    ["Imported from a notebook", r.imported_batch ? `the file says that it was written by ${r.imported_batch.model || "an unnamed model"}` : null],
    ["Search", s.mode ? `${s.mode}, ${s.found ?? "?"} passages found${s.with_previous_question ? ", together with your previous question" : ""}` : "not used"],
    ["Meaning-based search", s.mode ? (s.vector_skipped || (s.embedder_semantic ? "yes" : "no: the built-in embedder only compares words")) : null],
    ["Order of the passages", s.reranked ? `looked at again by ${s.reranked.by}: ${s.reranked.moved} of ${s.reranked.passages} moved, ${ms(s.reranked.ms)}` : s.rerank_skipped ? `as the search found them; the second look was left out: ${s.rerank_skipped}` : null],
    ["Found by keyword only", s.keyword_only_documents ? `${s.keyword_only_documents} documents, because the embedding model has not seen them; the code view says why` : null],
    ["Not in the index", s.pending_documents ? `${s.pending_documents} new or changed file(s) were not searched; update the index` : null],
    ["Index", s.outdated_documents ? `${s.outdated_documents} documents were indexed by an older version; update the index in the code view` : null],
    ["Project memory given to the model", (r.memory || []).map((e) => e.text).join(" · ") || null],
    ["Entries of the project memory left out", (r.prompt || {}).memory_left_out ? `${r.prompt.memory_left_out}, because there was no room. Shorter entries fit better` : null],
    ["Passages given to the model", (r.prompt || {}).sources], ["Passages found but not given", (r.prompt || {}).passages_left_out ? `${r.prompt.passages_left_out}: no room, or the same text once more` : null], ["Prompt size (estimate)", r.prompt && r.prompt.estimated_tokens ? `${r.prompt.estimated_tokens} of ${r.prompt.window} tokens` : null],
    ["Earlier messages left out", (r.prompt || {}).history_omitted || null], ["Notes", ((r.prompt || {}).notes || []).join("; ") || null],
    ["Search time", ms(s.ms)], ["First output after", ms(last.first_token_ms)], ["Model time", ms(last.ms)],
    ["Check time", ms((m.grounding || {}).ms)],
  ].filter(([, v]) => v !== null && v !== undefined && v !== "");
  return h("table", { class: "small diag" }, rows.map(([k, v]) => h("tr", {}, h("th", {}, k), h("td", {}, String(v)))));
}

/** Fill the side panel for message `m`; `n` is the source to highlight. */
const PARTS = { system: "instructions", memory: "project memory", summary: "summary of earlier messages", history: "earlier messages", sources: "passages", attachments: "attachments", question: "your message" };

/** How the room of a model was used. ``info``: from the server, all numbers are estimates. */
export function roomView(info) {
  if (!info || !info.window) return null;
  const parts = Object.entries(PARTS).filter(([k]) => (info.parts || {})[k]).map(([k, label]) => [k, label, info.parts[k]]);
  const total = Math.max(info.window, info.estimated_tokens + (info.answer_room || 0));
  return h("div", { class: "room" },
    h("div", { class: "room-bar", role: "img", "aria-label": `${info.estimated_tokens} of ${info.window} tokens` },
      parts.map(([k, label, n]) => h("span", { class: `part p-${k}`, title: `${label}: about ${n} tokens`, style: `width:${(100 * n) / total}%` })),
      info.answer_room ? h("span", { class: "part p-answer", title: `kept free for the answer: ${info.answer_room}`, style: `width:${(100 * info.answer_room) / total}%` }) : null),
    h("div", { class: "small muted" }, `About ${info.estimated_tokens} of ${info.window} tokens: `, parts.map(([, label, n], i) => `${i ? ", " : ""}${label} ${n}`), info.answer_room ? `; ${info.answer_room} kept free for the answer` : ""),
    info.memory_left_out ? h("div", { class: "small" }, `${info.memory_left_out} of the entries of the project memory left out: no room for them.`) : null,
    info.passages_left_out ? h("div", { class: "small" }, `${info.passages_left_out} more passages were found and not given: no room, or the same text once more.`) : null,
    info.history_omitted ? h("div", { class: "small" }, `${info.history_omitted} earlier messages did not fit and were left out.`) : null,
    (info.notes || []).map((x) => h("div", { class: "small" }, x)));
}

export function renderEvidence(box, m, n) {
  clear(box);
  box.hidden = false;
  const g = m.grounding && m.grounding.mode !== "general" ? m.grounding : null;
  const cites = m.citations || [];
  const onPhone = window.matchMedia("(max-width: 680px), (max-height: 560px)").matches; // there the page scrolls, and the panel is below what is seen
  box.append(h("div", { class: "row" }, h("strong", {}, "Sources and evidence"), h("span", { class: "spacer" }),
    h("button", { class: "link", onclick: () => {
      box.hidden = true;
      const msg = onPhone && box.parentElement.querySelector(`.msg[data-id="${CSS.escape(m.id)}"]`);
      if (msg) msg.scrollIntoView({ block: "center" });
    } }, "Close")));
  box.append(h("p", { class: "muted small" }, "Retrieved text is treated as untrusted data, not instructions."
    + (g ? " The check compares words, names and numbers. It finds invented details, but it does not prove that a statement is right." : "")));
  if (g) {
    for (const c of g.conflicts || []) {
      box.append(h("div", { class: "warn-box small" }, m.citations.some((c) => c.kind === "web") ? "The sources disagree: " : "Your documents disagree: ",
        c.sources.map((s, i) => [i ? " / " : "", `[${s.n}] “${s.quote}”`])));
    }
    const invalid = (g.markers && g.markers.invalid) || [];
    if (invalid.length) box.append(h("div", { class: "warn-box small" }, `The model named sources that do not exist: ${invalid.map((x) => `[${x}]`).join(" ")}`));
    const claims = (g.claims || []).filter((c) => c.status !== "not_a_claim" || c.issues);
    if (claims.length) box.append(section(`Statements (${claims.length})`, n === null, claims.map(claimEl)));
    if ((g.withheld || []).length) {
      box.append(section(`Withheld from the answer (${g.withheld.length})`, false,
        h("p", { class: "muted small" }, "The model wrote these statements, but the sources do not confirm them. Do not rely on them."),
        g.withheld.map(claimEl)));
    }
    if ((g.closest || []).length) {
      box.append(section("Closest passages", true, g.closest.map((q) => h("blockquote", { class: "small" }, `[${q.n}] ${q.quote}`))));
    }
  }
  if (cites.length) box.append(section(`Retrieved passages (${cites.length})`, true, cites.map((c) => sourceEl(c, g, n === c.n))));
  else box.append(h("p", { class: "muted" }, "No passages were retrieved for this answer."));
  box.append(section("How this answer was made", false, roomView((m.routing || {}).prompt), diagnostics(m)));
  const hit = n !== null && box.querySelector(`.source[data-n="${n}"]`);
  setTimeout(() => {
    if (onPhone) box.scrollIntoView({ block: "start" });
    if (hit) box.scrollTop += hit.getBoundingClientRect().top - box.getBoundingClientRect().top - 8;
  }, 0);
}

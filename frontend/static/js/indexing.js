// The index of a project: what is found how, bringing it up to date, and the question before text goes to an embedding model elsewhere.
import { del, get, post } from "./api.js";
import { state } from "./app.js";
import { badge, confirmDialog, copyText, errorToast, h, modal, statusBadge, toast } from "./ui.js";

const PLACE = { local: "on this computer", private_remote: "on another computer of yours", cloud: "outside your network" };
const num = (n) => Number(n || 0).toLocaleString();
const docs = (n) => `${num(n)} document${n === 1 ? "" : "s"}`;
const target = (e) => `${e.model} of ${e.name}${e.host ? ` (${e.host})` : ""}`;

/** Text that would go to an embedding model elsewhere, now or with the next question, and nobody has agreed yet. */
const toDecide = (e) => Boolean(e.consent && !e.unusable && (e.waiting || e.embedded));

/** Ask before the text of a project is sent to an embedding model outside of this computer. Returns true if the owner agreed. */
async function agreed(e) {
  const by = Object.entries(e.waiting_by_classification || {});
  const r = await modal("Send the text of this project out?", h("div", {},
    h("p", {}, "To find documents by meaning, their text has to be sent to the embedding model."),
    h("dl", { class: "kv" }, h("dt", {}, "Goes to"), h("dd", {}, `${target(e)}, ${PLACE[e.place] || "at an unknown place"}`),
      h("dt", {}, "How much"), h("dd", {}, e.waiting ? `${docs(e.waiting)}, ${num(e.waiting_characters)} characters` : "no document now: they have been embedded with this model already"),
      by.length ? [h("dt", {}, "Marked as"), h("dd", {}, by.map(([c, n]) => badge(`${c}: ${n}`)))] : null),
    h("p", {}, "Later, new and changed documents of this project and every question that searches it are sent there as well, until the embedding model or its address is changed, or you stop it here."),
    e.place === "cloud" ? h("p", { class: "warn-box small" }, "What the provider does with the text depends on your contract with it. It can cost money.") : null,
    h("p", { class: "muted small" }, "Without your agreement nothing is sent. The documents are found by keywords then.")),
  [{ label: "Send it", value: "yes", class: "danger" }]);
  return r === "yes";
}

/** Bring the index up to date, and ask where that is needed. */
export async function updateIndex(pid, { force = false, retryRefused = false } = {}) {
  const run = (more) => post(`/api/projects/${pid}/index?${new URLSearchParams({ ...(force ? { force } : {}), ...(retryRefused ? { retry_refused: true } : {}), ...more })}`);
  let r = await run(), e = r.embedding || {};
  const first = r, busy = () => toast("The index is being updated already. Look again when that is done.", "warn");
  if (r.status === "already_running") { busy(); return r; }
  if (toDecide(e) && await agreed(e)) {
    r = await run({ agree: e.consent });
    if (r.status === "already_running") { busy(); return r; }
    e = r.embedding || {};
  }
  const n = [["read", first.indexed], ["unchanged", first.unchanged], ["left out", first.skipped], ["with errors", first.errors]].filter(([, x]) => x).map(([w, x]) => `${x} ${w}`);
  toast(`Index updated: ${n.join(", ") || "there are no files"}.`, first.errors ? "warn" : "ok");
  if (e.error) toast(`Found by keywords, but not all by meaning: ${e.error}`, "warn", 10000);
  return r;
}

/** What the index of a project can do now, and what is missing. ``update``: brings it up to date, ``pid`` is the project. */
export function indexState(st, update, pid) {
  const e = st.embedding || { kind: "none" }, out = [];
  const admin = state.user && state.user.is_admin ? h("a", { href: "#/admin/embeddings" }, "Choose the embedding model") : null;
  if (e.kind === "none") out.push(h("p", { class: "small" }, "Found by keywords. ", admin));
  else if (e.kind === "words") out.push(h("p", { class: "info-box small" }, "Found by keywords and similar words. That is built in and does not understand meaning. ", admin));
  else {
    const on = `with ${target(e)}, ${PLACE[e.place] || "which is missing"}`;
    out.push(h("p", { class: "small wrap-any" }, e.in_use || !e.documents ? `${num(e.embedded)} of ${docs(e.documents)} found by keywords and by meaning, ${on}. `
      : `Everything is found by keywords only at the moment. ${num(e.embedded)} of ${docs(e.documents)} are ready for the search by meaning, ${on}${e.waiting ? "; it begins when none is waiting" : ""}. `, admin));
    if (e.unusable) out.push(h("p", { class: "warn-box small wrap-any" }, `The embedding model cannot be used: ${e.unusable}.`));
    else if (toDecide(e)) {
      out.push(h("div", { class: "warn-box small wrap-any" }, `${e.waiting ? `${docs(e.waiting)} are waiting. Their text has not been sent to ${e.name}` : `No question is sent to ${e.name}`}, because nobody has agreed to that. `,
        h("button", { onclick: () => update() }, "Look at it and decide")));
    } else if (e.waiting) out.push(h("p", { class: "warn-box small" }, `${docs(e.waiting)} are waiting: update the index.`));
    if (e.not_approved) out.push(h("p", { class: "small" }, `${docs(e.not_approved)} are found by keywords only: the provider is not approved for their classification.`));
    if (e.refused) out.push(h("p", { class: "small" }, `${docs(e.refused)} are found by keywords only: the embedding model refused them, usually because a passage is too long for it. `,
      e.unusable || e.consent ? null : h("button", { class: "link", onclick: () => update({ retryRefused: true }) }, "Try them again")));
    if (e.outside && !e.consent && !e.unusable) out.push(h("p", { class: "small" }, "The text of this project and every question that searches it may be sent there. ", h("button", { class: "link", onclick: async () => {
      if (!(await confirmDialog("Stop sending?", `Nothing of this project is sent to ${target(e)} any more, and its documents are found by keywords only. What was sent before stays there.`, "Stop sending", true))) return;
      try { await del(`/api/projects/${pid}/index/consent`); toast("Nothing more is sent.", "ok"); await update(null); } catch (x) { errorToast(x); }
    } }, "Stop sending")));
  }
  if (st.pending_documents) out.push(h("p", { class: "warn-box small" }, `${docs(st.pending_documents)} ${st.pending_documents === 1 ? "is" : "are"} new or changed, and a search does not find ${st.pending_documents === 1 ? "its" : "their"} present text yet: update the index.`));
  return [h("p", {}, "Status: ", statusBadge(st.status), ` · ${num(st.chunks)} passages`), ...out];
}

/** Show the questions of the sample project again. */
export const sampleAgain = async () => showSample(await get("/api/projects/sample"));

/** Create the invented project for trying things out, index it and say what can be asked. Returns the project. */
export async function createSample() {
  const p = await post("/api/projects/sample");
  await updateIndex(p.id);
  return p;
}

export async function showSample(p) {
  const copy = (text) => h("button", { class: "link", onclick: () => copyText(text) }, "Copy");
  await modal("The sample project is ready", h("div", {},
    h("p", {}, "An invented ferry company: documents that contradict each other on purpose, a small program and its tests. Nothing in it is real, and it is marked as public."),
    h("h3", {}, "Ask it"), h("p", { class: "muted small" }, "In Chat, choose the project, start a conversation and set Answers to “Assisted”. The first questions have an answer in the documents; the last ones have none, and a good answer says so."),
    h("ul", { class: "plain" }, p.questions.map((q) => h("li", {}, q, " ", copy(q)))),
    h("h3", {}, "Let the coding agent change it"), h("p", { class: "wrap-any" }, p.agent_request, " ", copy(p.agent_request)),
    h("p", { class: "muted small" }, "Test command: ", h("code", {}, p.test_command))));
}

/** For the answer to a deletion: said as it is if the disk did not give everything up. */
export function deleted(r, text) {
  if (r && r.left) toast(`${text ? `${text}. ` : ""}${r.note || `${r.left} file(s) could not be removed from the disk yet.`}`, "warn", 12000);
  else if (text) toast(text, "ok");
}

export const indexStatus = (pid) => get(`/api/projects/${pid}/index`);

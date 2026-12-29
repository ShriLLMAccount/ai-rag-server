// The index of a project: what is found how, bringing it up to date, and the question before text goes to an embedding model elsewhere.
import { get, post } from "./api.js";
import { state } from "./app.js";
import { badge, errorToast, h, modal, statusBadge, toast } from "./ui.js";

const PLACE = { local: "on this computer", private_remote: "on another computer of yours", cloud: "outside your network" };
const num = (n) => Number(n || 0).toLocaleString();
const docs = (n) => `${num(n)} document${n === 1 ? "" : "s"}`;
const target = (e) => `${e.model} of ${e.name}${e.host ? ` (${e.host})` : ""}`;

/** Ask before the text of a project is sent to an embedding model outside of this computer. Returns true if the owner agreed. */
async function agreed(e) {
  const by = Object.entries(e.waiting_by_classification || {});
  const r = await modal("Send the text of this project out?", h("div", {},
    h("p", {}, "To find documents by meaning, their text has to be sent to the embedding model."),
    h("dl", { class: "kv" }, h("dt", {}, "Goes to"), h("dd", {}, `${target(e)}, ${PLACE[e.place] || "at an unknown place"}`),
      h("dt", {}, "How much"), h("dd", {}, `${docs(e.waiting)}, ${num(e.waiting_characters)} characters`),
      h("dt", {}, "Marked as"), h("dd", {}, by.map(([c, n]) => badge(`${c}: ${n}`)))),
    h("p", {}, "Later, new and changed documents of this project and every question that searches it are sent there as well, until the embedding model is changed."),
    e.place === "cloud" ? h("p", { class: "warn-box small" }, "What the provider does with the text depends on your contract with it. It can cost money.") : null,
    h("p", { class: "muted small" }, "Without your agreement nothing is sent. The documents are found by keywords then.")),
  [{ label: "Send it", value: "yes", class: "danger" }]);
  return r === "yes";
}

/** Bring the index up to date, and ask where that is needed. */
export async function updateIndex(pid, { force = false } = {}) {
  let r = await post(`/api/projects/${pid}/index${force ? "?force=true" : ""}`), e = r.embedding || {};
  const first = r;
  if (e.consent && e.waiting && !e.unusable && await agreed(e)) {
    r = await post(`/api/projects/${pid}/index?agree=${encodeURIComponent(e.consent)}`);
    e = r.embedding || {};
  }
  toast(`Indexed ${first.indexed}, unchanged ${first.unchanged}, skipped ${first.skipped}, errors ${first.errors}`, first.errors ? "warn" : "ok");
  if (e.error) toast(`Found by keywords, but not all by meaning: ${e.error}`, "warn", 10000);
  return r;
}

/** What the index of a project can do now, and what is missing. ``update``: brings it up to date. */
export function indexState(st, update) {
  const e = st.embedding || { kind: "none" }, out = [];
  const admin = state.user && state.user.is_admin ? h("a", { href: "#/admin/embeddings" }, "Choose the embedding model") : null;
  if (e.kind === "none") out.push(h("p", { class: "small" }, "Found by keywords. ", admin));
  else if (e.kind === "words") out.push(h("p", { class: "info-box small" }, "Found by keywords and similar words. That is built in and does not understand meaning. ", admin));
  else {
    out.push(h("p", { class: "small wrap-any" }, `${num(e.embedded)} of ${docs(e.documents)} found by keywords and by meaning, with ${target(e)}, ${PLACE[e.place] || "which is missing"}. `, admin));
    if (e.unusable) out.push(h("p", { class: "warn-box small wrap-any" }, `Only keywords count at the moment: ${e.unusable}.`));
    else if (e.waiting && e.consent) out.push(h("div", { class: "warn-box small wrap-any" }, `${docs(e.waiting)} are found by keywords only. Their text has not been sent to ${e.name}, because nobody has agreed to that. `, h("button", { onclick: update }, "Look at it and decide")));
    else if (e.waiting) out.push(h("p", { class: "warn-box small" }, `${docs(e.waiting)} are found by keywords only until you update the index.`));
    if (e.not_approved) out.push(h("p", { class: "small" }, `${docs(e.not_approved)} are found by keywords only: the provider is not approved for their classification.`));
    if (e.refused) out.push(h("p", { class: "small" }, `${docs(e.refused)} are found by keywords only: the embedding model refused them, usually because a passage is too long for it.`));
  }
  return [h("p", {}, "Status: ", statusBadge(st.status), ` · ${num(st.chunks)} passages`), ...out];
}

/** Create the invented project for trying things out, index it and say what can be asked. Returns the project. */
export async function createSample() {
  const p = await post("/api/projects/sample");
  await updateIndex(p.id);
  return p;
}

export async function showSample(p) {
  const copy = (text) => h("button", { class: "link", onclick: () => navigator.clipboard.writeText(text).then(() => toast("Copied"), errorToast) }, "Copy");
  await modal("The sample project is ready", h("div", {},
    h("p", {}, "An invented ferry company: documents that contradict each other on purpose, a small program and its tests. Nothing in it is real, and it is marked as public."),
    h("h3", {}, "Ask it"), h("p", { class: "muted small" }, "In Chat, choose the project, start a conversation and set Answers to “Assisted”. The first questions have an answer in the documents; the last ones have none, and a good answer says so."),
    h("ul", { class: "plain" }, p.questions.map((q) => h("li", {}, q, " ", copy(q)))),
    h("h3", {}, "Let the coding agent change it"), h("p", { class: "wrap-any" }, p.agent_request, " ", copy(p.agent_request)),
    h("p", { class: "muted small" }, "Test command: ", h("code", {}, p.test_command))));
}

export const indexStatus = (pid) => get(`/api/projects/${pid}/index`);

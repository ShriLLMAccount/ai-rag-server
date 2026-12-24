// The points of a task: what each one is, what shows that it is fulfilled, and what a person can decide about it.
import { patch, post } from "./api.js";
import { badge, errorToast, fill, h, modal, select, toast } from "./ui.js";

const COLOUR = { verified: "ok", confirmed: "ok", failed: "error", implemented: "warn", weak: "warn", indirect: "warn", look: "warn", outdated: "warn", blocked: "warn", test_ready: "info" };
const LEVEL = { verified: "ok", failed: "error", look: "warn", partial: "warn", unverified: "warn", empty: "muted" };
const BEFORE = { failed: "failed before the change", not_loaded: "could not run before the change", passed: "passed before the change as well", missing: "was not seen in the run before the change", "": "not run before the change yet" };
const ASIDE = ["context", "excluded"];

export const stateOf = (r) => badge(r.state_name, COLOUR[r.state] || "muted");
export function levelBadge(completion) {
  if (!completion || completion.level === "empty") return null;
  return badge({ verified: "all requirements verified", failed: "not fulfilled", look: "needs your eyes", partial: "partly verified", unverified: "requirements not verified" }[completion.level], LEVEL[completion.level]);
}

/** What may be said about the whole result. Green only if every requirement is shown. */
export function completionBox(run) {
  const c = run.completion;
  if (!c) return null;
  const ask = c.groups.questions.length ? `Not clear in the task, and nobody answered: ${c.groups.questions.join(", ")}.` : "";
  return h("div", { class: `completion ${LEVEL[c.level]}`, role: "status" }, h("strong", {}, c.level_name), h("p", {}, c.text),
    c.groups.optional.length ? h("p", { class: "small" }, `Optional and not verified: ${c.groups.optional.join(", ")}.`) : null, ask ? h("p", { class: "small" }, ask) : null,
    c.authors ? h("p", { class: "small" }, c.authors) : null,
    c.unexpected.length ? h("p", { class: "small" }, `Changed although no step names it: ${c.unexpected.join(", ")}.`) : null,
    h("ul", { class: "stages small" }, ...c.stages.map((s) => h("li", { class: s.done ? "done" : "" }, h("span", { "aria-hidden": "true" }, s.done ? "✓" : "○"), h("span", { class: "sr-only" }, s.done ? "done: " : "not yet: "), s.name))));
}

function progress(r, items) {
  const own = r.steps.map((n) => items.find((i) => i.seq === n)).filter(Boolean);
  if (!own.length) return items.length ? "no step" : "not started";
  const where = `step ${own.map((i) => i.seq).join(", ")}`;
  if (own.every((i) => i.status === "skipped")) return `left out (${where})`;
  if (own.every((i) => i.status === "pending")) return `not started (${where})`;
  if (own.some((i) => ["pending", "active", "failed"].includes(i.status))) return `in progress (${where})`;
  return `done (${where})`;
}

function method(r) {
  if (r.tests.length) return [...new Set(r.tests.map((t) => t.origin_name))].map((x) => h("div", {}, `Test, ${x}`));
  const kinds = { check: "Looked up by the application", existing: "Other tests that use it", inspection: "Looked at by a model" };
  const found = [...new Set(r.evidence.filter((e) => e.current).map((e) => kinds[e.kind]).filter(Boolean))];
  return r.decision === "confirmed" ? "Your judgement" : found.length ? found.join(", ") : r.state === "verified" ? "Tests of other points" : h("span", { class: "muted" }, "none yet");
}

function evidence(r) {
  const latest = (t) => [...r.evidence].reverse().find((e) => e.subject === `${t.path}::${t.name}`);
  const word = { passed: ["passed", "ok"], failed: ["failed", "error"], not_loaded: ["could not run", "error"], skipped: ["skipped", "warn"], missing: ["not in the output", "warn"] };
  const tests = r.tests.map((t) => {
    const e = latest(t);
    return h("details", { class: "small" }, h("summary", {}, h("code", {}, t.name), " ", e ? badge(e.current ? (word[e.outcome] || [e.outcome])[0] : "for an older version", e.current ? (word[e.outcome] || [])[1] || "muted" : "muted") : null),
      h("p", { class: "muted" }, `${t.path}; ${BEFORE[t.before] ?? t.before}${t.current ? "" : "; written for an earlier wording"}`), e && e.detail ? h("p", {}, e.detail) : null,
      t.own_values.length ? h("p", { class: "warn" }, `Worked out by the author, not in the task: ${t.own_values.join(", ")}`) : null, h("pre", { class: "console" }, t.source));
  });
  const names = new Set(r.tests.map((t) => `${t.path}::${t.name}`));
  const rest = r.evidence.filter((e) => e.current && !names.has(e.subject)).map((e) => h("div", { class: "small" }, `${e.subject}: ${e.detail || e.outcome}`));
  return tests.length + rest.length ? [...tests, ...rest] : h("span", { class: "muted" }, "none");
}

/** ``panel``: the RunPanel. Decisions are possible while the run waits for a person or is stopped. */
export function requirementsTable(panel, types) {
  const run = panel.run;
  const open = run.group === "waiting" || run.group === "stopped";
  const url = (p = "") => `/api/agent/runs/${run.id}/requirements${p}`;
  const send = async (fn, message) => { try { await panel.changed(await fn(), message); } catch (e) { errorToast(e); } };
  const reason = async (title, label, value = "") => {
    const text = h("textarea", { rows: 3, value, "aria-label": label, placeholder: label });
    if ((await modal(title, text, [{ label: "Save", value: "ok", class: "primary" }])) !== "ok") return null;
    if (!text.value.trim()) { toast("Please write a sentence, so that the report can explain it.", "warn"); return null; }
    return text.value;
  };
  const decide = async (r, decision, title) => {
    const note = decision === "confirmed" ? "" : await reason(title, "Why?");
    if (note !== null) send(() => patch(url(`/${r.key}`), { decision, decision_note: note }), "Noted.");
  };
  const form = (r) => {
    const text = h("textarea", { rows: 4, value: r ? r.text : "", "aria-label": "Requirement" });
    const type = select(Object.entries(types).map(([value, label]) => ({ value, label })), r ? r.type : "functional", { "aria-label": "Type" });
    const priority = select([{ value: "must", label: "must" }, { value: "optional", label: "optional" }], r ? r.priority : "must", { "aria-label": "Priority" });
    const answer = h("textarea", { rows: 2, value: r ? r.answer : "", "aria-label": "Clarification", placeholder: "What the task leaves open, in your words" });
    return { get: () => ({ text: text.value, type: type.value, priority: priority.value, ...(r ? { answer: answer.value } : {}) }),
      el: h("div", {}, r ? h("p", { class: "muted small" }, "In the task: ", h("q", {}, r.quote || r.text)) : null, h("label", {}, "Requirement", text), h("div", { class: "row" }, type, priority), r ? h("label", {}, "Clarification", answer) : null) };
  };
  const edit = async (r) => {
    const f = form(r);
    if ((await modal(r ? `Correct ${r.key}` : "Add a requirement", f.el, [{ label: "Save", value: "ok", class: "primary" }])) !== "ok") return;
    const v = f.get();
    if (!r) { send(() => post(url(), v), "Added."); return; }
    const changed = Object.fromEntries(Object.entries(v).filter(([k, x]) => x !== r[k]));
    if (Object.keys(changed).length) send(() => patch(url(`/${r.key}`), changed), "Changed. What was shown for the old wording does not count any more.");
  };
  const nameTest = async (r) => {
    const path = h("input", { placeholder: "tests/test_orders.py", "aria-label": "File of the test" });
    const name = h("input", { placeholder: "test_second_page", "aria-label": "Name of the test" });
    if ((await modal(`Which test shows ${r.key}?`, h("div", {}, h("p", { class: "small" }, r.text), h("label", {}, "File", path), h("label", {}, "Test", name)), [{ label: "Save", value: "ok", class: "primary" }])) === "ok") {
      send(() => post(url(`/${r.key}/test`), { path: path.value, name: name.value }), "It counts from the next run of the tests.");
    }
  };
  const act = (label, fn, title = "") => h("button", { class: "link", title, onclick: fn }, label);
  const row = (r) => {
    const cell = (label, ...x) => h("td", { "data-label": label }, ...x);
    return h("tr", { id: `req-${r.key}` },
      cell("Requirement", h("strong", {}, r.key), " ", r.text, h("div", { class: "muted small" }, `${r.type_name}${r.priority === "optional" ? ", optional" : ""} · ${r.source_name}`),
        r.quote && r.quote !== r.text ? h("div", { class: "muted small" }, "In the task: ", h("q", {}, r.quote)) : null,
        r.question && !r.answer ? h("div", { class: "warn small" }, `Not clear: ${r.question}`) : null, r.answer ? h("div", { class: "small" }, `Clarified: ${r.answer}`) : null),
      cell("Implementation", progress(r, run.items)), cell("Verification method", method(r), r.not_looked_at.length ? h("div", { class: "warn small" }, `No test looks at ${r.not_looked_at.join(", ")}`) : null),
      cell("Latest result", stateOf(r), r.why ? h("div", { class: "small" }, r.why) : null, r.decision_note ? h("div", { class: "muted small" }, r.decision_note) : null),
      cell("Evidence", evidence(r)),
      cell("Remaining action", r.todo ? h("div", { class: "small" }, r.todo) : null, open ? h("div", { class: "req-actions" },
        !["verified", "confirmed", "open", "planned", "test_ready"].includes(r.state) && run.completion.level !== "empty" ? act("It is fulfilled", () => decide(r, "confirmed"), "You looked at it. This holds until a file changes.") : null,
        act("Correct", () => edit(r)), r.decision ? act("Take back", () => send(() => patch(url(`/${r.key}`), { decision: "" }), "Taken back.")) : [act("Name a test", () => nameTest(r)), act("Not needed", () => decide(r, "waived", `Go without ${r.key}?`))]) : null));
  };
  const rows = run.requirements.filter((r) => !ASIDE.includes(r.type));
  const rest = run.requirements.filter((r) => ASIDE.includes(r.type));
  const el = h("div", {});
  const above = run.group === "finished" || run.approval && run.approval.kind === "final"; // the card shows it already
  fill(el, above || run.completion.level === "empty" ? null : completionBox(run),
    rows.length ? h("table", { class: "grid requirements" }, h("thead", {}, h("tr", {}, ...["Requirement", "Implementation", "Verification method", "Latest result", "Evidence", "Remaining action"].map((x) => h("th", { scope: "col" }, x)))), h("tbody", {}, ...rows.map(row)))
      : h("p", { class: "muted" }, "No requirement was recognised in the task."),
    open ? h("button", { class: "link", onclick: () => edit(null) }, "+ Add a requirement") : null,
    rest.length ? h("details", {}, h("summary", { class: "small" }, `${rest.length} sentence(s) that are read as an explanation or as out of scope`), h("ul", { class: "small" }, ...rest.map((r) => h("li", {}, `${r.key} ${r.text} `, badge(r.type_name, "muted"), open ? act("Correct", () => edit(r)) : null)))) : null);
  return el;
}

/** Tests that were written from the task, next to the words they check. */
export function testsToApprove(run, tests) {
  const by = (key) => tests.filter((t) => t.keys.includes(key));
  const rows = run.requirements.filter((r) => by(r.key).length);
  const source = (t) => h("div", {}, t.own_values.length ? h("p", { class: "warn small" }, `Please work out: ${t.own_values.join(", ")}`) : null, h("pre", { class: "console" }, t.source));
  return h("div", { class: "tests-to-approve" }, ...rows.map((r) => h("section", {}, h("p", {}, h("strong", {}, r.key), " ", r.text), ...by(r.key).map(source))));
}

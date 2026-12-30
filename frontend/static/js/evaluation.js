// Evaluations: does the application do what it says (fixed situations), and how good are the answers of a model (questions with known answers).
// What a number stands for is always written beside it: simulated, a real model of one's own, or an outside one.
import { api, get, post } from "./api.js";
import { badge, confirmDialog, drawing, errorToast, fill, fmtTime, h, modal, select, toast } from "./ui.js";

const EVIDENCE = { app: ["Test of the application", "info"], simulated: ["Simulated", "warn"], local: ["Real model, your own machine", "ok"], external: ["Real model, outside provider", "ok"] };
const MEANS = {
  app: "Fixed situations with scripted answers and a controlled clock. They show whether AIRAG does what it says. No model took part.",
  simulated: "The answers come from fixed rules. This shows that an evaluation works, and says nothing about the quality of any model.",
  local: "Answers of a real model that runs on a machine of yours, graded by rules.", external: "Answers of a real model of an outside provider, graded by rules.",
};
const METRICS = {
  handled_well: ["Handled well", "Answered correctly, or declined where the documents do not have the answer. Your own judgement counts first."],
  accuracy: ["Correct answers", "Of the questions that have an answer."], correct_refusal: ["Rightly declined", "Of the questions that the documents do not answer."],
  false_refusal: ["Wrongly declined", "Of the questions that have an answer. Lower is better."],
  unsupported_claims: ["Claims without support", "Answers with a value that is in no document, or to a question that the documents do not answer. Lower is better."],
  citation_validity: ["Sources that exist", "Of all source numbers in the answers."], citation_accuracy: ["Sources with the evidence", "Of the source numbers that exist: the passage contains the evidence."],
  attribution_right: ["Values at the right source", "The value beside a source number is in that source."],
};
const OUTCOMES = { correct: ["correct", "ok"], passed: ["passed", "ok"], partial: ["partly", "warn"], mixed: ["answered and declined", "warn"], abstained: ["declined", "info"], wrong: ["wrong", "error"], failed: ["failed", "error"],
  no_code: ["no code", "error"], to_run: ["not tested yet", "warn"], error: ["broke off", "error"] };
const STATUS = { queued: ["waits for its turn", "info"], running: ["running", "info"], waiting: ["waits for you", "warn"], paused: ["paused", "warn"], cancelled: ["cancelled", "warn"], completed: ["completed", "ok"] };
let timer = null;

const percent = (r) => (r === null || r === undefined ? "–" : `${Math.round(r * 100)} %`);
const evidence = (e) => badge(...EVIDENCE[e]);
const seconds = (ms) => (ms === null || ms === undefined ? "–" : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);
const meter = (rate, label) => h("div", { class: "meter", role: "img", "aria-label": label }, h("i", { style: `width:${Math.round(100 * (rate || 0))}%` }));
const table = (head, rows, label) => h("div", { class: "table-wrap" }, h("table", { class: "grid small", "aria-label": label }, h("thead", {}, h("tr", {}, head.map((x) => h("th", { scope: "col" }, x)))), h("tbody", {}, rows)));
const back = () => h("a", { href: "#/evaluation", class: "small" }, "← All evaluations");

export async function mount(view, hash = "") {
  unmount();
  const [, , what, a, b] = hash.split("/");
  const page = h("div", { class: "page evaluation" });
  view.append(page);
  const current = drawing(view);
  try {
    if (what === "new") await create(page, current);
    else if (what === "compare") await compare(page, a, b, current);
    else if (what) await detail(page, what, current);
    else await overview(page, current);
  } catch (e) { if (current()) fill(page, back(), h("div", { class: "empty" }, h("p", { class: "error" }, e.message))); }
}

export function unmount() { clearTimeout(timer); timer = null; }

const again = (page, current, f, active) => { clearTimeout(timer); if (current()) timer = setTimeout(() => (document.hidden ? again(page, current, f, active) : f().catch(() => again(page, current, f, active))), active ? 1500 : 30000); };

// ---- all evaluations -------------------------------------------------------------------------------------------------------------------------
async function overview(page, current) {
  const chosen = new Set();
  let rows = [], seen = "";
  const kind = select([{ value: "", label: "All kinds" }, { value: "app", label: "Tests of the application" }, { value: "quality", label: "Answers of models" }], "", { "aria-label": "Kind", onchange: () => draw() });
  const set = select([{ value: "", label: "All data sets" }], "", { "aria-label": "Data set", onchange: () => draw() });
  const both = h("button", { disabled: true, onclick: () => { const [x, y] = rows.filter((r) => chosen.has(r.id)).sort((p, q) => p.created_at - q.created_at); location.hash = `#/evaluation/compare/${x.id}/${y.id}`; } }, "Compare two");
  const list = h("div");
  fill(page, h("div", { class: "row wrap filters" }, h("h1", {}, "Evaluation"), h("span", { class: "spacer" }), kind, set, both),
    h("div", { class: "cards" },
      h("section", { class: "card" }, h("h2", {}, "Does AIRAG work as it should?"), h("p", { class: "muted small" }, MEANS.app), h("button", { class: "primary", onclick: startApp }, "Test the application")),
      h("section", { class: "card" }, h("h2", {}, "How good are the answers of a model?"), h("p", { class: "muted small" }, "Invented documents, questions with known answers and small programming tasks. You see what would be sent where before anything starts."),
        h("a", { class: "button primary", href: "#/evaluation/new" }, "Evaluate a model"))),
    list);

  async function startApp() {
    const n = await get("/api/evaluations/options").then((o) => o.scenarios.length, () => 0);
    const times = select([1, 2, 3].map((n) => ({ value: n, label: n === 1 ? "Once" : `${n} times, to see whether every run observes the same` })), 1, { "aria-label": "How often" });
    if ((await modal("Test the application", h("div", {}, h("p", {}, `${n || "All"} fixed situations run in a separate process with their own data. Nothing is sent anywhere, and nothing of yours is touched. It takes less than a minute.`), h("label", {}, "How often", times)),
      [{ label: "Start", value: "ok", class: "primary" }])) !== "ok") return;
    try { location.hash = `#/evaluation/${(await post("/api/evaluations/app", { repetitions: Number(times.value) })).id}`; } catch (e) { errorToast(e); }
  }

  const score = (r) => {
    const s = r.summary;
    if (!s || !s.answers) return "–";
    if (r.kind === "app") return `${s.passed} of ${s.answers} passed`;
    return s.handled_well.n ? `${percent(s.handled_well.rate)} handled well` : "not tested yet";
  };
  function draw() {
    const mine = rows.filter((r) => (!kind.value || r.kind === kind.value) && (!set.value || r.dataset.id === set.value));
    both.disabled = chosen.size !== 2;
    fill(list, mine.length ? mine.map((r) => h("article", { class: "task", "aria-label": r.title, dataset: { row: r.id } },
      h("div", { class: "row wrap" }, h("label", { class: "inline" }, h("input", { type: "checkbox", checked: chosen.has(r.id), "aria-label": `Choose ${r.title} for a comparison`,
        onchange: (e) => { if (e.target.checked) chosen.add(r.id); else chosen.delete(r.id); both.disabled = chosen.size !== 2; } })),
      h("a", { href: `#/evaluation/${r.id}` }, r.title), evidence(r.evidence), r.status !== "completed" ? badge(...STATUS[r.status]) : null, h("span", { class: "spacer" }), h("strong", {}, score(r))),
      h("div", { class: "muted small" }, fmtTime(r.created_at), r.kind === "quality" ? ` · ${r.dataset.split} set · ${r.config.provider_id}` : "", r.config.repetitions > 1 ? ` · ${r.config.repetitions} times` : "",
        r.progress.done < r.progress.total ? ` · ${r.progress.done} of ${r.progress.total} done` : ""), r.reason && r.status !== "completed" ? h("div", { class: "small" }, r.reason) : null))
      : h("div", { class: "empty" }, h("p", {}, rows.length ? "Nothing with this choice." : "No evaluation yet. The test of the application is a good first one: it needs no model.")));
  }
  const load = async () => {
    const r = await get("/api/evaluations");
    if (!current()) return;
    const mark = JSON.stringify(r.map((x) => [x.id, x.status, x.progress, x.reason]));
    if (mark !== seen) {
      seen = mark; rows = r;
      const sets = [...new Map(r.filter((x) => x.kind === "quality").map((x) => [x.dataset.id, x.dataset.title])).entries()], was = set.value;
      fill(set, h("option", { value: "" }, "All data sets"), sets.map(([v, t]) => h("option", { value: v }, t)));
      set.value = was;
      draw();
    }
    again(page, current, load, r.some((x) => ["queued", "running"].includes(x.status)));
  };
  await load();
}

// ---- a new one -------------------------------------------------------------------------------------------------------------------------------
async function create(page, current) {
  const o = await get("/api/evaluations/options");
  if (!current()) return;
  const data = select(o.datasets.map((d) => ({ value: d.id, label: `${d.title} (${d.split}, ${d.cases} ${d.kind === "coding" ? "tasks" : "questions"})` })), o.datasets[0].id);
  const provider = select(o.providers.map((p) => ({ value: p.id, label: `${p.name} · ${EVIDENCE[p.evidence][0].toLowerCase()}` })), (o.providers.find((p) => !p.refused) || o.providers[0] || {}).id);
  const models = h("datalist", { id: "eval-models" }), model = h("input", { list: "eval-models", maxlength: 200 });
  const times = h("input", { type: "number", min: 1, max: o.limits.repetitions, value: 1 }), temp = h("input", { type: "number", min: 0, max: 2, step: 0.1, value: 0 });
  const tokens = h("input", { type: "number", min: 16, max: 16000, value: 700 }), seed = h("input", { type: "number", min: 0, placeholder: "none" });
  const grounding = select([{ value: "strict", label: "Strict: only from the documents" }, { value: "assisted", label: "Assisted: own knowledge is marked" }], "strict");
  const retrieval = select([{ value: "hybrid", label: "Words and meaning" }, { value: "keyword", label: "Words only" }, { value: "vector", label: "Meaning only" }], "hybrid");
  const embedder = select([{ value: "words", label: "Built-in, nothing is sent" }, ...(o.embedder.semantic ? [{ value: "installation", label: `${o.embedder.model}${o.embedder.provider ? ` (${o.embedder.provider})` : ""}` }] : [])], "words");
  const rerank = h("input", { type: "checkbox" }), limit = h("input", { type: "number", min: 0, step: "any", placeholder: "none" });
  const about = h("p", { class: "muted small" }), result = h("div", { "aria-live": "polite" });
  const docs = h("div", { class: "form-grid" }, h("label", {}, "How strictly", grounding), h("label", {}, "Search", retrieval), h("label", {}, "Embedding model", embedder),
    o.reranker ? h("label", { class: "inline" }, rerank, ` Order the passages again: ${o.reranker}`) : null);
  const cost = h("label", {}, "Stop at (US dollars)", limit);
  let shown = null;

  const number = (el) => (el.value === "" ? null : Number(el.value));
  const body = () => {
    const d = o.datasets.find((x) => x.id === data.value);
    return { dataset: data.value, provider_id: provider.value, model: model.value.trim(), repetitions: Number(times.value), temperature: number(temp), max_tokens: number(tokens), seed: number(seed), max_cost_usd: number(limit),
      ...(d.kind === "documents" ? { grounding: grounding.value, retrieval: retrieval.value, embedder: embedder.value, reranker: rerank.checked } : {}) };
  };
  const adapt = (e) => {
    const d = o.datasets.find((x) => x.id === data.value), p = o.providers.find((x) => x.id === provider.value);
    about.textContent = d.description;
    docs.hidden = d.kind !== "documents";
    cost.hidden = !p || p.evidence !== "external";
    if (!e || e.target === provider) { fill(models, (p ? p.models : []).map((m) => h("option", { value: m }))); model.value = p && p.models[0] ? p.models[0] : ""; }
    shown = null;
    fill(result, "");
  };
  const form = h("form", { class: "card", oninput: adapt, onsubmit: async (e) => {
    e.preventDefault();
    try { shown = { body: body(), p: await post("/api/evaluations/preview", body()) }; preview(); } catch (ex) { errorToast(ex); }
  } }, h("div", { class: "form-grid" }, h("label", {}, "Data set", data), h("label", {}, "Provider", provider), h("label", {}, "Model", model, models), h("label", {}, "How often every question", times)), about, docs,
  h("details", {}, h("summary", {}, "Settings of the model"), h("div", { class: "form-grid" }, h("label", {}, "Temperature", temp), h("label", {}, "Longest answer (tokens)", tokens), h("label", {}, "Seed", seed)),
    h("p", { class: "muted small" }, "Temperature 0 and a seed make answers more alike. They do not guarantee the same answer twice.")), cost,
  h("button", { class: "primary", type: "submit" }, "Show what would be sent"));

  function preview() {
    const p = shown.p, start = h("button", { class: "primary", disabled: !!p.refused, onclick: async () => {
      start.disabled = true;
      try { location.hash = `#/evaluation/${(await post("/api/evaluations", { ...shown.body, token: p.token })).id}`; } catch (e) { errorToast(e); start.disabled = false; }
    } }, p.evidence === "external" ? `Send ${p.requests} requests to ${p.provider}` : "Start");
    fill(result, h("section", { class: "card", "aria-label": "Preview" }, h("h2", {}, "What would happen"),
      h("div", { class: "stats" }, tile(p.requests, "requests at most"), p.embedding_requests ? tile(p.embedding_requests, "texts to embed") : null, tile(p.prompt_tokens.toLocaleString(), "tokens to the model, estimated"),
        tile(p.completion_tokens.toLocaleString(), "tokens in answers at most")),
      h("p", {}, evidence(p.evidence), ` ${p.provider}, model ${p.config.model}. `, h("span", { class: p.cost.kind === "unknown" ? "warn" : "" }, p.cost.text)),
      p.notes.length ? h("ul", { class: "small" }, p.notes.map((n) => h("li", {}, n))) : null, p.refused ? h("p", { class: "error" }, `Not possible: ${p.refused}`) : null, start));
    result.scrollIntoView({ block: "nearest" });
  }
  fill(page, back(), h("h1", {}, "Evaluate a model"), o.providers.length ? form : h("div", { class: "empty" }, "There is no provider yet."), result);
  adapt();
}

const tile = (value, label, title = "") => h("div", { class: "stat", title }, h("strong", {}, value), label);

// ---- one evaluation --------------------------------------------------------------------------------------------------------------------------
async function detail(page, id, current) {
  const url = `/api/evaluations/${id}`;
  let r = null, seen = "", show = "", open = new Set();
  const act = (f) => async (e) => { const b = e.currentTarget; b.disabled = true; try { await f(); await load(); } catch (ex) { errorToast(ex); b.disabled = false; } };
  const head = h("div"), numbers = h("div"), list = h("div");
  fill(page, back(), head, numbers, list);

  function drawHead() {
    const active = ["queued", "running"].includes(r.status), open = r.items.filter((i) => i.status === "error").length, unsure = r.items.filter((i) => i.status === "uncertain").length;
    fill(head, h("div", { class: "row wrap" }, h("h1", {}, r.title), evidence(r.evidence), badge(...STATUS[r.status]), h("span", { class: "spacer" }),
      active ? h("button", { class: "danger", disabled: r.stopping, onclick: act(() => post(`${url}/cancel`)) }, r.stopping ? "Stopping …" : "Stop") : null,
      ["paused", "cancelled"].includes(r.status) ? h("button", { class: "primary", onclick: act(() => goOn(unsure)) }, "Go on") : null,
      ["paused", "waiting"].includes(r.status) ? h("button", { onclick: act(() => post(`${url}/finish`)) }, "End it as it is") : null,
      h("a", { class: "button", href: `${url}/export?format=json`, download: `evaluation-${id}.json` }, "JSON"), h("a", { class: "button", href: `${url}/export?format=csv`, download: `evaluation-${id}.csv` }, "CSV"),
      active ? null : h("button", { class: "danger", onclick: async () => { if (await confirmDialog("Delete this evaluation?", "Its answers and numbers are gone for good.", "Delete", true)) { try { await api("DELETE", url); location.hash = "#/evaluation"; } catch (e) { errorToast(e); } } } }, "Delete")),
    h("p", { class: "muted small" }, MEANS[r.evidence]),
    r.reason ? h("p", { class: r.status === "paused" ? "notice warn" : "small" }, r.reason, open || unsure ? ` (${open} not answered, ${unsure} unknown)` : "") : null,
    r.progress.done < r.progress.total ? h("div", { class: "row small" }, meter(r.progress.done / r.progress.total, "Progress"), `${r.progress.done} of ${r.progress.total}`) : null,
    r.status === "waiting" ? h("p", {}, h("button", { class: "primary", onclick: () => approve().catch(errorToast) }, "Read the code and decide")) : null,
    h("details", {}, h("summary", { class: "small" }, "Settings and environment"), facts()));
  }
  async function goOn(unsure) {
    let repeat = false;
    if (unsure) {
      const x = await modal("Some requests may have been answered", h("p", {}, `${unsure} request(s) were on their way when the connection or the server stopped. The provider may have answered and counted them. Asking again can cost twice.`),
        [{ label: "Go on without them", value: "no", class: "primary" }, { label: "Ask them again", value: "yes" }]);
      if (!x) throw new Error("Nothing was started.");
      repeat = x === "yes";
    }
    await post(`${url}/resume`, { repeat_uncertain: repeat });
  }
  function facts() {
    const d = { ...(r.kind === "quality" ? { "data set": `${r.dataset.id}, version ${r.dataset.version}, ${r.dataset.split}, sha256 ${r.dataset.sha256.slice(0, 16)}` } : {}), ...r.config, ...r.environment };
    delete d.agreed;  // a fingerprint for the server
    delete d.outside;
    if (d.reranker && d.reranker.by) d.reranker = `${d.reranker.by}, ${d.reranker.passages} passages`;
    return h("dl", { class: "kv small" }, Object.entries(d).filter(([, v]) => v !== null && v !== undefined && v !== "" && String(v) !== "").map(([k, v]) => [h("dt", {}, k.replaceAll("_", " ")), h("dd", { class: "wrap-any" }, String(v))]));
  }

  function drawNumbers() {
    const s = r.summary;
    if (!s || !s.answers) return fill(numbers, "");
    if (r.kind === "app") return fill(numbers, h("div", { class: "stats" }, tile(s.passed, "passed"), tile(s.failed + s.error, "failed"), s.same_every_time === null ? null : tile(s.same_every_time ? "yes" : "no", "the same every time")));
    const p = s.performance, x = s.retrieval, blind = (x && x.without_vectors) || 0;
    const rate = ([k, [label, title]]) => (s[k] && s[k].n ? h("tr", {}, h("th", { scope: "row", title }, label, h("div", { class: "muted" }, title)), h("td", { class: "nowrap" }, h("strong", {}, percent(s[k].rate)), meter(s[k].rate, `${label}: ${percent(s[k].rate)}`)),
      h("td", { class: "nowrap" }, `${s[k].k} of ${s[k].n}`), h("td", { class: "nowrap" }, s[k].ci95 ? `${percent(s[k].ci95[0])} to ${percent(s[k].ci95[1])}` : "")) : null);
    fill(numbers, h("div", { class: "stats" }, tile(s.handled_well.n ? percent(s.handled_well.rate) : "–", `handled well, ${s.handled_well.k} of ${s.handled_well.n}`), x && x.questions ? tile(percent(x.recall_at_3), "of the evidence among the first 3 documents") : null,
      tile(seconds(p.first_token_ms.p50), "until the first word (middle)"), tile(seconds(p.ms.p50), "for an answer (middle)"), p.tokens_per_second ? tile(p.tokens_per_second, "tokens per second") : null,
      s.consistency ? tile(percent(s.consistency.same_grade.rate), "same grade every time") : null),
    blind ? h("p", { class: "notice warn" }, `${blind} question(s) were searched by words only, because the embedding model did not answer. This is not what was chosen: `, (r.items.find((i) => i.result.without_vectors) || { result: {} }).result.without_vectors || "") : null,
    s.not_run ? h("p", { class: "small" }, `${s.not_run} answer(s) with code were not tested. They count neither as right nor as wrong.`) : null,
    h("details", { open: true }, h("summary", {}, "Numbers"), table(["What", "Share", "Counted", "95 % interval"], Object.entries(METRICS).map(rate), "Shares"),
      h("p", { class: "muted small" }, "Graded by fixed rules, which can be wrong: look at the single answers. With few questions the intervals are wide", r.config.repetitions > 1 ? ", and with repetitions wider than shown" : "", "."),
      x && x.questions ? table(["Search", "first 1", "first 3", "first 5"], [["Share of the evidence found", "recall"], ["Share of the documents with evidence", "precision"]].map(([t, k]) => h("tr", {}, h("th", { scope: "row" }, t), [1, 3, 5].map((n) => h("td", {}, percent(x[`${k}_at_${n}`]))))), "Search") : null,
      x && x.questions ? h("p", { class: "muted small" }, `Mean reciprocal rank ${x.mrr} over ${x.questions} questions. Most questions have their evidence in one document, so the second line can hardly be more than 100, 33 and 20 %.${x.asked_to_rerank ? ` The passages were ordered again for ${x.reranked} of ${x.asked_to_rerank} questions.` : ""}`) : null,
      h("details", {}, h("summary", {}, "By kind and difficulty of the question"), h("div", { class: "form-grid" }, groups("Category", s.by_category), groups("Difficulty", s.by_difficulty))),
      h("p", { class: "muted small" }, `${p.requests} requests, ${p.prompt_tokens.toLocaleString()} tokens to the model, ${p.completion_tokens.toLocaleString()} tokens back`, p.without_token_count ? ` (${p.without_token_count} answers without a count)` : "",
        s.cost && r.evidence === "external" ? `. ${costText(s.cost)}` : ".", s.human.judged ? ` You judged ${s.human.judged} answer(s) and changed the grade of ${s.human.changed}.` : "")));
  }
  const costText = (c) => `Known costs: $${c.usd.toFixed(6)} (${c.reported} request(s) with a price from the provider, ${c.estimated} estimated${c.unknown ? `, ${c.unknown} without a known price` : ""}).`;
  const groups = (name, by) => (Object.keys(by || {}).length > 1 ? table([name, "Handled well", "Counted"], Object.entries(by).map(([k, v]) => h("tr", {}, h("th", { scope: "row" }, k.replaceAll(/[-_]/g, " ")), h("td", {}, percent(v.n ? v.k / v.n : null), meter(v.n ? v.k / v.n : 0, `${k}: ${v.k} of ${v.n}`)), h("td", {}, `${v.k} of ${v.n}`))), name) : null);

  const bad = (i) => i.status !== "done" || !(i.human_outcome ? i.human_outcome === "right" : r.kind === "app" ? i.outcome === "passed" : (i.result.grade || {}).handled_well ?? (i.result.grade || {}).passed);
  function drawList() {
    const cats = [...new Set(r.items.map((i) => i.category))], done = r.items.filter((i) => i.status !== "pending");
    const choice = select([{ value: "", label: `All (${r.items.length})` }, { value: "!", label: `Only what went wrong (${done.filter(bad).length})` }, ...cats.map((c) => ({ value: c, label: c.replaceAll(/[-_]/g, " ") }))], show,
      { "aria-label": "Which ones", onchange: (e) => { show = e.target.value; drawList(); } });
    const closed = r.closed ? h("div", { class: "notice" }, h("p", {}, "This set is held out: it measures at the end what was built with other questions. The numbers above are all you need for that. Whoever reads the single answers knows the questions from then on, so the set is not unseen any more, and every later result of it will say so."),
      h("button", { onclick: async () => { if (await confirmDialog("Read the single answers?", "This cannot be taken back. Later evaluations with this set say that it was read before.", "Read them", true)) { try { await post(`${url}/answers`); seen = ""; await load(); } catch (e) { errorToast(e); } } } }, "Read the answers")) : null;
    const mine = r.items.filter((i) => !show || (show === "!" ? i.status !== "pending" && bad(i) : i.category === show));
    fill(list, h("div", { class: "row wrap" }, h("h2", {}, r.kind === "app" ? "Situations" : "Answers"), h("span", { class: "spacer" }), choice), closed, mine.length ? mine.map(item) : h("div", { class: "empty" }, show === "!" ? "Nothing went wrong." : "Nothing here."));
  }
  function item(i) {
    const c = i.case || {}, o = i.status === "done" ? OUTCOMES[i.outcome] || [i.outcome, "muted"] : [{ pending: "not yet", running: "running", error: "no answer", uncertain: "unknown" }[i.status], i.status === "pending" ? "muted" : i.status === "running" ? "info" : "error"];
    const box = h("details", { class: "task eval-item", open: open.has(i.id), ontoggle: (e) => { if (e.target.open) open.add(i.id); else open.delete(i.id); if (e.target.open && box.children.length < 2) box.append(body(i, c)); } },
      h("summary", {}, badge(...o), i.human_outcome ? badge(`you: ${i.human_outcome}`, "info") : null, ` ${i.result.title || c.title || c.question || i.case_id}`, r.config.repetitions > 1 ? h("span", { class: "muted small" }, ` · ${i.repetition}.`) : null));
    if (open.has(i.id)) box.append(body(i, c));
    return box;
  }
  function body(i, c) {
    if (r.closed) return h("p", { class: "muted small" }, "Not shown: the set is held out.");
    const x = i.result, line = (k, v) => (v === null || v === undefined || v === "" ? null : [h("dt", {}, k), h("dd", {}, v)]);
    if (r.kind === "app") return h("div", {}, x.error ? h("p", { class: "error" }, x.error) : null, x.checks ? table(["", "Checked", "Observed", "Expected"], x.checks.map((k) => h("tr", {}, h("td", {}, k.ok ? "✓" : "✗"), h("td", {}, k.what), h("td", { class: "wrap-any" }, JSON.stringify(k.got)), h("td", { class: "wrap-any" }, k.ok ? "the same" : JSON.stringify(k.expected)))), "Checks") : null);
    const judge = async (outcome) => {
      const note = h("input", { value: i.human_note, maxlength: 1000 });
      if (outcome && (await modal(outcome === "right" ? "This answer is right" : "This answer is wrong", h("label", {}, "Why (optional)", note), [{ label: "Save", value: "ok", class: "primary" }])) !== "ok") return;
      try { await api("PATCH", `${url}/items/${i.id}`, { outcome, note: outcome ? note.value : "" }); toast("Saved", "ok"); seen = ""; await load(); } catch (e) { errorToast(e); }
    };
    return h("div", {}, h("dl", { class: "kv" }, line(c.task ? "Task" : "Question", c.task || c.question), line("A right answer contains", (c.must || []).map((g) => g.join(" or ")).join("; ")), line("It must not say", (c.must_not || []).flat().join("; ")),
      c.answerability && c.answerability !== "answerable" ? line("The documents", c.answerability === "partial" ? "answer only a part of it" : "do not answer this") : null, line("Evidence", (c.evidence || []).map((e) => h("div", {}, h("q", {}, e.quote), ` (${e.doc})`))),
      line("Answer", x.code ? null : h("div", { class: "pre-wrap" }, x.answer || "–")), line("Sources", (x.citations || []).length ? x.citations.map((s) => h("div", { class: "small" }, `[${s.n}] ${s.path}, lines ${s.start_line} to ${s.end_line}`)) : null),
      line("Found by the search", (x.found || []).join(", ")), line("Values in no document", ((x.grade || {}).invented || []).join(", ")), line("Tests", x.tests ? `${x.tests.counts.passed} passed, ${x.tests.counts.failed} failed, ${x.tests.counts.errors} errors` : null),
      line("Search", x.without_vectors ? `by words only: ${x.without_vectors}` : null), line("Error", x.error), line("Your note", i.human_note), line("Time", x.ms ? `${seconds(x.ms)}, first word after ${seconds(x.first_token_ms)}` : null)),
    x.code ? h("details", {}, h("summary", {}, "Code"), h("pre", { class: "code" }, x.code)) : null, x.tests ? h("details", {}, h("summary", {}, "Output of the tests"), h("pre", { class: "code" }, x.tests.output)) : null,
    i.status === "done" ? h("div", { class: "row wrap" }, h("span", { class: "muted small" }, "The rule can be wrong. In your view this answer is"), h("button", { onclick: () => judge("right") }, "Right"), h("button", { onclick: () => judge("wrong") }, "Wrong"),
      i.human_outcome ? h("button", { class: "link", onclick: () => judge("") }, "Take my judgement back") : null) : null);
  }
  async function approve() {
    const c = await get(`${url}/code`);
    const x = await modal("Code that a model wrote", h("div", {}, h("p", {}, "Read it before you let it run. It runs in the sandbox without network, together with tests that the model did not see, and is deleted afterwards."),
      c.possible ? null : h("p", { class: "notice warn" }, "The sandbox is switched off on this server, so nothing can run."),
      c.runs.map((q) => h("details", { open: true }, h("summary", {}, `${q.title}: ${q.path}`), h("pre", { class: "code" }, q.code), h("div", { class: "muted small" }, "Command: ", h("code", {}, q.command))))),
    c.possible ? [{ label: `Run these ${c.runs.length} in the sandbox`, value: "ok", class: "primary" }] : []);
    if (x === "ok") { await post(`${url}/code`, { digest: c.digest }); await load(); }
  }
  async function load() {
    const n = await get(url);
    if (!current()) return;
    const mark = JSON.stringify([n.status, n.reason, n.stopping, n.closed, n.progress, n.items.map((i) => [i.status, i.outcome, i.human_outcome])]);
    r = n;
    if (mark !== seen) { seen = mark; const y = page.scrollTop; drawHead(); drawNumbers(); drawList(); page.scrollTop = y; }
    again(page, current, load, ["queued", "running"].includes(r.status));
  }
  await load();
}

// ---- two beside each other -------------------------------------------------------------------------------------------------------------------
async function compare(page, a, b, current) {
  const c = await get(`/api/evaluations/compare?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`);
  if (!current()) return;
  const points = (d) => `${d > 0 ? "+" : ""}${Math.round(d * 1000) / 10} points`;
  const names = (title, l, text) => h("section", {}, h("h3", {}, `${title} (${l.length})`), l.length ? h("p", {}, l.join(", ")) : h("p", { class: "muted" }, text));
  fill(page, back(), h("h1", {}, "Comparison"),
    h("div", { class: "cards" }, [["First", c.a], ["Second", c.b]].map(([t, x]) => h("section", { class: "card" }, h("div", { class: "muted small" }, t), h("a", { href: `#/evaluation/${x.id}` }, x.title), h("div", {}, evidence(x.evidence), h("span", { class: "muted small" }, ` ${fmtTime(x.created_at)}`))))),
    c.notes.map((n) => h("p", { class: c.comparable ? "notice" : "notice warn" }, n)),
    Object.keys(c.numbers || {}).length ? table(["What", "First", "Second", "Difference"], Object.entries(c.numbers).map(([k, v]) => h("tr", {}, h("th", { scope: "row" }, METRICS[k][0]), h("td", {}, `${percent(v.a.rate)} (${v.a.k} of ${v.a.n})`), h("td", {}, `${percent(v.b.rate)} (${v.b.k} of ${v.b.n})`),
      h("td", {}, v.good === null ? "the same" : badge(`${v.good ? "better" : "worse"} ${points(v.difference)}`, v.good ? "ok" : "error")))), "Numbers") : null,
    c.kind ? [names("Worse than before", c.worse, c.missing.length ? "Nothing that has a result in both runs." : "Nothing got worse."), c.missing.length ? names("Without a result in the second run", c.missing, "") : null, names("Better than before", c.better, "Nothing got better."),
      c.regression_rate && c.regression_rate.n ? h("p", { class: "small" }, `Of the ${c.regression_rate.n} cases that were always right in the first run, ${c.regression_rate.k} are not any more.`) : null,
      c.observed_differently ? names("Passed or failed the same way, but something else was observed", c.observed_differently, "Nothing.") : null] : null,
    Object.keys(c.settings || {}).length ? [h("h3", {}, "Different settings"), table(["Setting", "First", "Second"], Object.entries(c.settings).map(([k, [x, y]]) => h("tr", {}, h("th", { scope: "row" }, k.replaceAll("_", " ")), h("td", {}, String(x ?? "–")), h("td", {}, String(y ?? "–")))), "Settings")] : null);
}

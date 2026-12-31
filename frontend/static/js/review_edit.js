// The form for the reviewers of a review: who, with which part, and within which limits. The stored form is a definition with stages.
import { modelPicker } from "./models.js";
import { badge, fill, h, select } from "./ui.js";

export const ROLES = {
  code_reviewer: "Correctness: bugs, errors, resources", security_auditor: "Security", adversarial_reviewer: "Hostile input, failures, concurrency",
  test_generator: "Missing tests", planner: "Plan and risks", implementer: "Concrete changes",
};
const LIMITS = { max_model_requests: 12, max_runtime_s: 3600, max_context_tokens: 24000, max_answer_tokens: 3000, max_parallel: 2, max_attempts_per_step: 2, max_cost_usd: null };
export const plainKey = (key) => key.replaceAll("_", " ");

/** Can this definition be shown as a form? One group of reviewers, then perhaps a second look, then perhaps a summary. */
export const isSimple = (d) => ["independent", "independent,cross_review", "independent,synthesize", "independent,cross_review,synthesize"].includes(d.stages.map((s) => s.type).join());

export function definitionEditor(definition, classification = "") {
  let def = structuredClone(definition);
  let cls = classification;
  const el = h("div", { class: "review-edit" });
  let read = () => def;
  const stage = (type) => def.stages.find((s) => s.type === type);

  const reviewerRow = (r) => {
    const who = modelPicker(cls, r, {});
    const role = select(Object.entries(ROLES).map(([value, label]) => ({ value, label })), r.role, { "aria-label": "What it looks for" });
    const focus = h("input", { value: r.focus || "", maxlength: 500, placeholder: "Its own part, for example: only the calculation of discounts", "aria-label": "Its own part" });
    const optional = h("input", { type: "checkbox", checked: !!r.optional });
    const get = () => {
      const out = { key: r.key, role: role.value, ...(who.get() || { provider_id: "", model: null }), optional: optional.checked };
      if (focus.value.trim()) out.focus = focus.value.trim();
      return out;
    };
    const drop = () => {
      def = read();
      const first = stage("independent");
      first.reviewers = first.reviewers.filter((x) => x.key !== r.key);
      draw();
    };
    return { get, el: h("fieldset", { class: "reviewer" }, h("legend", {}, plainKey(r.key)), who.el, h("div", { class: "row" }, role, focus),
      h("div", { class: "row wrap" }, h("label", { class: "check" }, optional, " The review may go on without it"), h("span", { class: "spacer" }),
        stage("independent").reviewers.length > 1 ? h("button", { type: "button", class: "link", onclick: drop }, "Remove") : null)) };
  };

  const addReviewer = () => {
    def = read();
    const list = stage("independent").reviewers;
    const key = [..."abcdefghijkl"].map((x) => `reviewer_${x}`).find((k) => !list.some((r) => r.key === k));
    list.push({ key, role: Object.keys(ROLES)[list.length % 4], provider_id: "", model: null, optional: true });
    draw();
  };

  const drawJson = () => {
    const json = h("textarea", { rows: 16, class: "mono", spellcheck: "false", value: JSON.stringify(def, null, 2), "aria-label": "Definition" });
    read = () => JSON.parse(json.value);
    fill(el, h("p", { class: "muted small" }, "This workflow has more stages than the form can show, so it is edited as it is stored."), json);
  };

  function draw() {
    if (!isSimple(def)) { drawJson(); return; }
    const rows = stage("independent").reviewers.map(reviewerRow);
    const rounds = stage("cross_review") ? stage("cross_review").rounds || 1 : 0;
    const cross = select([{ value: "0", label: "no" }, { value: "1", label: "once" }, { value: "2", label: "twice" }, { value: "3", label: "three times" }], String(rounds), { "aria-label": "Second look" });
    const sum = modelPicker(cls, (stage("synthesize") || {}).reviewer, { empty: "no summary" });
    const b = { ...LIMITS, ...def.budget };
    const limits = {};
    const limit = (k, label, attrs, scale = 1) => {
      const input = h("input", { type: "number", value: b[k] === null ? "" : b[k] / scale, ...attrs });
      limits[k] = { input, scale };
      return h("label", {}, label, input);
    };
    const box = h("div", { class: "limits" },
      limit("max_model_requests", "Requests, at most", { min: 1, max: 200 }),
      limit("max_runtime_s", "Minutes, at most", { min: 1, max: 1440 }, 60),
      limit("max_cost_usd", "US dollars, at most (empty: no limit of its own)", { min: 0, step: "any", placeholder: "no limit" }),
      limit("max_context_tokens", "Tokens of material", { min: 1000, max: 400000 }),
      limit("max_answer_tokens", "Tokens of an answer", { min: 256, max: 16000 }),
      limit("max_parallel", "At the same time", { min: 1, max: 8 }));
    read = () => {
      const stages = [{ ...stage("independent"), reviewers: rows.map((r) => r.get()) }];
      if (Number(cross.value)) stages.push({ name: "cross_review", ...stage("cross_review"), type: "cross_review", rounds: Number(cross.value) });
      const who = sum.get();
      const old = stage("synthesize") || {};
      // The findings are there without a summary, so one that fails must not hold them back.
      if (who) stages.push({ name: "synthesis", ...old, type: "synthesize", reviewer: { key: "synthesizer", role: "final_synthesizer", optional: true, ...old.reviewer, ...who } });
      const budget = { ...b };
      for (const [k, { input, scale }] of Object.entries(limits)) {
        if (input.value !== "") budget[k] = Number(input.value) * scale;
        else if (k === "max_cost_usd") budget[k] = null;
      }
      return { stages, budget };
    };
    fill(el, h("p", { class: "muted small" }, "Every reviewer gets the same material and does not see the others. Different models find different things; the same model twice mostly repeats itself."),
      rows.map((r) => r.el),
      rows.length < 8 ? h("button", { type: "button", onclick: addReviewer }, "Add a reviewer") : null,
      h("label", {}, "Second look: each reviewer judges the findings of the others", cross),
      h("label", {}, "Summary of the findings by", sum.el),
      h("details", {}, h("summary", {}, "Limits"), box));
  }
  draw();
  return { el, get: () => structuredClone(read()), setClassification: (c) => { try { def = read(); } catch { return; } cls = c; draw(); } };
}

const PLACES = { local: "this computer", private_remote: "another computer of yours", cloud: "an external service" };

/** What the server says about a review before it is started. Returns the element, and whether something is in the way. */
export function checkResult(r) {
  const row = (x) => h("li", {}, h("strong", {}, plainKey(x.key)), ` · ${ROLES[x.role] || plainKey(x.role)} · ${x.name} / ${x.model || "default model"} `,
    x.simulated ? badge("simulated", "warn") : badge(PLACES[x.locality] || x.locality, x.locality === "cloud" ? "warn" : "ok"),
    x.problem ? h("div", { class: "error" }, x.optional ? "Left out: " : "Not possible: ", x.problem) : ` ${x.requests} request${x.requests === 1 ? "" : "s"}`);
  const files = r.files.length ? `, ${r.files.length} file${r.files.length === 1 ? "" : "s"}` : "";
  return { blocked: r.reviewers.some((x) => x.problem && !x.optional), el: h("div", {},
    r.independence.warnings.map((w) => h("p", { class: "warn-box small" }, `${w}.`)),
    h("ul", { class: "plain small check-list" }, r.reviewers.map(row)),
    h("dl", { class: "kv" }, h("dt", {}, "Data class"), h("dd", {}, badge(r.classification)),
      h("dt", {}, "Material"), h("dd", {}, `about ${r.input_tokens} tokens${files} for each reviewer`),
      h("dt", {}, "Requests"), h("dd", {}, `up to ${r.requests}, limit ${r.budget.max_model_requests}`),
      h("dt", {}, "Cost limit"), h("dd", {}, r.budget.max_cost_usd === null ? "none of its own; the rules of each provider hold" : `$${r.budget.max_cost_usd} for the whole review`)),
    r.cut_chars ? h("p", { class: "warn-box small" }, `The last ${r.cut_chars} characters do not fit into the limit for the material and will not be reviewed. Choose fewer files, or raise the limit.`) : null,
    r.requests > r.budget.max_model_requests ? h("p", { class: "warn-box small" }, "The limit of requests is lower than what this review needs. It will stop there, and you can continue it.") : null) };
}

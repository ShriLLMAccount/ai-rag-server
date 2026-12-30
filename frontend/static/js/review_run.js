// One review: the joined findings with what could be checked about each, the user's decisions, and what every reviewer did.
import { startWith } from "./agent.js";
import { download, get, post, put } from "./api.js";
import { refreshProviders, state } from "./app.js";
import { renderMarkdown } from "./markdown.js";
import { modelPicker } from "./models.js";
import { ROLES, plainKey } from "./review_edit.js";
import { badge, confirmDialog, errorToast, fill, fmtTime, h, menu, modal, statusBadge, toast } from "./ui.js";

export const SEV_KIND = { critical: "error", high: "error", medium: "warn", low: "info", info: "muted" };
const CHECK = {
  found: ["quoted text is there", "ok", "AIRAG found the quoted text in the reviewed files. That shows the place, not that the finding is right."],
  elsewhere: ["quoted text is in another file", "warn", "The reviewer named another file than the one in which the quoted text stands."],
  no_quote: ["nothing quoted", "muted", "The reviewer gave no code, or too little to look it up."],
  not_found: ["quoted text does not exist", "error", "The quoted text stands nowhere in the reviewed files. The finding is probably invented."],
  no_files: ["cannot be looked up", "muted", "What was reviewed did not consist of files."],
};
const SAYS = { quote: "Code", observed: "Observed", expected: "Expected", evidence: "Evidence", reproduction: "To reproduce", test: "Proposed test", remediation: "Correction" };
const DECISION = { open: ["open", "muted"], confirmed: ["confirmed by you", "error"], rejected: ["rejected by you", "muted"], fixed: ["marked as corrected", "ok"] };
const ACTIVE = ["pending", "running"];
const FILTERS = [["all", "All", () => true], ["open", "Open", (f) => f.status === "open"], ["confirmed", "Confirmed", (f) => f.status === "confirmed"],
  ["disputed", "Reviewers disagree", (f) => f.disagreement.length > 0], ["doubt", "Quoted text missing", (f) => f.check.state === "not_found"]];

const seconds = (s) => (s < 90 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`);
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const model = (x) => {
  const served = x.served || (x.info || {}).served_model; // what the provider says it has really run
  return `${x.provider_id}/${x.model || "default"}${served ? `, answered by ${served}` : ""}`;
};

function cost(c) {
  if (!c || !c.requests) return "no request that can cost money";
  const known = `$${c.usd.toFixed(4)}${c.estimated ? " (partly estimated)" : ""}`;
  return c.unknown ? `${known}, and ${plural(c.unknown, "request")} of unknown cost` : known;
}

/** Draws the run into ``body`` and keeps it up to date while it works. Returns a function that ends that. */
export async function viewRun(body, runId) {
  const open = new Set(); // what the user opened stays open when the page is drawn again
  let filter = "all";
  let timer = null;
  let ended = false;
  let seen = "";
  const url = `/api/workflow-runs/${runId}`;
  const keep = (id, attrs = {}) => ({ ...attrs, open: open.has(id), ontoggle: (e) => { if (e.target.open) open.add(id); else open.delete(id); } });

  const load = async () => {
    clearTimeout(timer);
    const run = await get(url);
    if (ended) return;
    const mark = JSON.stringify([run.status, run.error, run.steps.map((s) => [s.status, s.attempts]), run.joined.map((f) => [f.id, f.status, f.note])]);
    if (mark !== seen) { seen = mark; draw(run); }
    if (ACTIVE.includes(run.status)) timer = setTimeout(look, 2500);
  };
  const look = () => load().catch((e) => { console.warn(e); if (!ended) timer = setTimeout(look, 8000); }); // one look that failed must not be the last one
  const act = (fn) => async () => { try { await fn(); await load(); } catch (e) { errorToast(e); } };

  const cancel = act(async () => {
    if (await confirmDialog("Cancel run", "Stop this review? What has been found so far is kept.", "Cancel run", true)) await post(`${url}/cancel`);
  });
  const again = async () => {
    const ok = await confirmDialog("Review again", "The same reviewers look at the present state of the same files. The findings are then compared with these.", "Start");
    if (!ok) return;
    try { location.hash = `#/reviews/runs/${(await post(`${url}/again`)).id}`; } catch (e) { errorToast(e); }
  };

  function draw(run) {
    const done = run.steps.filter((s) => !ACTIVE.includes(s.status)).length;
    const active = ACTIVE.includes(run.status);
    const fromAgent = run.input.target && run.input.target.origin === "agent";
    const top = body.scrollTop;
    fill(body,
      h("div", { class: "row wrap" }, h("a", { href: "#/reviews/runs" }, "← All reviews"), h("h2", {}, run.title), statusBadge(run.status), badge(run.classification), h("span", { class: "spacer" }),
        active ? h("button", { class: "danger", onclick: cancel }, "Cancel") : null,
        ["paused", "budget_exhausted", "failed"].includes(run.status) ? h("button", { class: "primary", onclick: () => resume(run) }, "Go on…") : null,
        !active && !fromAgent ? h("button", { onclick: again }, "Review again") : null,
        run.joined.length || run.final_report ? menu("Report", [
          { label: "Download as Markdown", run: () => download(`${url}/report`, `review-${runId}.md`) },
          { label: "Download as JSON", run: () => download(`${url}/report?format=json`, `review-${runId}.json`) }], { title: "Report", align: "right" }) : null),
      run.error ? h("p", { class: "error" }, run.error) : null,
      h("p", { class: "muted small" }, active ? h("span", { role: "status" }, `Step ${Math.min(done + 1, run.steps.length)} of ${run.steps.length} · `) : null,
        `${run.usage.model_requests || 0} of at most ${plural(run.budget.max_model_requests, "request")} · ${run.usage.prompt_tokens || 0} tokens in, ${run.usage.completion_tokens || 0} out · cost: ${cost(run.cost)}`,
        run.usage.runtime_s ? ` · worked for ${seconds(run.usage.runtime_s)}` : "", ` · started ${fmtTime(run.created_at)}`),
      run.independence.warnings.map((w) => h("p", { class: "warn-box small" }, `${w}.`)),
      run.input.cut ? h("p", { class: "warn-box small" }, `The last ${run.input.cut} characters of the material did not fit and were not reviewed.`) : null,
      findingsPart(run, active), earlierPart(run), summaryPart(run), stepsPart(run));
    body.scrollTop = top;
  }

  function findingsPart(run, active) {
    const known = FILTERS.map(([k, label, test]) => [k, label, run.joined.filter(test)]);
    const shown = (known.find(([k]) => k === filter) || known[0])[2];
    const chips = run.joined.length > 1 ? h("div", { class: "row wrap" }, known.filter(([k, , list]) => k === "all" || k === filter || list.length).map(([k, label, list]) => h("button", {
      class: `chip-button ${filter === k ? "active" : ""}`, "aria-pressed": String(filter === k), onclick: () => { filter = k; draw(run); } }, `${label} ${list.length}`))) : null;
    const none = active ? "Nothing reported yet." : run.steps.some((s) => s.status === "completed") ? "No findings were reported. That does not show that there are none." : "No reviewer has answered.";
    return h("section", { class: "card", "aria-label": "Findings" }, h("h3", {}, "Findings"),
      h("p", { class: "muted small" }, "These are statements of models. That several agree is no proof. Look at the code before you decide."),
      chips, run.joined.length ? shown.map((f) => finding(run, f)) : h("p", { class: "muted" }, none));
  }

  function finding(run, f) {
    const [checked, kind, why] = CHECK[f.check.state];
    const project = state.projects.find((p) => p.id === run.project_id);
    const inProject = project && (run.input.files || []).includes(f.file);
    const others = f.verdicts.filter((v) => !v.own);
    const text = (key, label) => (f[key] ? [h("dt", {}, label), h("dd", {}, f[key])] : []);
    const decide = (status) => act(async () => {
      let note = f.note;
      if (status === "rejected") {
        const input = h("textarea", { rows: 3, value: f.note, maxlength: 2000 });
        if ((await modal("Reject this finding", h("label", {}, "Why (optional)", input), [{ label: "Reject", value: "ok", class: "primary" }])) !== "ok") return;
        note = input.value.trim();
      }
      await put(`${url}/findings/${f.id}`, { status, note });
    });
    const toAgent = () => startWith(run.project_id, {
      request: [`Correct this finding of a review: ${f.title}`, f.file ? `Place: ${f.file}${f.line ? `:${f.line}` : ""}` : "", f.observed ? `Observed: ${f.observed}` : "",
        f.expected ? `Expected: ${f.expected}` : "", f.reproduction ? `How to reproduce: ${f.reproduction}` : "", f.remediation ? `Proposed correction: ${f.remediation}` : ""].filter(Boolean).join("\n"),
      criteria: f.expected, relevant: f.file });
    return h("details", keep(f.id, { class: `finding-row ${f.status}`, dataset: { row: f.id } }),
      h("summary", {}, badge(f.severity, SEV_KIND[f.severity]), " ", h("strong", {}, `F${f.number} ${f.title}`), " ", f.file ? h("code", {}, f.file + (f.line ? `:${f.line}` : "")) : null, " ",
        h("span", { title: why }, badge(f.check.before ? "quoted text is in the version before the change" : checked, kind)), f.models > 1 ? badge(`${f.models} models`, "info") : null, f.simulated ? badge("simulated", "warn") : null,
        f.disputed_by ? badge(`disputed by ${f.disputed_by}`, "warn") : null, f.confirmed_by ? badge(`confirmed by ${plural(f.confirmed_by, "other model")}`, "info") : null,
        f.status === "open" ? null : badge(...DECISION[f.status])),
      f.quote ? h("pre", { class: "console" }, f.quote) : null,
      h("dl", { class: "kv" }, text("observed", "Observed"), text("expected", "Expected"), f.evidence && f.evidence !== f.quote ? text("evidence", "Evidence") : null, text("reproduction", "To reproduce"),
        text("test", "Proposed test"), text("remediation", "Correction"), f.confidence ? [h("dt", {}, "Confidence"), h("dd", {}, `${f.confidence}, says the model itself`)] : null,
        h("dt", {}, f.members.every((m) => m.cross) ? "Second look by" : "Reported by"), h("dd", {}, f.members.map((m) => h("div", {}, `${plainKey(m.reviewer)} (${model(m)}), as ${m.severity}`,
          Object.keys(m.says || {}).length ? h("details", keep(`${f.id}.${m.reviewer}.${m.ref}`), h("summary", { class: "small" }, "In its own words"), h("dl", { class: "kv" }, Object.entries(m.says).map(([k, t]) => [h("dt", {}, SAYS[k] || k), h("dd", {}, t)]))) : ""))),
        f.verdicts.length ? [h("dt", {}, "Second look"), h("dd", {}, f.verdicts.map((v) => h("div", {}, badge(v.verdict, { confirmed: "info", disputed: "warn" }[v.verdict] || "muted"), " ",
          `${plainKey(v.reviewer)} (${model(v)})${v.own ? ", the same model as the reporter" : ""}${v.reason ? `: ${v.reason}` : ""}`)))] : null,
        f.disagreement.length ? [h("dt", {}, "Disagreement"), h("dd", {}, `about ${f.disagreement.join("; ")}`)] : null,
        f.note ? [h("dt", {}, "Your note"), h("dd", {}, f.note)] : null),
      !others.length && f.members.length === 1 && run.independence.models > 1 ? h("p", { class: "muted small" }, "Only one reviewer says this.") : null,
      h("div", { class: "row wrap" },
        f.status === "confirmed" ? null : h("button", { onclick: decide("confirmed") }, "Confirm"),
        f.status === "rejected" ? null : h("button", { onclick: decide("rejected") }, "Reject…"),
        f.status === "fixed" ? null : h("button", { onclick: decide("fixed") }, "Mark as corrected"),
        f.status === "open" ? null : h("button", { class: "link", onclick: decide("open") }, "Reopen"),
        h("span", { class: "spacer" }),
        inProject ? h("button", { onclick: () => { sessionStorage.setItem("code.project", run.project_id); sessionStorage.setItem("code.open", f.file); location.hash = "#/code"; } }, "Open the file") : null,
        project && !f.simulated ? h("button", { onclick: toAgent, title: "Opens the form for a new task. Nothing starts by itself." }, "Prepare a task for the agent") : null));
  }

  function earlierPart(run) {
    const e = run.earlier;
    if (!e) return null;
    const number = (id) => (run.joined.find((f) => f.id === id) || {}).number;
    return h("section", { class: "card" }, h("h3", {}, "Compared with the earlier review"),
      h("p", { class: "small" }, h("a", { href: `#/reviews/runs/${e.id}` }, `${e.title}, ${fmtTime(e.created_at)}`)),
      h("ul", { class: "small" }, h("li", {}, `${Object.keys(e.again).length} reported again${Object.keys(e.again).length ? `: ${Object.keys(e.again).map((id) => `F${number(id)}`).join(", ")}` : ""}`),
        h("li", {}, `${e.new.length} new${e.new.length ? `: ${e.new.map((id) => `F${number(id)}`).join(", ")}` : ""}`),
        h("li", {}, `${e.not_again.length} not reported again`, e.not_again.length ? h("ul", {}, e.not_again.map((o) => h("li", {}, badge(o.severity, SEV_KIND[o.severity]), o.title))) : null)),
      e.not_again.length ? h("p", { class: "muted small" }, "That a finding is not reported again does not show that it is corrected: models do not say the same every time.") : null);
  }

  function summaryPart(run) {
    const s = run.steps.filter((x) => x.role === "final_synthesizer" && x.status === "completed" && x.output_text).pop();
    return s ? h("section", { class: "card" }, h("h3", {}, "Summary"), h("p", { class: "muted small" }, `Written by ${model(s)} from the findings above.`), renderMarkdown(s.output_text)) : null;
  }

  function stepsPart(run) {
    return h("section", { class: "card" }, h("h3", {}, "What each reviewer did"), run.steps.map((s) => h("details", keep(s.id, { class: "step" }),
      h("summary", {}, statusBadge(s.status), " ", h("strong", {}, plainKey(s.reviewer_key)), ` · ${s.stage.startsWith("cross") || s.role === "final_synthesizer" ? plainKey(s.stage) : ROLES[s.role] || plainKey(s.role)} · ${model(s)}`,
        s.info.simulated ? badge("simulated", "warn") : null, s.optional ? h("span", { class: "muted small" }, " (optional)") : null,
        s.findings && s.findings.length ? h("span", { class: "muted small" }, ` · ${plural(s.findings.length, "finding")}`) : null,
        s.info.verdicts && s.info.verdicts.length ? h("span", { class: "muted small" }, ` · ${plural(s.info.verdicts.length, "judgement")}`) : null,
        s.attempts > 1 ? h("span", { class: "muted small" }, ` · ${s.attempts} attempts`) : null, s.info.cut ? badge("cut off", "warn") : null),
      s.error ? h("p", { class: `small ${s.status === "skipped" ? "muted" : "error"}` }, s.error) : null,
      s.status === "completed" && !s.findings && s.role !== "final_synthesizer" ? h("p", { class: "warn-box small" }, "The answer has no form that can be read, so nothing of it is in the list of findings. Read it below.") : null,
      s.started_at && s.finished_at ? h("p", { class: "muted small" }, `Answered after ${seconds(s.finished_at - s.started_at)}`, s.info.tokens_in ? `, ${s.info.tokens_in} tokens in, ${s.info.tokens_out || 0} out` : "") : null,
      s.output_text ? h("details", {}, h("summary", { class: "small" }, "The answer as it came"), h("pre", { class: "console" }, s.output_text)) : null)));
  }

  async function resume(run) {
    await refreshProviders();
    const b = run.budget;
    const req = h("input", { type: "number", min: 1, max: 200, value: run.status === "budget_exhausted" ? Math.min(200, b.max_model_requests + 6) : b.max_model_requests });
    const minutes = h("input", { type: "number", min: 1, max: 1440, value: Math.round(b.max_runtime_s / 60) });
    const usd = h("input", { type: "number", min: 0, step: "any", value: b.max_cost_usd ?? "", placeholder: "no limit" });
    const failed = run.steps.filter((s) => s.status === "failed").map((s) => {
      const other = modelPicker(run.classification, {}, { empty: "ask the same one again" });
      const without = h("input", { type: "checkbox" });
      return { s, other, without, el: h("fieldset", {}, h("legend", {}, `${plainKey(s.reviewer_key)} (${model(s)})`), h("p", { class: "error small" }, s.error || "failed"),
        h("label", {}, "Who answers now", other.el), h("label", { class: "check" }, without, " Go on without this reviewer")) };
    });
    const send = async () => {
      const replace = {};
      for (const f of failed) if (!f.without.checked && f.other.get()) replace[f.s.reviewer_key] = { provider_id: f.other.get().provider_id, model: f.other.get().model || "" };
      await post(`${url}/resume`, { budget: { max_model_requests: Number(req.value), max_runtime_s: Number(minutes.value) * 60, max_cost_usd: usd.value === "" ? null : Number(usd.value) },
        without: failed.filter((f) => f.without.checked).map((f) => f.s.reviewer_key), replace });
      return true;
    };
    const r = await modal("Go on with this review", h("div", {}, h("p", {}, "What is finished is kept. Only the open steps are asked again."), failed.map((f) => f.el),
      h("div", { class: "limits" }, h("label", {}, "Requests, at most", req), h("label", {}, "Minutes, at most", minutes), h("label", {}, "US dollars, at most", usd))),
    [{ label: "Go on", value: "ok", class: "primary", run: send }]);
    if (r) { toast("The review goes on.", "ok"); load().catch(errorToast); }
  }

  await load();
  return () => { ended = true; clearTimeout(timer); };
}

// Multi-model review workflows: start runs, follow progress, read findings and reports; agent handoff records.
import { download, get, post, put } from "./api.js";
import { refreshProjects, refreshProviders, state } from "./app.js";
import { renderMarkdown } from "./markdown.js";
import { CLASSIFICATIONS, badge, clear, confirmDialog, drawing, errorToast, fmtTime, h, modal, select, statusBadge, toast } from "./ui.js";

let timer = null;
const SEV_KIND = { critical: "error", high: "error", medium: "warn", low: "info", info: "muted" };
const ROLES = ["planner", "implementer", "code_reviewer", "security_auditor", "test_generator", "adversarial_reviewer", "final_synthesizer"];

function stopPolling() { if (timer) clearTimeout(timer); timer = null; }

export async function mount(view) {
  const current = drawing(view);
  await Promise.all([refreshProjects(), refreshProviders()]);
  if (!current()) return;
  const sub = (location.hash.split("/")[2] || "runs");
  const tabs = [["runs", "Review runs"], ["new", "Start review"], ["workflows", "Workflows"], ["tasks", "Handoff records"]];
  view.append(h("div", { class: "toolbar" }, ...tabs.map(([k, l]) => h("a", { href: `#/reviews/${k}`, class: `tab-link ${sub === k ? "active" : ""}` }, l))));
  const body = h("div", { class: "page" });
  view.append(body);
  const fn = { runs: viewRuns, new: viewNew, workflows: viewWorkflows, tasks: viewTasks }[sub] || viewRuns;
  await fn(body, location.hash.split("/")[3]);
}

export function unmount() { stopPolling(); }

// -- runs -------------------------------------------------------------------------------------------
async function viewRuns(body, runId) {
  if (runId) return viewRun(body, runId);
  const runs = await get("/api/workflow-runs");
  if (!runs.length) {
    body.append(h("p", { class: "muted" }, "No review runs yet. ", h("a", { href: "#/reviews/new" }, "Start a review"), "."));
    return;
  }
  body.append(h("table", { class: "grid" },
    h("thead", {}, h("tr", {}, ...["Title", "Status", "Classification", "Requests", "Created", ""].map((x) => h("th", {}, x)))),
    h("tbody", {}, ...runs.map((r) => h("tr", {},
      h("td", {}, h("a", { href: `#/reviews/runs/${r.id}` }, r.title)),
      h("td", {}, statusBadge(r.status), r.error ? h("div", { class: "error small" }, r.error) : null),
      h("td", {}, badge(r.classification)),
      h("td", {}, `${r.usage.model_requests || 0} / ${r.budget.max_model_requests || "?"}`),
      h("td", {}, fmtTime(r.created_at)),
      h("td", {}, h("a", { href: `#/reviews/runs/${r.id}` }, "Open")))))));
  if (runs.some((r) => ["pending", "running"].includes(r.status))) {
    timer = setTimeout(() => { if (location.hash.startsWith("#/reviews")) mountAgain(); }, 4000);
  }
}

function mountAgain() {
  stopPolling();
  const view = clear(document.getElementById("view"));
  mount(view).catch(errorToast);
}

async function viewRun(body, runId) {
  const run = await get(`/api/workflow-runs/${runId}`);
  const active = ["pending", "running"].includes(run.status);
  const head = h("div", { class: "row wrap" },
    h("a", { href: "#/reviews/runs" }, "← All runs"),
    h("h2", {}, run.title), statusBadge(run.status), badge(run.classification),
    h("span", { class: "spacer" }),
    active ? h("button", { class: "danger", onclick: async () => {
      if (!(await confirmDialog("Cancel run", "Stop this review run? Completed steps are kept.", "Cancel run", true))) return;
      try { await post(`/api/workflow-runs/${runId}/cancel`); mountAgain(); } catch (e) { errorToast(e); }
    } }, "Cancel") : null,
    ["paused", "budget_exhausted", "failed"].includes(run.status) ? h("button", { class: "primary", onclick: () => resumeDialog(run) }, "Resume…") : null,
    run.final_report ? h("button", { onclick: () => download(`/api/workflow-runs/${runId}/report`, `review-${runId}.md`) }, "Download report") : null);
  body.append(head);
  if (run.error) body.append(h("p", { class: "error" }, run.error));
  const u = run.usage || {};
  const b = run.budget || {};
  body.append(h("p", { class: "muted small" },
    `Model requests ${u.model_requests || 0}/${b.max_model_requests} · tokens in ${u.prompt_tokens || 0} / out ${u.completion_tokens || 0}`,
    ` · runtime budget ${b.max_runtime_s}s · revision ${run.input && run.input.revision ? run.input.revision.slice(0, 12) : "(none)"}`,
    run.input && run.input.files && run.input.files.length ? ` · files ${run.input.files.length}` : "",
    ` · input ${run.input ? run.input.chars : 0} chars`));

  // Steps grouped by stage.
  const stages = new Map();
  for (const s of run.steps) { if (!stages.has(s.stage)) stages.set(s.stage, []); stages.get(s.stage).push(s); }
  for (const [stage, steps] of stages) {
    const sec = h("section", { class: "card" }, h("h3", {}, stage));
    for (const s of steps) {
      const det = h("details", { class: "step" },
        h("summary", {}, statusBadge(s.status), " ", h("strong", {}, s.reviewer_key), ` · ${s.role} · ${s.provider_id || "?"}/${s.model || "default"}`,
          s.optional ? h("span", { class: "muted small" }, " (optional)") : null,
          s.findings ? h("span", { class: "muted small" }, ` · ${s.findings.length} finding(s)`) : null,
          s.attempts > 1 ? h("span", { class: "muted small" }, ` · ${s.attempts} attempts`) : null));
      if (s.error) det.append(h("p", { class: "error small" }, s.error));
      if (s.findings && s.findings.length) det.append(findingsTable(s.findings));
      else if (s.findings) det.append(h("p", { class: "muted small" }, "No findings reported."));
      if (s.output_text) det.append(h("details", {}, h("summary", { class: "small" }, "Raw output"), h("pre", { class: "console" }, s.output_text)));
      sec.append(det);
    }
    body.append(sec);
  }
  if (run.final_report) {
    body.append(h("section", { class: "card" }, h("h3", {}, "Final report"), renderMarkdown(run.final_report)));
  }
  body.append(h("p", { class: "muted small" }, "Reviewers in the independent stage receive the same input with no access to each other's output. Model output is advisory: verify findings before acting on them."));
  if (active) timer = setTimeout(() => { if (location.hash.includes(runId)) mountAgain(); }, 2500);
}

function findingsTable(findings) {
  return h("table", { class: "grid small" },
    h("thead", {}, h("tr", {}, ...["Severity", "Finding", "Location", "Evidence", "Remediation"].map((x) => h("th", {}, x)))),
    h("tbody", {}, ...findings.map((f) => h("tr", {},
      h("td", {}, badge(f.severity, SEV_KIND[f.severity] || "")),
      h("td", {}, f.title, f.verdict ? h("div", { class: "muted" }, `verdict: ${f.verdict}`) : null),
      h("td", {}, f.file ? h("code", {}, f.file + (f.line ? `:${f.line}` : "")) : ""),
      h("td", {}, h("div", { class: "clip" }, f.evidence)),
      h("td", {}, h("div", { class: "clip" }, f.remediation))))));
}

async function resumeDialog(run) {
  const b = run.budget || {};
  const req = h("input", { type: "number", min: 1, max: 200, value: Math.min(200, (b.max_model_requests || 12) + 6) });
  const rt = h("input", { type: "number", min: 60, max: 86400, value: b.max_runtime_s || 3600 });
  const r = await modal("Resume run", h("div", {},
    h("p", {}, "Completed steps are kept; pending and failed steps run again."),
    h("label", {}, "Max model requests", req), h("label", {}, "Max runtime (s)", rt)), [{ label: "Resume", value: "ok", class: "primary" }]);
  if (r !== "ok") return;
  try {
    await post(`/api/workflow-runs/${run.id}/resume`, { budget: { max_model_requests: Number(req.value), max_runtime_s: Number(rt.value) } });
    mountAgain();
  } catch (e) { errorToast(e); }
}

// -- new run ----------------------------------------------------------------------------------------
async function viewNew(body) {
  const wfs = await get("/api/workflows");
  const wfSel = select(wfs.map((w) => ({ value: w.id, label: w.name + (w.builtin ? " (built-in)" : "") })), wfs[0] && wfs[0].id);
  const projSel = select([{ value: "", label: "— none (paste text) —" }, ...state.projects.map((p) => ({ value: p.id, label: p.name }))], "");
  const title = h("input", { value: "Review", maxlength: 200 });
  const paths = h("textarea", { rows: 4, placeholder: "One workspace path per line (e.g. src/app.py)" });
  const patchSel = select([{ value: "", label: "— no patch —" }], "");
  const text = h("textarea", { rows: 8, placeholder: "Code or text to review (treated as untrusted data)" });
  const instructions = h("textarea", { rows: 3, placeholder: "Focus areas, e.g. input validation and error handling" });
  const cls = select([{ value: "", label: "(project default / private)" }, ...CLASSIFICATIONS.map((c) => ({ value: c, label: c }))], "");
  const wfInfo = h("div", { class: "muted small" });
  const showWf = () => {
    const w = wfs.find((x) => x.id === wfSel.value);
    clear(wfInfo);
    if (!w) return;
    wfInfo.append(w.description || "", h("ul", { class: "plain" }, ...w.definition.stages.map((s) => h("li", {}, h("strong", {}, s.name), ` (${s.type}) `,
      ...(s.reviewers || (s.reviewer ? [s.reviewer] : [])).map((r) => badge(`${r.key}: ${r.role} @ ${r.provider_id}${r.model ? "/" + r.model : ""}`))))));
    const sim = JSON.stringify(w.definition).includes('"simulated"');
    if (sim) wfInfo.append(h("p", { class: "warn-box" }, "This workflow uses the simulated provider: its output is deterministic test text, not a real review. Create a workflow that names real providers under Workflows."));
  };
  wfSel.addEventListener("change", showWf);
  projSel.addEventListener("change", async () => {
    clear(patchSel).append(h("option", { value: "" }, "— no patch —"));
    if (!projSel.value) return;
    try {
      for (const p of await get(`/api/projects/${projSel.value}/patches`)) patchSel.append(h("option", { value: p.id }, `${p.title} (${p.status})`));
    } catch { /* ignore */ }
  });
  showWf();
  body.append(h("form", { class: "card form", onsubmit: async (e) => {
    e.preventDefault();
    try {
      const run = await post("/api/workflow-runs", {
        workflow_id: wfSel.value, project_id: projSel.value || null, title: title.value,
        paths: paths.value.split("\n").map((x) => x.trim()).filter(Boolean), text: text.value,
        patch_id: patchSel.value || null, instructions: instructions.value, classification: cls.value || null });
      toast("Review started", "ok");
      location.hash = `#/reviews/runs/${run.id}`;
    } catch (ex) { errorToast(ex); }
  } },
  h("h2", {}, "Start a multi-model review"),
  h("label", {}, "Workflow", wfSel), wfInfo,
  h("label", {}, "Title", title),
  h("label", {}, "Project", projSel),
  h("label", {}, "Files from the project workspace", paths),
  h("label", {}, "Patch to review", patchSel),
  h("label", {}, "Text", text),
  h("label", {}, "Instructions", instructions),
  h("label", {}, "Data classification", cls),
  h("p", { class: "muted small" }, "Every reviewer's provider must be approved for the classification, or the run is refused before any data is sent."),
  h("button", { class: "primary", type: "submit" }, "Start review")));
}

// -- workflows --------------------------------------------------------------------------------------
async function viewWorkflows(body) {
  const wfs = await get("/api/workflows");
  for (const w of wfs) {
    body.append(h("section", { class: "card" },
      h("h3", {}, w.name, " ", w.builtin ? badge("built-in") : null),
      h("p", { class: "muted" }, w.description || ""),
      h("details", {}, h("summary", {}, "Definition"), h("pre", { class: "console" }, JSON.stringify(w.definition, null, 2))),
      h("button", { onclick: () => editWorkflow(w) }, "Duplicate & edit")));
  }
  body.append(h("button", { class: "primary", onclick: () => editWorkflow(null) }, "New workflow"));
}

async function editWorkflow(base) {
  const providers = state.providers.filter((p) => p.enabled);
  const def = base ? structuredClone(base.definition) : {
    stages: [
      { name: "independent", type: "independent", reviewers: [
        { key: "reviewer_a", role: "code_reviewer", provider_id: providers[0] ? providers[0].id : "simulated" },
        { key: "reviewer_b", role: "security_auditor", provider_id: providers[1] ? providers[1].id : (providers[0] ? providers[0].id : "simulated") }] },
      { name: "cross_review", type: "cross_review", rounds: 1 },
      { name: "synthesis", type: "synthesize", reviewer: { key: "synthesizer", role: "final_synthesizer", provider_id: providers[0] ? providers[0].id : "simulated" } }],
    budget: { max_model_requests: 12, max_runtime_s: 3600, max_context_tokens: 24000, max_parallel: 2, max_attempts_per_step: 2 } };
  const name = h("input", { value: base ? `${base.name}-copy` : "my-review", maxlength: 100 });
  const desc = h("input", { value: base ? base.description : "", maxlength: 2000 });
  const json = h("textarea", { rows: 18, class: "mono", spellcheck: "false", value: JSON.stringify(def, null, 2) });
  const r = await modal("Workflow", h("div", {},
    h("label", {}, "Name", name), h("label", {}, "Description", desc), h("label", {}, "Definition (JSON)", json),
    h("p", { class: "muted small" }, `Stage types: independent, cross_review, synthesize. Roles: ${ROLES.join(", ")}. Providers: ${providers.map((p) => p.id).join(", ") || "(none enabled)"}.`)),
  [{ label: "Save", value: "ok", class: "primary" }]);
  if (r !== "ok") return;
  let parsed;
  try { parsed = JSON.parse(json.value); } catch (e) { toast(`Invalid JSON: ${e.message}`, "error"); return; }
  try { await post("/api/workflows", { name: name.value, description: desc.value, definition: parsed }); toast("Workflow saved", "ok"); mountAgain(); } catch (e) { errorToast(e); }
}

// -- handoff task records ---------------------------------------------------------------------------
const TASK_FIELDS = [["objective", "Objective", 2], ["revision", "Repository revision", 1], ["planned_changes", "Planned changes", 4],
  ["files", "Files involved (one per line)", 3], ["work_completed", "Work completed", 4], ["tests_executed", "Tests executed", 3],
  ["remaining_issues", "Remaining issues", 3], ["next_action", "Next action", 2], ["last_agent", "Last agent / model", 1]];

async function viewTasks(body) {
  const tasks = await get("/api/tasks");
  body.append(h("p", { class: "muted" }, "Handoff records let one agent (or person) pick up where another stopped: objective, revision, changes, tests, open issues and next action."),
    h("button", { class: "primary", onclick: () => editTask(null) }, "New record"));
  for (const t of tasks) {
    body.append(h("section", { class: "card" },
      h("h3", {}, t.objective, " ", statusBadge(t.status)),
      h("p", { class: "muted small" }, `Updated ${fmtTime(t.updated_at)}${t.last_agent ? " · last agent " + t.last_agent : ""}${t.revision ? " · " + t.revision.slice(0, 12) : ""}`),
      t.next_action ? h("p", {}, h("strong", {}, "Next: "), t.next_action) : null,
      h("div", { class: "row" },
        h("button", { onclick: () => editTask(t) }, "Edit"),
        h("button", { onclick: () => download(`/api/tasks/${t.id}/handoff.md`, `handoff-${t.id}.md`) }, "Download markdown"))));
  }
}

async function editTask(t) {
  const inputs = {};
  const form = h("div", {});
  for (const [k, label, rows] of TASK_FIELDS) {
    const v = t ? (k === "files" ? (t.files || []).join("\n") : t[k] || "") : "";
    inputs[k] = rows > 1 ? h("textarea", { rows, value: v }) : h("input", { value: v });
    form.append(h("label", {}, label, inputs[k]));
  }
  const status = select(["open", "blocked", "closed"].map((s) => ({ value: s, label: s })), t ? t.status : "open");
  const proj = select([{ value: "", label: "— none —" }, ...state.projects.map((p) => ({ value: p.id, label: p.name }))], t ? t.project_id || "" : "");
  form.append(h("label", {}, "Status", status), t ? null : h("label", {}, "Project", proj));
  const r = await modal(t ? "Edit handoff record" : "New handoff record", form, [{ label: "Save", value: "ok", class: "primary" }]);
  if (r !== "ok") return;
  const payload = { status: status.value };
  for (const [k] of TASK_FIELDS) payload[k] = k === "files" ? inputs[k].value.split("\n").map((x) => x.trim()).filter(Boolean) : inputs[k].value;
  try {
    if (t) await put(`/api/tasks/${t.id}`, payload);
    else await post("/api/tasks", { ...payload, project_id: proj.value || null });
    mountAgain();
  } catch (e) { errorToast(e); }
}

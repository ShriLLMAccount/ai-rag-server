// Reviews by several models: the list, a new one, stored workflows; records for a handoff between agents.
import { del, download, get, post, put } from "./api.js";
import { refreshProjects, refreshProviders, state } from "./app.js";
import { ROLES, checkResult, definitionEditor, plainKey } from "./review_edit.js";
import { viewRun } from "./review_run.js";
import { CLASSIFICATIONS, badge, clear, complaint, confirmDialog, drawing, errorToast, failed, fill, fmtTime, h, modal, select, statusBadge, toast } from "./ui.js";

let timer = null;
let leave = null; // ends what the page of one review does in the background
let draft = null; // a new review that was begun, while another page is looked at

function stopPolling() {
  if (timer) clearTimeout(timer);
  if (leave) leave();
  timer = leave = null;
}

export async function mount(view, hash = location.hash) {
  stopPolling();
  const current = drawing(view);
  await Promise.all([refreshProjects(), refreshProviders()]);
  if (!current()) return;
  const [, , sub = "runs", id] = hash.split("/"); // not the bar: see mount in chat.js
  const tabs = [["runs", "Reviews"], ["new", "Start review"], ["workflows", "Workflows"], ["tasks", "Handoff records"]];
  view.append(h("div", { class: "toolbar" }, ...tabs.map(([k, l]) => h("a", { href: `#/reviews/${k}`, class: `tab-link ${sub === k ? "active" : ""}` }, l))));
  const body = h("div", { class: "page" });
  view.append(body);
  if (sub === "runs" && id) {
    const stop = await viewRun(body, id);
    if (current()) leave = stop; else stop();
    return;
  }
  await ({ runs: viewRuns, new: viewNew, workflows: viewWorkflows, tasks: viewTasks }[sub] || viewRuns)(body);
}

export function unmount() { stopPolling(); }

function mountAgain() {
  stopPolling();
  const view = clear(document.getElementById("view"));
  mount(view).catch((e) => failed(view, e, mountAgain));
}

// -- list -------------------------------------------------------------------------------------------
async function viewRuns(body) {
  const box = h("div");
  body.append(box);
  let seen = "";
  const load = async () => {
    const runs = await get("/api/workflow-runs");
    if (!box.isConnected) return;
    const mark = JSON.stringify(runs.map((r) => [r.id, r.status, r.usage.model_requests, r.findings]));
    if (mark !== seen) { seen = mark; draw(runs); }
    if (runs.some((r) => ["pending", "running"].includes(r.status))) timer = setTimeout(again, 4000);
  };
  // One look that failed, for example while the server starts again, must not be the last one.
  const again = () => load().catch((e) => { console.warn(e); if (box.isConnected) timer = setTimeout(again, 8000); });
  const draw = (runs) => {
    if (!runs.length) {
      fill(box, h("div", { class: "empty" }, h("p", {}, "No reviews yet."), h("p", {}, "Several models look at the same code or text without seeing each other, then judge each other's findings. You decide what is right."),
        h("a", { href: "#/reviews/new" }, "Start the first review")));
      return;
    }
    fill(box, h("table", { class: "grid runs" },
      h("thead", {}, h("tr", {}, ["Review", "Status", "Findings", "Requests", "Started"].map((x) => h("th", {}, x)))),
      h("tbody", {}, runs.map((r) => h("tr", {},
        h("td", {}, h("a", { href: `#/reviews/runs/${r.id}` }, r.title), h("div", { class: "muted small" }, (state.projects.find((p) => p.id === r.project_id) || { name: "no project" }).name, " · ", r.classification)),
        h("td", {}, statusBadge(r.status), r.error ? h("div", { class: "error small" }, r.error) : null),
        h("td", {}, r.findings ? `${r.findings}${r.open ? `, ${r.open} open` : ""}` : r.counted ? "none" : "open it to see"),
        h("td", {}, `${r.usage.model_requests || 0} / ${r.budget.max_model_requests || "?"}`),
        h("td", {}, fmtTime(r.created_at)))))));
  };
  await load();
}

// -- new --------------------------------------------------------------------------------------------
async function viewNew(body) {
  const wfs = await get("/api/workflows");
  const sent = sessionStorage.getItem("review.start"); // another page sent the user here, for example with a patch
  sessionStorage.removeItem("review.start");
  const owner = state.user && state.user.username;
  const from = sent ? JSON.parse(sent) : draft && draft.owner === owner ? draft : {}; // or what was begun before a look at another page
  const wfSel = select(wfs.map((w) => ({ value: w.id, label: w.name + (w.builtin ? " (built-in, simulated)" : "") })), (wfs.find((w) => w.id === from.workflow) || wfs.find((w) => !w.builtin) || wfs[0]).id);
  const projSel = select([{ value: "", label: "— none, paste text —" }, ...state.projects.map((p) => ({ value: p.id, label: p.name }))], from.project || "");
  const title = h("input", { value: from.title || "Review", maxlength: 200 });
  const paths = h("textarea", { rows: 3, placeholder: "One path per line, for example src/app.py", value: (from.paths || []).join("\n") });
  const choose = h("button", { type: "button", onclick: () => chooseFiles(projSel.value, paths).catch(errorToast) }, "Choose files…");
  const patchSel = select([{ value: "", label: "— no patch —" }], "");
  const text = h("textarea", { rows: 6, placeholder: "Code or text to review (treated as untrusted data)", value: from.text || "" });
  const instructions = h("textarea", { rows: 3, placeholder: "What to look at, for example input validation and error handling", value: from.instructions || "" });
  const cls = select([{ value: "", label: "as the project, or private" }, ...CLASSIFICATIONS.map((c) => ({ value: c, label: c }))], from.classification || "");
  const project = () => state.projects.find((p) => p.id === projSel.value);
  const effective = () => {
    const wanted = cls.value || (project() ? "public" : "private");
    return CLASSIFICATIONS[Math.max(CLASSIFICATIONS.indexOf(wanted), project() ? CLASSIFICATIONS.indexOf(project().classification) : 0)];
  };
  const box = h("div");
  const about = h("p", { class: "muted small" });
  let editor = null;
  const showWf = (definition = null) => {
    const w = wfs.find((x) => x.id === wfSel.value);
    about.textContent = w.description || "";
    editor = definitionEditor(definition || w.definition, effective());
    fill(box, editor.el);
  };
  wfSel.addEventListener("change", () => showWf());
  cls.addEventListener("change", () => editor.setClassification(effective()));
  const showProject = async () => {
    for (const el of [paths, choose, patchSel]) el.disabled = !projSel.value;
    editor.setClassification(effective());
    fill(patchSel, h("option", { value: "" }, "— no patch —"));
    if (!projSel.value) return;
    try {
      for (const p of await get(`/api/projects/${projSel.value}/patches`)) patchSel.append(h("option", { value: p.id }, `${p.title} (${p.status})`));
      patchSel.value = from.patch || "";
    } catch (e) { errorToast(e); }
  };
  projSel.addEventListener("change", showProject);
  showWf(from.definition);
  const payload = () => ({ workflow_id: wfSel.value, definition: editor.get(), project_id: projSel.value || null, title: title.value, text: text.value, patch_id: patchSel.value || null,
    paths: projSel.value ? paths.value.split("\n").map((x) => x.trim()).filter(Boolean) : [], instructions: instructions.value, classification: effective() });
  const wrong = complaint();
  const start = async (e) => {
    e.preventDefault();
    wrong.clear();
    if (!text.value.trim() && !(projSel.value && (paths.value.trim() || patchSel.value))) { wrong.say("Say what is to be reviewed: files or a patch of a project, or a text.", projSel.value ? paths : text); return; }
    try {
      const wanted = payload();
      const found = checkResult(await post("/api/workflow-runs/check", wanted));
      const ok = await modal("What will happen", found.el, found.blocked ? [] : [{ label: "Start review", value: "ok", class: "primary" }]);
      if (ok !== "ok") return;
      const run = await post("/api/workflow-runs", wanted);
      draft = null;
      forgotten = true;
      location.hash = `#/reviews/runs/${run.id}`;
    } catch (ex) { wrong.say(ex.message); }
  };
  const store = async () => {
    const name = h("input", { value: "my reviewers", maxlength: 100 });
    try {
      const definition = editor.get();
      if ((await modal("Keep these reviewers", h("label", {}, "Name", name), [{ label: "Save", value: "ok", class: "primary" }])) !== "ok") return;
      await post("/api/workflows", { name: name.value.trim() || "my reviewers", description: "", definition });
      toast("Saved. You find it under Workflows.", "ok");
    } catch (ex) { errorToast(ex); }
  };
  let forgotten = false;
  leave = () => { // what was typed is there again when somebody comes back
    let definition = null;
    try { definition = editor.get(); } catch { /* not complete yet: the workflow as it is stored then */ }
    if (!forgotten) draft = { owner, project: projSel.value, title: title.value, paths: paths.value.split("\n"), patch: patchSel.value, text: text.value, instructions: instructions.value, classification: cls.value, workflow: wfSel.value, definition };
  };
  body.append(h("form", { class: "card form", onsubmit: start },
    h("h2", {}, "Start a review by several models"),
    h("h3", {}, "What"),
    h("label", {}, "Title", title),
    h("label", {}, "Project", projSel),
    h("label", {}, "Files", paths), h("div", { class: "row" }, choose),
    h("label", {}, "Patch", patchSel),
    h("label", {}, "Text", text),
    h("label", {}, "Instructions", instructions),
    h("label", {}, "Data classification", cls),
    h("h3", {}, "Who"),
    h("label", {}, "Begin with the workflow", wfSel), about, box,
    h("p", { class: "muted small" }, "The next step shows who gets what. Nothing is sent before you confirm it there."), wrong.el,
    h("div", { class: "row wrap" }, h("button", { class: "primary", type: "submit" }, "Check and start…"), h("button", { type: "button", onclick: store }, "Keep these reviewers…"))));
  await showProject();
}

async function chooseFiles(projectId, target) {
  const tree = (await get(`/api/projects/${projectId}/files/tree`)).entries.filter((e) => e.type === "file").map((e) => e.path).sort();
  const chosen = new Set(target.value.split("\n").map((x) => x.trim()).filter(Boolean));
  const list = h("div", { class: "file-choice" });
  const find = h("input", { type: "search", placeholder: "Part of the path", "aria-label": "Find a file" });
  const count = h("p", { class: "muted small", role: "status" });
  const draw = () => {
    const words = find.value.toLowerCase();
    const hits = tree.filter((p) => p.toLowerCase().includes(words));
    fill(list, hits.slice(0, 300).map((p) => {
      const box = h("input", { type: "checkbox", checked: chosen.has(p), onchange: () => { if (box.checked) chosen.add(p); else chosen.delete(p); say(); } });
      return h("label", { class: "check" }, box, ` ${p}`);
    }), hits.length > 300 ? h("p", { class: "muted small" }, `${hits.length - 300} more. Type a part of the path.`) : null);
  };
  const say = () => { count.textContent = `${chosen.size} chosen`; };
  find.addEventListener("input", draw);
  draw();
  say();
  if ((await modal("Choose files", h("div", {}, find, list, count), [{ label: "Use these", value: "ok", class: "primary" }])) === "ok") target.value = [...chosen].join("\n");
}

// -- workflows --------------------------------------------------------------------------------------
const START = { stages: [
  { name: "independent", type: "independent", reviewers: [{ key: "reviewer_a", role: "code_reviewer", provider_id: "", optional: false }, { key: "reviewer_b", role: "security_auditor", provider_id: "", optional: true }] },
  { name: "cross_review", type: "cross_review", rounds: 1 }], budget: {} };

async function viewWorkflows(body) {
  const wfs = await get("/api/workflows");
  const names = new Map(state.providers.map((p) => [p.id, p.display_name]));
  const line = (st) => h("li", {}, h("strong", {}, plainKey(st.name)), ": ", (st.reviewers || (st.reviewer ? [st.reviewer] : [])).map((r) => badge(
    `${ROLES[r.role] || plainKey(r.role)} · ${names.get(r.provider_id) || `${r.provider_id} (gone)`}${r.model ? ` / ${r.model}` : ""}`)), st.type === "cross_review" ? `each reviewer judges the others${st.rounds > 1 ? `, ${st.rounds} times` : ""}` : "");
  const drop = async (w) => {
    if (!(await confirmDialog("Delete workflow", `Delete “${w.name}”? Reviews that used it stay.`, "Delete", true))) return;
    try { await del(`/api/workflows/${w.id}`); mountAgain(); } catch (e) { errorToast(e); }
  };
  fill(body, h("p", { class: "muted" }, "A workflow keeps a choice of reviewers and limits for the next review."),
    h("button", { class: "primary", onclick: () => editWorkflow({ name: "my reviewers", description: "", definition: START }) }, "New workflow"),
    wfs.map((w) => h("section", { class: "card" }, h("h3", {}, w.name, " ", w.builtin ? badge("built-in") : null), h("p", { class: "muted" }, w.description || ""),
      h("ul", { class: "plain small" }, w.definition.stages.map(line)),
      h("div", { class: "row wrap" }, w.builtin ? null : h("button", { onclick: () => editWorkflow(w, w.id) }, "Edit"), h("button", { onclick: () => editWorkflow({ ...w, name: `${w.name} copy` }) }, "Copy"),
        w.builtin ? null : h("button", { class: "danger", onclick: () => drop(w) }, "Delete")))));
}

async function editWorkflow(base, id = "") {
  const name = h("input", { value: base.name, maxlength: 100 });
  const desc = h("input", { value: base.description || "", maxlength: 2000 });
  const editor = definitionEditor(base.definition);
  const send = async () => {
    const data = { name: name.value.trim(), description: desc.value, definition: editor.get() };
    await (id ? put(`/api/workflows/${id}`, data) : post("/api/workflows", data));
    return true;
  };
  const r = await modal(id ? "Edit workflow" : "New workflow", h("div", {}, h("label", {}, "Name", name), h("label", {}, "Description", desc), editor.el), [{ label: "Save", value: "ok", class: "primary", run: send }]);
  if (r) { toast("Workflow saved", "ok"); mountAgain(); }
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

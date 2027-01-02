// Coding agent: dashboard, new runs with specification import, one run (decisions, progress, tests, history), project memory.
import { del, download, get, patch, post } from "./api.js";
import { refreshAgentBadge, refreshProjects, refreshProviders, state } from "./app.js";
import { jobActions } from "./batch.js";
import { fileDiffs } from "./diff.js";
import { modelPicker } from "./models.js";
import { allShown, completionBox, levelBadge, requirementsTable, testsToApprove } from "./requirements.js";
import { commandText } from "./routing.js";
import { badge, clear, complaint, confirmDialog, drawing, errorToast, fill, fmtTime, h, kept, modal, select, toast } from "./ui.js";
import { tabKeys } from "./focus.js";

const STATES = {
  CREATED: "Created", ANALYZING: "Reading the project", PLANNING: "Planning", AWAITING_PLAN_APPROVAL: "Plan ready for you", READY: "Next step",
  GENERATING: "Writing a change", AWAITING_PATCH_APPROVAL: "Change ready for you", AWAITING_EXECUTION_APPROVAL: "Asks to run tests",
  TESTING: "Running tests", ANALYZING_FAILURE: "Reading the test result", REPAIRING: "Correcting", REVIEWING: "Review",
  AWAITING_FINAL_APPROVAL: "Result ready for you", COMPLETED: "Completed", PAUSED: "Paused", BLOCKED: "Stopped, needs you", FAILED: "Failed", CANCELLED: "Cancelled",
};
const ITEM = { pending: ["not started", "muted"], active: ["in progress", "info"], verified: ["tests passed", "ok"], unverified: ["not verified", "warn"],
  failed: ["tests fail", "error"], skipped: ["left out", "muted"] };
const REJECTABLE = { plan: "What should be different?", patch: "What should be different?", final: "What is still missing or wrong?" };

let config = null;
let panel = null;
let leave = null; // ends what the page of a specification does in the background
let timer = null;

export function stateBadge(run) {
  const kind = { active: "info", waiting: "warn", stopped: run.state === "PAUSED" ? "muted" : "error", finished: run.state === "COMPLETED" && allShown(run) ? "ok" : "muted" }[run.group];
  return badge(run.queued ? `${STATES[run.state]} (queued)` : STATES[run.state] || run.state, kind);
}
const lines = (el) => el.value.split("\n").map((x) => x.trim()).filter(Boolean);
const area = (value, attrs = {}) => h("textarea", { rows: 3, value, ...attrs });
const minutes = (s) => (s < 90 ? `${Math.round(s)} s` : `${(s / 60).toFixed(1)} min`);
// The command of a decision. A longer form that shows more is offered below it; nothing changes it without a click.
const commandInput = (a, label) => {
  const input = h("input", { value: a.data.command || "", placeholder: "python -m pytest -v", "aria-label": label });
  const more = a.data.command_hint;
  const hint = more ? h("p", { class: "muted small" }, "To also notice tests that were skipped or did not run: ", h("code", {}, more), " ",
    h("button", { type: "button", class: "link", onclick: () => { input.value = more; hint.remove(); } }, "Use this command")) : null;
  return [input, hint];
};
const said = (by, text) => h("div", { class: "said", "data-by": by }, text);
async function loadConfig() { config = config || (await get("/api/agent/config")); return config; }

function rolesEditor(classification, roles = {}) {
  const first = modelPicker(classification, roles.default);
  const more = Object.entries(config.roles).filter(([k]) => k !== "default").map(([k, r]) => {
    const p = modelPicker(classification, roles[k], { empty: `same as ${r.falls_back_to ? config.roles[r.falls_back_to].name.toLowerCase() : "the main model"}` });
    return [k, r.name, p];
  });
  return {
    el: h("div", {}, h("label", {}, "Model for all work"), first.el,
      h("details", {}, h("summary", { class: "small" }, "Other models for single roles"),
        ...more.map(([, name, p]) => h("div", {}, h("span", { class: "small muted" }, name), p.el)))),
    get: () => {
      const out = {};
      if (first.get()) out.default = first.get();
      for (const [k, , p] of more) if (p.get()) out[k] = p.get();
      return out;
    },
  };
}

function limitsEditor(values, usage = null) {
  const used = { max_requests: "requests", max_input_tokens: "input_tokens", max_output_tokens: "output_tokens", max_tool_calls: "tool_calls" };
  const inputs = {};
  const el = h("div", { class: "limits" }, ...Object.entries(config.limits).map(([k, l]) => {
    inputs[k] = h("input", { type: "number", min: l.min, max: l.max, value: values[k] });
    return h("label", {}, l.what + (usage && used[k] ? ` (used: ${usage[used[k]]})` : ""), inputs[k]);
  }));
  return { el, get: () => Object.fromEntries(Object.entries(inputs).filter(([k, i]) => i.value !== "" && Number(i.value) !== values[k]).map(([k, i]) => [k, Number(i.value)])) };
}

// ---- new run ------------------------------------------------------------------------------------------------------------
let draft = null; // what was typed into the form, until it is sent: another page or a new sign-in does not lose it

/** Opens the form with some fields filled in. The user reads it, changes it and sends it, or not. */
export function startWith(projectId, values) {
  draft = { owner: `${state.user && state.user.username}|${projectId || ""}`, ...values };
  location.hash = `#/agent/new/${projectId || ""}`;
}

export async function newRunForm(box, { projectId = "", onCreated, files = [] }) {
  await loadConfig();
  const project = () => state.projects.find((p) => p.id === proj.value) || {};
  const proj = select([{ value: "", label: "— choose a project —" }, ...state.projects.map((p) => ({ value: p.id, label: p.name }))], projectId, { "aria-label": "Project" });
  const kind = select(Object.entries(config.kinds).map(([k, v]) => ({ value: k, label: typeof v === "string" ? v : v.name || k })), "feature");
  const request = area("", { rows: 5, maxlength: 40000, placeholder: "What should be done, in your words. Example: list_orders ignores the page parameter; page 2 must return items 21 to 40." });
  const spec = area("", { rows: 8, placeholder: "Paste a specification in Markdown, or load a file. It is kept word for word." });
  const criteria = area("", { rows: 4, placeholder: "One per line. These are checked at the end; a model cannot change them." });
  const restrictions = area("", { placeholder: "One per line, for example: do not change the public API" });
  const relevant = area(files.join("\n"), { placeholder: "One path per line" });
  const allowed = area("", { placeholder: "One path or pattern per line, for example src/** (empty: whole project)" });
  const guarded = area("", { placeholder: "One path or pattern per line, for example migrations/**" });
  const command = h("input", { placeholder: "python -m pytest -v (empty: suggested after the project was read)" });
  const switches = (what) => select([{ value: "auto", label: "if the task calls for it" }, { value: "always", label: "always" }, { value: "never", label: "never" }], "auto", { "aria-label": what });
  const strategy = select(Object.entries(config.strategies).map(([value, label]) => ({ value, label })), "auto");
  const plan = switches("Ask a model for a plan");
  const fromTask = switches("Write tests from the task before the change");
  const addTests = h("input", { type: "checkbox", checked: true });
  const format = select([{ value: "auto", label: "automatic" }, { value: "blocks", label: "only changed places" }, { value: "whole", label: "whole files (small models)" }], "auto");
  const found = h("div");
  const file = h("input", { type: "file", accept: ".md,.markdown,.txt,.rst", hidden: true, onchange: async () => {
    const f = file.files[0];
    file.value = "";
    if (f) { spec.value = await f.text(); preview(); }
  } });
  let again = null;
  const preview = async () => {
    clear(found);
    if (!spec.value.trim()) return;
    try {
      const s = await post("/api/agent/spec-preview", { text: spec.value });
      const take = (title, items, target) => (items.length ? h("div", {}, h("h4", {}, title, " ", h("button", { type: "button", class: "link", onclick: () => {
        const have = new Set(lines(target));
        target.value = [...lines(target), ...items.filter((x) => !have.has(x))].join("\n");
        toast(`Added to “${title}”.`, "ok", 2000);
      } }, "Add to the field below")), h("ul", { class: "small" }, ...items.slice(0, 40).map((x) => h("li", {}, x)))) : null);
      fill(found, h("div", { class: "info-box small" },
        h("p", {}, `${s.sections.length} section(s), about ${s.tokens} tokens. Read by simple rules, no model was asked. The complete text stays available to the agent.`),
        s.criteria.length + s.restrictions.length + s.requirements.length ? null
          : h("p", {}, "No list of requirements, criteria or restrictions was recognised. The agent still gets the text; add criteria below if you want to check them at the end."),
        take("Acceptance criteria", s.criteria, criteria), take("Restrictions", s.restrictions, restrictions), take("Relevant files", s.paths, relevant),
        s.test_commands.length ? h("div", {}, h("h4", {}, "Test command"), h("button", { type: "button", class: "link", onclick: () => { command.value = s.test_commands[0]; } }, s.test_commands[0])) : null));
    } catch (e) { errorToast(e); }
  };
  spec.addEventListener("input", () => { clearTimeout(again); again = setTimeout(preview, 600); });
  const typed = { request, spec, criteria, restrictions, relevant, allowed, guarded, command, kind };
  let part = null; // the milestone of a longer specification
  let named = null; // the model that the page which opened this form suggests
  const owner = `${state.user && state.user.username}|${projectId}`;
  if (draft && draft.owner === owner) {
    for (const [k, el] of Object.entries(typed)) if (draft[k]) el.value = draft[k];
    if (spec.value) preview();
    named = draft.model || null;
    if (draft.part_id) part = { part_id: draft.part_id, title: draft.title };
  }
  const remember = () => { draft = { owner, ...part, model: named, ...Object.fromEntries(Object.entries(typed).map(([k, el]) => [k, el.value])) }; };

  const modelBox = h("div");
  let roles = null, begun = null, suggested = "";
  const reviewOn = h("input", { type: "checkbox" });
  let reviewers = [];
  const reviewBox = h("div", { hidden: true });
  const drawModels = () => {
    const cls = project().classification || "private";
    const s = project().settings || {}, begins = named || s.for_code || (s.default_provider ? { provider_id: s.default_provider, model: s.default_model } : null);
    const usual = commandText(s.test_command), chosen = roles ? roles.get() : {};
    if (!command.value || command.value === suggested) command.value = suggested = usual;
    // What the project names is only a suggestion here: a choice in this form stays when the project is changed.
    const untouched = !chosen.default || begun && chosen.default.provider_id === begun.provider_id && (chosen.default.model || "") === (begun.model || "");
    begun = untouched && begins ? { provider_id: begins.provider_id, model: begins.model || null } : untouched ? null : begun;
    roles = rolesEditor(cls, untouched ? { ...chosen, default: begun || undefined } : chosen);
    reviewers = [modelPicker(cls, {}, { empty: "same model as the main one" }), modelPicker(cls, {}, { empty: "no second reviewer" })];
    fill(modelBox, roles.el, project().id ? h("p", { class: "muted small" }, `This project is “${cls}”. Only models approved for that are offered, for every request of the run.`) : null);
    fill(reviewBox, h("p", { class: "muted small" }, "Reviewers see the change and the task, not each other's answers. Only different models count as independent."), ...reviewers.map((r) => r.el));
  };
  proj.addEventListener("change", drawModels);
  reviewOn.addEventListener("change", () => { reviewBox.hidden = !reviewOn.checked; });
  drawModels();
  const limits = limitsEditor(config.defaults);

  // Sent with the task: if the answer to a request is lost and the form is sent again, no second run is created.
  const key = Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");
  const submit = async (e) => {
    e.preventDefault();
    if (!proj.value) { wrong.say("Choose a project.", proj); return; }
    if (!request.value.trim() && !spec.value.trim() && !part) { wrong.say("Say what should be done: describe the task, or import a specification.", request); return; }
    wrong.clear();
    btn.disabled = true;
    try {
      const run = await post(`/api/projects/${proj.value}/agent/runs`, {
        request: request.value, kind: kind.value, spec: spec.value, criteria: lines(criteria), restrictions: lines(restrictions), files: lines(relevant),
        allowed_paths: lines(allowed), protected_paths: lines(guarded), test_command: command.value, roles: roles.get(), budget: limits.get(),
        edit_format: format.value, strategy: strategy.value, plan: plan.value, acceptance_tests: fromTask.value, add_tests: addTests.checked, key, ...part,
        review: { enabled: reviewOn.checked, reviewers: reviewers.map((r) => r.get()).filter(Boolean) },
      });
      draft = null;
      onCreated(run);
    } catch (ex) { wrong.say(ex.message); } finally { btn.disabled = false; }
  };
  const btn = h("button", { class: "primary", type: "submit" }, "Start"), wrong = complaint();
  box.append(h("form", { class: "form", onsubmit: submit, oninput: remember, onchange: remember },
    config.enabled ? null : h("p", { class: "warn-box" }, "Coding agents are switched off on this server (agent.enabled)."),
    h("p", { class: "muted" }, "The agent works in a copy of the project. You see the plan, every change and every command before it is used; your files change only when you apply the result."),
    projectId ? null : h("label", {}, "Project", proj),
    part ? h("p", { class: "info-box small" }, `This run carries out the milestone “${part.title}”. Its text is below, under “Import a specification”, followed by what holds for the whole document.`) : null,
    h("div", { class: "two" }, h("label", {}, "Kind of task", kind), h("label", {}, "Test command", command)),
    h("label", {}, "Task", request),
    h("p", { class: "muted small" }, "Every sentence becomes a point that is checked on its own. You can correct the list before anything is changed. Examples such as ", h("code", {}, "`slug(\"A b\")` returns `\"a-b\"`"), " can be tested as they are."),
    h("label", {}, "How thorough", strategy),
    h("details", { open: Boolean(part) }, h("summary", {}, "Import a specification"),
      h("div", { class: "row" }, h("button", { type: "button", onclick: () => file.click() }, "Load a file…"), file, h("span", { class: "muted small" }, "Markdown or text, up to 1 million characters")),
      spec, found),
    h("label", {}, "Acceptance criteria", criteria),
    modelBox,
    h("details", {}, h("summary", {}, "Files and restrictions"), h("label", {}, "Restrictions", restrictions), h("label", {}, "Files to look at first", relevant),
      h("div", { class: "two" }, h("label", {}, "May be changed", allowed), h("label", {}, "Must not be changed", guarded))),
    h("details", {}, h("summary", {}, "Review by other models"), h("label", { class: "inline" }, reviewOn, "Review the finished change before I decide"), reviewBox),
    h("details", {}, h("summary", {}, "Limits and format"), h("p", { class: "muted small" }, "A run stops safely when a limit is reached. You can raise it and continue."), limits.el,
      h("label", {}, "Format of the changes", format), h("label", {}, "Ask a model for a plan", plan), h("label", {}, "Write tests from the task before the change", fromTask),
      h("label", { class: "inline" }, addTests, "Without such tests: add a step that writes tests after the change")),
    wrong.el, h("div", { class: "row" }, btn)));
}

// ---- one run ------------------------------------------------------------------------------------------------------------
export class RunPanel {
  constructor(root, id, { compact = false, showDiff = null, showOutput = null, onChange = null, onGone = null } = {}) {
    Object.assign(this, { id, compact, showDiff, showOutput, onChange, onGone });
    this.run = null;
    this.parts = [];
    this.stopped = false;
    this.tab = "requirements";
    this.head = h("div");
    this.now = h("div", { "aria-live": "polite" });
    this.decision = h("div");
    this.side = h("div");
    this.tabsEl = tabKeys(h("div", { class: "tabs", role: "tablist", "aria-label": "Details" }));
    this.detail = h("div", { class: "tab-page", role: "tabpanel", "aria-label": "Details" });
    root.append(h("div", { class: `run-panel ${compact ? "compact" : ""}` }, this.head, h("div", { class: "run-layout" },
      h("div", {}, this.now, this.decision, this.tabsEl, this.detail), this.side)));
  }

  stop() { this.stopped = true; clearTimeout(this.timer); }
  url(p = "") { return `/api/agent/runs/${this.id}${p}`; }

  async load(run = null, { polled = false } = {}) {
    this.run = run || (await get(this.url()));
    if (this.stopped) return;
    if (this.tab === "requirements" && !this.run.requirements.length) this.tab = "changes"; // a run of an earlier version
    this.drawHead();
    this.drawNow();
    this.drawSide();
    const approval = this.run.approval || {};
    const key = [this.run.state, this.run.reason_code, approval.id, (approval.drift || []).join(" "), (this.run.notebook || {}).id, this.run.pause_requested].join("|");
    // What is decided is the list on the screen. When only the points changed, the parts of the card that show them are drawn again and
    // everything that was typed or edited stays.
    const points = [approval.digest, this.run.completion && this.run.completion.level, ...this.run.requirements.map((x) => [x.key, x.rev, x.state, x.priority, x.decision].join(":"))].join("|");
    if (key !== this.key) {
      this.drawDecision();
      this.drawTabs();
    } else if (points !== this.points) {
      for (const again of this.parts) again();
      this.drawTabs();
      if (polled) toast("The list of requirements was changed in another window. Look at it again before you decide.", "warn");
    }
    [this.key, this.points] = [key, points];
    this.poll();
  }

  /** A part of the card that follows the points of the task. */
  part(draw) {
    const el = h("div");
    const again = () => fill(el, draw());
    this.parts.push(again);
    again();
    return el;
  }

  poll() {
    clearTimeout(this.timer);
    if (this.stopped || this.run.group === "finished") return;
    this.timer = setTimeout(async () => {
      try {
        if (document.hidden) { this.poll(); return; }
        const s = await get(this.url("/state"));
        if (this.stopped) return;
        const moved = s.rev !== this.run.rev || s.pause_requested !== this.run.pause_requested;
        if (moved) { await this.load(null, { polled: true }); refreshAgentBadge(); if (this.onChange) this.onChange(this.run); return; }
        Object.assign(this.run, s);
        this.drawNow();
        this.drawSide();
        if (this.run.state === "TESTING") await this.liveOutput();
        this.poll();
      } catch (e) {
        if (e.status === 404) { if (this.onGone) this.onGone(); return; }
        this.poll(); // the server restarts or the network is away: the run does not depend on this page
      }
    }, this.run.group === "active" ? 1200 : 5000);
  }

  /** Send a change, then show what came back. */
  async act(path, body, message = "") {
    try {
      const run = await post(this.url(path), body);
      this.key = null;
      if (message) toast(message, "ok", 2500);
      await this.load(run);
      refreshAgentBadge();
      if (this.onChange) this.onChange(this.run);
      return true;
    } catch (e) {
      errorToast(e);
      if (e.status === 409) await this.load().catch(() => {}); // something else happened meanwhile
      return false;
    }
  }

  /** A requirement was changed here. */
  async changed(run, message = "") {
    if (message) toast(message, "ok", 3500);
    await this.load(run);
    if (this.onChange) this.onChange(this.run);
  }

  decide(decision, extra = {}) {
    const a = this.run.approval;
    return this.act("/decision", { approval_id: a.id, digest: a.digest, decision, ...extra });
  }

  drawHead() {
    const r = this.run;
    const open = r.group !== "finished";
    fill(this.head, h("div", { class: "run-head" }, h("h2", {}, r.title), stateBadge(r), badge(r.classification),
      levelBadge(r.completion), r.result.verified ? badge("tests passed", passedColour(r)) : r.result.tests_text !== "not tested" ? badge(r.result.tests_text, "warn") : null,
      h("span", { class: "spacer" }),
      open && r.state !== "PAUSED" && r.state !== "BLOCKED" ? h("button", { disabled: r.pause_requested && r.group !== "active", onclick: () => this.act("/pause", { immediately: r.pause_requested }) },
        !r.pause_requested ? "Pause" : r.state === "TESTING" ? "Stop the tests now" : "Stop the request now") : null,
      open ? h("button", { class: "danger", onclick: async () => {
        if (await confirmDialog("Cancel run", "Stop this run for good? Your project is not changed. The history is kept.", "Cancel run", true)) this.act("/cancel", {});
      } }, "Cancel run") : null,
      h("button", { onclick: () => download(this.url("/report"), `${r.id}.md`) }, "Report"),
      open ? null : h("button", { class: "danger", onclick: async () => {
        if (!(await confirmDialog("Delete run", "Delete this run and its history?", "Delete", true))) return;
        try { await del(this.url()); this.stop(); if (this.onGone) this.onGone(); } catch (e) { errorToast(e); }
      } }, "Delete")));
  }

  drawNow() {
    const r = this.run;
    const live = r.live;
    fill(this.now, h("p", { class: "next" }, h("strong", {}, "Next: "), r.next),
      r.group === "active" ? h("div", { class: "live" }, h("span", { class: "pulse" }), live
        ? `${live.provider_id} / ${live.model || "default"} answers as ${(config.roles[live.role] || { name: live.role }).name.toLowerCase()}: ${minutes(Math.max(0, Date.now() / 1000 - live.since))}, ${live.chars} characters so far`
        : `${STATES[r.state]}${r.reason ? `: ${r.reason}` : ""}`,
      r.pause_requested ? badge("pausing", "warn") : null) : null);
  }

  drawSide() {
    const r = this.run;
    const u = r.usage;
    const b = r.budget;
    const meter = (label, used, max, text) => {
      const share = max ? used / max : 0;
      return h("div", {}, h("div", { class: "row small", style: "margin:0" }, h("span", {}, label), h("span", { class: "spacer" }), h("span", { class: "muted" }, text || `${used} of ${max}`)),
        h("div", { class: `meter ${share >= 1 ? "full" : share > 0.75 ? "high" : ""}` }, h("i", { style: `width:${Math.min(100, share * 100)}%` })));
    };
    const how = r.strategy;
    const covers = (i) => (i.covers.length && i.role !== "acceptance_author" && r.items.length > 1 ? h("span", { class: "muted small" }, ` · ${i.covers.join(", ")}`) : null);
    fill(this.side,
      how.name ? h("section", { class: "card" }, h("h3", {}, "Strategy"), h("p", {}, how.does || how.name),
        h("p", { class: "muted small" }, how.asked === "auto" ? `Chosen for this task: ${how.why.join("; ")}.` : `Chosen by you.${how.recommended !== how.asked ? ` Suggested was ${how.recommended} (${how.why.join("; ")}).` : ""}`),
        ...how.changes.map((c) => h("p", { class: "small" }, `Since ${fmtTime(c.at)}, ${c.to}: ${c.why}. The limits stay the same.`))) : null,
      r.items.length ? h("section", { class: "card" }, h("h3", {}, `Steps (${r.items.filter((i) => !["pending", "active", "failed"].includes(i.status)).length} of ${r.items.length})`),
        h("ol", { class: "work-items" }, ...r.items.map((i) => h("li", {}, badge(ITEM[i.status][0], i.status === "verified" ? passedColour(r) : ITEM[i.status][1]), i.seq, ". ", i.title, covers(i),
          i.repairs ? h("span", { class: "muted small" }, ` · ${i.repairs} correction(s)`) : null,
          i.evidence.accepted_by_user ? h("div", { class: "small warn" }, "kept by you although tests fail") : null)))) : null,
      r.criteria.length ? h("section", { class: "card" }, h("h3", {}, "Acceptance criteria"), h("ul", { class: "plain small" }, ...r.criteria.map((c) => h("li", {},
        badge(c.status === "confirmed" ? "confirmed by you" : "open", c.status === "confirmed" ? "ok" : "muted"), c.text, c.source === "model" ? h("span", { class: "muted" }, " (suggested by the model)") : null)))) : null,
      h("section", { class: "card" }, h("h3", {}, "Used so far"),
        meter("Requests", u.requests, b.max_requests), meter("Input tokens", u.input_tokens, b.max_input_tokens), meter("Output tokens", u.output_tokens, b.max_output_tokens),
        meter("Working time", u.active_s, b.max_minutes * 60, `${minutes(u.active_s)} of ${b.max_minutes} min`),
        h("p", { class: "muted small" }, u.unmeasured_requests ? `${u.unmeasured_requests} request(s) without numbers from the provider: estimated.` : u.requests ? "Tokens as the provider reported them." : "No request yet.",
          ` Test runs: ${u.executions}.`)));
  }

  // -- what the user has to decide --------------------------------------------------------------------------------------
  drawDecision() {
    const r = this.run;
    const box = clear(this.decision);
    this.parts = [];
    if (r.group === "stopped") box.append(this.stoppedCard());
    else if (r.approval && r.group === "waiting") box.append({ plan: () => this.planCard(), patch: () => this.patchCard(), execution: () => this.runCard(), final: () => this.finalCard() }[r.approval.kind]());
    else if (r.group === "finished") box.append(this.finishedCard());
    if (box.firstChild && r.approval) box.firstChild.dataset.row = r.approval.id; // the next decision can look the same, and is another one
  }

  /** A text beside this decision. It stays while somebody looks at another page, and belongs to no other decision. */
  remark(name, attrs) {
    const a = this.run.approval;
    return kept(`agent|${this.id}|${a ? a.id : `${this.run.state} ${this.run.updated_at}`}|${name}`, area("", attrs));
  }

  /** "Not like this" with a reason, the same for a plan, a change and the result. */
  refuse(kind, label, extra = () => ({})) {
    const note = this.remark("refuse", { rows: 2, "aria-label": REJECTABLE[kind], placeholder: REJECTABLE[kind] });
    return h("details", {}, h("summary", {}, label), note, h("div", { class: "row" }, h("button", { onclick: () => {
      if (!note.value.trim()) { toast("Describe it in a sentence, so that the next attempt can be better.", "warn"); note.focus(); return; }
      this.decide("reject", { note: note.value, ...extra() });
    } }, label)));
  }

  planCard() {
    const r = this.run;
    const a = r.approval;
    const p = r.plan;
    let edited = false;
    const copy = () => this.run.plan.steps.map((s) => ({ ...s, files: [...(s.files || [])], covers: [...(s.covers || [])], depends_on: [...(s.depends_on || [])] }));
    let steps = copy();
    const stepsEl = h("div");
    const touched = () => { edited = true; };
    let added = p.tests_added ? steps[steps.length - 1] : null;
    const early = (s) => s.kind === "acceptance"; // the application decides what this step does; it can only be left out
    const addedBox = h("p", { class: "info-box small" }, "The last step was added by the application, because the plan had no tests for what is new. Without them a wrong change can pass. Remove the step if you do not want it.");
    const draw = () => {
      addedBox.hidden = !steps.includes(added);
      fill(stepsEl, ...steps.map((s, i) => h("div", { class: "plan-step" },
        h("div", { class: "row" }, h("strong", {}, i + 1), early(s) ? h("span", {}, s.title) : h("input", { value: s.title, maxlength: 200, "aria-label": `Title of step ${i + 1}`, oninput: (e) => { s.title = e.target.value; touched(); } }),
          early(s) ? h("span", { class: "spacer" }) : select([{ value: "code", label: "code" }, { value: "tests", label: "tests" }, { value: "docs", label: "documentation" }], s.kind, { style: "flex:none", "aria-label": "Kind", onchange: (e) => { s.kind = e.target.value; touched(); } }),
          h("button", { class: "link danger", disabled: !early(s) && steps.filter((x) => !early(x)).length < 2, title: early(s) || steps.filter((x) => !early(x)).length > 1 ? "Remove this step" : "A plan needs a step that changes something", onclick: () => {
            steps = steps.filter((x) => x !== s);
            for (const x of steps) x.depends_on = x.depends_on.filter((d) => d !== i + 1).map((d) => (d > i + 1 ? d - 1 : d));
            touched(); draw();
          } }, "Remove")),
        early(s) ? h("p", { class: "small" }, s.description, s.files.length ? [" File: ", h("code", {}, s.files.join(", "))] : null) : area(s.description, { "aria-label": "Description", oninput: (e) => { s.description = e.target.value; touched(); } }),
        early(s) ? null : h("label", { class: "small" }, "Files", h("input", { value: s.files.join(", "), placeholder: "not known yet", oninput: (e) => { s.files = e.target.value.split(",").map((x) => x.trim()).filter(Boolean); touched(); } })),
        h("span", { class: "muted small" }, [s.covers.length && this.run.requirements.length ? `for ${s.covers.join(", ")}` : "", s.depends_on.length ? `after step ${s.depends_on.join(", ")}` : ""].filter(Boolean).join("; ")))));
    };
    draw();
    this.parts.push(() => { if (!edited) { steps = copy(); added = p.tests_added ? steps[steps.length - 1] : null; draw(); } });
    const chosen = (p.acceptance || []).map((t) => [h("input", { type: "checkbox", checked: true }), t]);
    const questions = r.notes.filter((n) => n.kind === "question" && n.status === "open" && !n.answer).map((n) => [n, h("input", { "aria-label": n.text })]);
    const answered = () => Object.fromEntries(questions.filter(([, i]) => i.value.trim()).map(([n, i]) => [n.id, i.value]));
    const ignore = h("input", { type: "checkbox" });
    const assumptions = r.notes.filter((n) => n.kind === "assumption");
    const [command, commandHint] = commandInput(a, "Test command");
    const baseline = h("input", { type: "checkbox", disabled: !a.data.can_execute });
    const note = this.remark("note", { rows: 2, "aria-label": "Remark", placeholder: "Remark for the model (optional)" });
    if (r.kind === "review") {
      return h("section", { class: "card decision" }, h("h3", {}, "Start this review?"), h("p", {}, p.understanding),
        h("div", { class: "row" }, h("button", { class: "primary", onclick: () => this.decide("approve", { command: "" }) }, "Start the review")), h("p", { class: "muted small" }, "To review other files, cancel this run and name them in a new one."));
    }
    const points = () => this.run.requirements.filter((x) => !["context", "excluded"].includes(x.type));
    const unclear = () => points().filter((x) => x.question && !x.answer);
    const other = select([{ value: "", label: `keep: ${r.strategy.name || "standard"}` }, ...Object.entries(config.strategies).filter(([k]) => k !== "auto" && k !== r.strategy.name).map(([value, label]) => ({ value, label }))], "", { "aria-label": "Other strategy" });
    return h("section", { class: "card decision" }, h("h3", {}, "Is this the right plan?"),
      this.part(() => (points().length ? h("p", {}, `The task has ${points().length} point(s). `, h("button", { class: "link", onclick: () => { this.tab = "requirements"; this.drawTabs(); this.tabsEl.scrollIntoView({ block: "start" }); } }, "Check the list below"),
        " before you approve: what is not on it is not verified.") : null)),
      this.part(() => (unclear().length ? h("div", { class: "warn-box small" }, h("strong", {}, "Not clear in the task:"), h("ul", {}, ...unclear().map((x) => h("li", {}, `${x.key}: ${x.question}`)))) : null)),
      p.assigned && p.assigned.length ? h("p", { class: "info-box small" }, `The plan of the model did not mention ${p.assigned.join(", ")}. The application gave them to the step that fits best.`) : null,
      p.source === "app" ? h("p", { class: "info-box small" }, `This simple plan was made by the application, not by a model${r.reason ? `: ${r.reason}` : ""}.`) : null,
      addedBox,
      a.data.spec_unseen ? h("p", { class: "warn-box small" }, `The specification is too long for one request to this model. The plan was made without some of it (${a.data.spec_unseen}). Compare the plan with these sections, or choose a model with a larger context window.`) : null,
      r.options.hidden_values ? h("p", { class: "info-box small" }, "Something in your task or specification looks like a password or key. Models get [REDACTED-SECRET] in its place.") : null,
      p.understanding ? said("The model understands the task as (not checked)", p.understanding) : null,
      questions.length ? h("div", { class: "warn-box" }, h("strong", {}, "The model asks:"), ...questions.map(([n, input]) => h("label", {}, n.text, input)), h("label", { class: "inline" }, ignore, "Continue without answers")) : null,
      assumptions.length ? h("div", {}, h("h4", {}, "Assumptions of the model (not checked)"), h("ul", { class: "small" }, ...assumptions.map((n) => h("li", {}, n.text)))) : null,
      stepsEl,
      h("button", { class: "link", onclick: () => { steps.push({ title: "", description: "", kind: "code", files: [], covers: [], depends_on: [] }); touched(); draw(); } }, "+ Add a step"),
      chosen.length ? h("div", {}, h("h4", {}, "Acceptance criteria suggested by the model"), ...chosen.map(([c, t]) => h("div", {}, h("label", { class: "inline" }, c, t)))) : null,
      h("h4", {}, "Tests"), h("label", {}, "Command", command), commandHint,
      h("label", { class: "inline" }, baseline, "Run it once now, before any change, to know what already fails"),
      a.data.can_execute ? null : h("p", { class: "muted small" }, "Running commands is disabled on this server. The agent can still plan and propose; results will be marked as not verified."),
      note,
      h("div", { class: "row" }, h("button", { class: "primary", onclick: () => this.decide("approve", {
        steps: edited ? steps.map((s) => ({ title: s.title, description: s.description, kind: s.kind, files: s.files, covers: s.covers, depends_on: s.depends_on })) : null,
        criteria: chosen.filter(([c]) => c.checked).map(([, t]) => t), answers: answered(),
        ignore_questions: ignore.checked, command: command.value, run_baseline: baseline.checked, note: note.value,
      }) }, "Approve plan")),
      this.refuse("plan", "Ask for a different plan", () => ({ answers: answered() })),
      r.strategy.name ? h("details", {}, h("summary", {}, "Work more or less thoroughly"), h("div", { class: "row" }, other, h("button", { onclick: () => {
        if (other.value) this.decide("reject", { strategy: other.value }); else toast("Choose another strategy first.", "warn");
      } }, "Plan again like this"))) : null);
  }

  lastTest(title) {
    const item = this.run.items.find((i) => i.status === "active" || i.status === "failed");
    const res = item && item.evidence.result;
    if (!res) return null;
    const f = item.evidence.finding;
    return h("details", { open: true }, h("summary", {}, title),
      f && f.name ? h("div", { class: "finding" }, h("p", {}, badge(f.name, "warn"), f.text), f.quote ? h("pre", { class: "console" }, f.quote) : null) : null, testResult(res, item.evidence.verdict));
  }

  patchCard() {
    const r = this.run;
    const a = r.approval;
    const item = r.items.find((i) => i.id === a.item_id) || { title: "" };
    const edits = {};
    const boxes = new Map(a.patch.files.map((f) => [f.path, h("input", { type: "checkbox", checked: true, title: "Accept this file", "aria-label": `Accept ${f.path}`, onclick: (e) => e.stopPropagation() })]));
    const seen = h("input", { type: "checkbox" });
    const asked = () => this.run.approval.needs_confirmation || [];
    const [command, commandHint] = commandInput(a, "Test command");
    const note = this.remark("note", { rows: 2, "aria-label": "Remark", placeholder: "Remark for the next steps (optional)" });
    const accept = (run) => {
      const all = [...boxes].every(([, b]) => b.checked);
      if (asked().length && !seen.checked) { toast("Confirm that you have seen the warnings.", "warn"); return; }
      this.decide("approve", { run_tests: run, command: run ? command.value : null, acknowledge: seen.checked, note: note.value, edits,
        paths: all ? null : [...boxes].filter(([, b]) => b.checked).map(([p]) => p) });
    };
    const controls = (f) => [
      f.op === "delete" ? null : h("button", { class: "link", onclick: async (e) => {
        e.preventDefault();
        try {
          const text = area(edits[f.path] ?? (await get(this.url(`/proposed-file?path=${encodeURIComponent(f.path)}`))).content, { rows: 24, class: "mono", spellcheck: "false", wrap: "off" });
          if ((await modal(`Edit ${f.path}`, text, [{ label: "Use my version", value: "ok", class: "primary" }])) === "ok") {
            edits[f.path] = text.value;
            fill(mark, ...Object.keys(edits).map((p) => badge(`${p}: your version`, "info")));
            fill(words, list());
          }
        } catch (ex) { errorToast(ex); }
      } }, "Edit"),
      this.showDiff ? h("button", { class: "link", onclick: (e) => { e.preventDefault(); this.showDiff(`${f.path} (proposed)`, f.diff); } }, "Open") : null,
      boxes.get(f.path)];
    const mark = h("div");
    const tests = a.tests || null; // written from the task, before the change
    if (a.data.aside) { // a yes or no question of the application about tests that nobody can confirm
      const fixed = (a.data.corrected || []).length;
      const all = fixed === a.data.warnings.length;
      const why = this.remark("why", { rows: 2, "aria-label": "Why these tests are right", placeholder: "If you keep them: why are they right? (optional, helps the correction)" });
      return h("section", { class: "card decision" }, h("h3", {}, all ? "Correct these tests?" : fixed ? "Correct or leave out these tests?" : "Leave these tests out?"), h("p", {}, a.data.summary),
        h("ul", { class: "warnings" }, ...a.data.warnings.map((w) => h("li", { class: "serious" }, w.text))), fileDiffs(a.patch.files, { open: !this.compact }),
        this.lastTest("The last test run"),
        h("label", { class: "inline" }, seen, "I have looked at these tests"),
        h("label", {}, "Test command", command), commandHint, why,
        h("div", { class: "row wrap" },
          h("button", { class: "primary", disabled: !a.data.can_execute, onclick: () => accept(true) }, fixed ? "Accept this and run the tests" : "Leave them out and run the others"),
          h("button", { onclick: () => accept(false) }, fixed ? "Accept this without running" : "Leave them out"),
          h("button", { onclick: () => this.decide("reject", { note: why.value }) }, "Keep these tests")));
    }
    const list = () => h("div", {}, tests ? testsToApprove(this.run, tests, edits) : null);
    const words = this.part(list);
    const can = a.data.can_execute;
    return h("section", { class: "card decision" }, h("h3", {}, tests ? "Do these tests say what you want?" : "Accept this change? ", tests ? null : h("span", { class: "muted small" }, `Step: ${item.title}`)),
      tests ? h("p", { class: "info-box small" }, a.data.model ? "A model wrote them from your task, before the program is changed. Whoever writes the change does not see them. Compare each expected value with your words: a wrong test leads to a wrong program." : "The application took them from the examples in your task, word for word. No model was asked.") : null,
      a.data.summary ? said(`${a.data.provider_id || "model"}${a.data.model ? " / " + a.data.model : ""} says (not checked)`, a.data.summary) : null,
      this.lastTest("The last test run, which this change answers"),
      this.part(() => ((this.run.approval.data.warnings || []).length ? h("ul", { class: "warnings" }, ...this.run.approval.data.warnings.map((w) => h("li", { class: asked().includes(w.code) ? "serious" : "small" }, w.text))) : null)),
      this.part(() => (asked().length ? h("label", { class: "inline" }, seen, "I have looked at these warnings and accept them") : null)),
      words,
      tests ? h("details", {}, h("summary", {}, "The complete file, to look at or edit"), fileDiffs(a.patch.files, { open: !this.compact, extra: controls })) : fileDiffs(a.patch.files, { open: !this.compact, extra: controls }), mark,
      a.data.also_without ? h("p", { class: "muted small" }, "The tests from the task run a second time without the change, to see whether they notice it.") : null,
      h("p", { class: "muted small" }, "Accepted changes go to the working copy of this run, not to your project."),
      h("label", {}, "Test command", command), commandHint, note,
      h("div", { class: "row wrap" },
        h("button", { class: a.data.can_execute ? "primary" : "", disabled: !a.data.can_execute, title: a.data.can_execute ? "" : "Running commands is disabled on this server", onclick: () => accept(true) }, tests ? "Accept and run them before the change" : "Accept and run this command"),
        h("button", { class: can ? "" : "primary", onclick: () => accept(false) }, "Accept without running"),
        tests ? h("button", { onclick: () => this.decide("reject", { leave_out: true }) }, "Go on without these tests") : null),
      this.refuse("patch", "Ask for a different change"));
  }

  runCard() {
    const a = this.run.approval;
    const [command, commandHint] = commandInput(a, "Command");
    const why = { baseline: "To know what fails before any change.", acceptance: "To see that the tests from the task notice what is missing.", counter: "To run the tests from the task without the change.", step: "To test the change of this step.", final: "To test the complete change." }[a.data.purpose] || "";
    return h("section", { class: "card decision" }, h("h3", {}, "Run this command?"), h("p", {}, why, this.run.reason ? ` (${this.run.reason})` : ""),
      h("label", {}, "Command", command), commandHint, h("p", { class: "muted small" }, "It runs in an isolated container without network, on a copy that is thrown away."),
      h("div", { class: "row" }, h("button", { class: "primary", onclick: () => this.decide("approve", { command: command.value }) }, "Run it"),
        h("button", { onclick: () => this.decide("reject") }, "Do not run it")));
  }

  finalCard() {
    const r = this.run;
    const a = r.approval;
    const files = a.data.files || [];
    const met = r.criteria.map((c) => [c, h("input", { type: "checkbox", checked: c.status === "confirmed" })]);
    const drift = a.drift || [];
    const holder = h("div", {}, h("p", { class: "muted" }, "Loading the complete change…"));
    get(this.url("/diff")).then((d) => fill(holder, d.files.length ? fileDiffs(d.files, { open: !this.compact, extra: this.showDiff ? (f) => h("button", { class: "link", onclick: (e) => { e.preventDefault(); this.showDiff(f.path, f.diff); } }, "Open") : null })
      : h("p", {}, "No file was changed."))).catch(errorToast);
    const seen = h("input", { type: "checkbox" });
    const must = () => (this.run.approval.needs_confirmation || []).length > 0;
    const [command, commandHint] = commandInput(a, "Test command");
    if (!command.value) command.value = r.options.test_command || "";
    const send = (extra) => {
      if (must() && !seen.checked) { toast("Confirm that not everything works.", "warn"); return false; }
      return this.decide("approve", { criteria_met: met.filter(([, b]) => b.checked).map(([c]) => c.id), acknowledge: seen.checked, ...extra });
    };
    return h("section", { class: "card decision" }, h("h3", {}, files.length ? "Apply the result to your project?" : "The run is done. Close it?"),
      this.part(() => completionBox(this.run)),
      this.part(() => (must() ? h("label", { class: "inline" }, seen, "I know that not everything works, and want it anyway") : null)),
      r.result.verified ? h("p", { class: "info-box" }, `Exactly this content was tested, ${r.result.tests_text}. ${r.result.tests_show || ""}`)
        : h("p", { class: "warn-box" }, `Not verified: ${r.result.tests_text}.`, r.result.tests_skipped ? " You decided not to run the tests." : ""),
      verdictList(r.result.last_verdict),
      this.reviewBox(),
      met.length ? h("div", {}, h("h4", {}, "Which criteria are met? (your judgement)"), ...met.map(([c, b]) => h("div", {}, h("label", { class: "inline" }, b, c.text)))) : null,
      drift.length ? h("div", { class: "warn-box" }, h("p", {}, `You changed ${drift.join(", ")} in the project since the run began. Nothing of yours will be overwritten.`),
        h("button", { onclick: () => this.act("/take-over", {}, "Your changes were taken over into the run.") }, "Take my changes over into this run")) : null,
      holder,
      h("div", { class: "row wrap" },
        h("button", { class: "primary", disabled: drift.length > 0, onclick: async () => { if (await send({})) toast(files.length ? "Applied. You can revert it under Code → Patches." : "Closed.", "ok"); } }, files.length ? "Apply to the project" : "Close"),
        files.length ? h("button", { disabled: drift.length > 0, title: "Stores the change under Code → Patches without applying it", onclick: () => send({ propose_only: true }) }, "Keep as a patch proposal") : null),
      files.length && config.can_execute ? h("details", {}, h("summary", {}, "Run the tests again"), h("p", { class: "muted small" }, "For example after you added a requirement or named a test. No model is asked."), h("label", {}, "Test command", command), commandHint,
        h("button", { onclick: () => this.decide("reject", { run_tests: true, command: command.value }) }, "Run the tests again")) : null,
      this.refuse("final", "Something is missing"));
  }

  reviewBox(choose = true) {
    const rev = this.run.result.review;
    if (!rev) return null;
    const findings = this.run.notes.filter((n) => n.kind === "finding").map((n) => [n, h("input", { type: "checkbox", "aria-label": "Select this finding" })]);
    const kind = { confirmed: "error", defect: "warn", assumption: "warn", tests: "info", disputed: "muted", no_evidence: "muted" };
    return h("details", { open: findings.length > 0 }, h("summary", {}, `Review: ${findings.length} finding(s)`),
      h("p", { class: "muted small" }, rev.text, " Findings are statements of models. Check them before you act on them."),
      h("ul", { class: "plain small" }, ...findings.map(([n, box]) => h("li", {}, choose ? box : null, " ", badge(n.data.label, kind[n.data.category] || ""), badge(n.data.severity), n.text,
        n.data.evidence ? h("div", { class: "muted" }, h("code", {}, n.data.evidence), n.data.quoted ? "" : " (this text was not found in the files)") : null,
        h("div", { class: "muted" }, `found by ${n.data.by.join(", ") || "the second look only"}`, n.data.confirmed_by.length ? `; confirmed by ${n.data.confirmed_by.join(", ")}` : "", n.data.disputed_by.length ? `; disputed by ${n.data.disputed_by.join(", ")}` : "")))),
      choose && findings.length ? h("button", { onclick: () => {
        const picked = findings.filter(([, b]) => b.checked).map(([n]) => `- ${n.text}`);
        if (!picked.length) { toast("Select at least one finding.", "warn"); return; }
        this.decide("reject", { note: `Correct these findings of the review:\n${picked.join("\n")}` });
      } }, "Let the agent work on the selected findings") : null);
  }

  stoppedCard() {
    const r = this.run;
    const code = r.reason_code;
    const question = [...r.notes].reverse().find((n) => n.kind === "question" && !n.answer && n.status === "open");
    const answer = this.remark("answer", { rows: 2, "aria-label": "Answer" });
    const hint = this.remark("hint", { rows: 2, "aria-label": "Hint", placeholder: "Hint for the model (optional)" });
    const limits = limitsEditor(r.budget, r.usage);
    const roles = rolesEditor(r.classification, r.options.roles);
    const withStep = r.can_leave_step;
    const go = (action) => {
      const chosen = roles.get();
      // Only what differs is sent; a role without a provider goes back to the model it falls back to.
      const differs = Object.fromEntries([...new Set([...Object.keys(r.options.roles), ...Object.keys(chosen)])]
        .filter((k) => ["provider_id", "model"].some((f) => ((chosen[k] || {})[f] || "") !== ((r.options.roles[k] || {})[f] || "")))
        .map((k) => [k, chosen[k] || { provider_id: "" }]).filter(([k, v]) => k !== "default" || v.provider_id));
      this.act("/resume", { action, note: hint.value, budget: limits.get(), roles: differs, answers: question && answer.value.trim() ? { [question.id]: answer.value } : {} });
    };
    if (code === "notebook" && r.notebook) return this.notebookCard(roles, go);
    return h("section", { class: `card decision ${r.state === "PAUSED" ? "" : "stopped"}` }, h("h3", {}, r.state === "PAUSED" ? "Paused" : "The run stopped"),
      h("p", {}, r.reason), question && code === "question" ? h("label", {}, question.text, answer) : null, this.lastTest("Last test run"),
      code === "question" ? null : hint,
      h("details", { open: code === "budget" }, h("summary", {}, "Limits"), limits.el),
      h("details", { open: ["provider", "no_provider", "provider_timeout", "rate_limited", "context_too_small", "unusable_answers"].includes(code) }, h("summary", {}, "Models"),
        h("p", { class: "muted small" }, "Another model is used only if you choose it here."), roles.el),
      h("div", { class: "row wrap" }, h("button", { class: "primary", onclick: () => go("continue") }, "Continue"),
        withStep ? h("button", { onclick: () => go("accept") }, "Keep the change as it is") : null,
        withStep ? h("button", { onclick: () => go("skip") }, "Leave this step out") : null));
  }

  notebookCard(roles, go) {
    const job = this.run.notebook;
    const done = job.status === "imported" || job.status === "expired";
    return h("section", { class: "card decision" }, h("h3", {}, "Your notebook has the next turn"),
      done ? h("p", {}, job.status === "expired" ? "The job expired. Continue to prepare a new one." : "The result is imported.") : [h("ol", { class: "small" }, h("li", {}, "Download the job file."),
        h("li", {}, `Run it in a notebook that you start yourself (model ${job.model}). It expires ${fmtTime(job.expires_at)}.`),
        h("li", {}, "Import the result file. The run goes on then.")), jobActions(job.id, () => this.load(), { cancel: false })],
      h("p", { class: "muted small" }, "The job file contains the task and the source files of this request, and no credentials."),
      h("details", {}, h("summary", {}, "Use another model instead"), roles.el),
      h("div", { class: "row wrap" },
        h("button", { class: done ? "primary" : "", onclick: () => go("continue") }, done ? "Continue" : "Continue with the selected model")));
  }

  finishedCard() {
    const r = this.run;
    if (r.state === "CANCELLED") return h("section", { class: "card decision" }, h("h3", {}, "Cancelled"), h("p", {}, "The project was not changed."));
    if (r.state === "FAILED") return h("section", { class: "card decision stopped" }, h("h3", {}, "Failed"), h("p", {}, r.reason));
    return h("section", { class: `card decision ${allShown(r) ? "done" : "plain"}` }, h("h3", {}, r.result.applied ? "Applied to the project" : r.result.patch_id ? "Stored as a patch proposal" : "Closed without a change"),
      completionBox(r),
      h("p", {}, r.result.verified ? `Exactly this content was tested, ${r.result.tests_text}. ${r.result.tests_show || ""}` : `Not verified: ${r.result.tests_text}.`),
      this.reviewBox(false),
      r.result.patch_id ? h("p", { class: "muted small" }, "You find the patch under Code → Patches. There you can ", r.result.applied ? "revert it." : "apply it.") : null);
  }

  // -- details ----------------------------------------------------------------------------------------------------------
  drawTabs() {
    const tabs = [...(this.run.requirements.length ? [["requirements", "Requirements"]] : []), ["changes", "Changes"], ["tests", "Tests"], ["timeline", "History"], ["requests", "Requests"], ["task", "Task"]];
    fill(this.tabsEl, tabs.map(([k, label]) => h("button", { role: "tab", class: this.tab === k ? "active" : "", tabindex: this.tab === k ? 0 : -1, "aria-selected": String(this.tab === k), onclick: () => { this.tab = k; this.drawTabs(); } }, label)));
    const el = h("div"); // of this drawing alone: an answer that arrives after another tab was chosen has no place to appear
    fill(this.detail, el);
    this[`tab_${this.tab}`](el).catch(errorToast);
  }

  async tab_requirements(el) { fill(el, requirementsTable(this, config.requirement_types)); }

  async tab_changes(el) {
    const d = await get(this.url("/diff"));
    fill(el, h("p", { class: "muted small" }, "All accepted changes of this run against the project as it was when the run began."),
      d.files.length ? fileDiffs(d.files, { open: false }) : h("p", { class: "muted" }, "Nothing accepted yet."));
  }

  async tab_tests(el) {
    const steps = (await get(this.url("/steps"))).filter((s) => s.kind === "execute");
    if (this.run.state === "TESTING") el.append(h("h4", {}, "Running now"), this.liveEl = h("pre", { class: "console" }));
    else this.liveEl = null;
    if (!steps.length) el.append(h("p", { class: "muted" }, "No test was run yet."));
    for (const s of steps) {
      const d = h("details", { class: "step" }, h("summary", {}, badge(s.detail.result ? (s.detail.result.ok ? "passed" : "not passed") : s.status, s.detail.result && s.detail.result.ok ? "ok" : s.status === "running" ? "info" : "error"),
        h("code", {}, (s.detail.result && s.detail.result.command) || s.detail.command || ""), h("span", { class: "muted small" }, ` ${s.detail.purpose || ""} · ${fmtTime(s.started_at)}`)));
      d.addEventListener("toggle", async () => {
        if (!d.open || d.dataset.loaded) return;
        d.dataset.loaded = "1";
        try {
          const full = await get(this.url(`/steps/${s.id}`));
          if (s.detail.result) d.append(testResult(s.detail.result, s.detail.verdict));
          d.append(h("pre", { class: "console" }, (full.execution && full.execution.output) || "(no output)"));
        } catch (e) { errorToast(e); }
      });
      el.append(d);
    }
    if (this.run.state === "TESTING") await this.liveOutput();
  }

  async liveOutput() {
    const o = await get(this.url("/output"));
    if (this.liveEl && this.liveEl.isConnected) { this.liveEl.textContent = o.output || "(no output yet)"; this.liveEl.scrollTop = this.liveEl.scrollHeight; }
    if (this.showOutput) this.showOutput(`Agent: ${this.run.title}`, o.output, o.running);
  }

  async tab_timeline(el) {
    const who = { user: "you", app: "app", model: "model" };
    const list = h("ol", { class: "timeline small" });
    const more = h("button", { hidden: true }, "Show older entries");
    let first = 0;
    const draw = async () => {
      const events = await get(this.url(`/events${first ? `?before=${first}` : ""}`));
      list.append(...events.reverse().map((e) => h("li", {}, h("span", { class: "muted" }, fmtTime(e.at)), h("span", {}, who[e.actor] || e.actor),
        h("span", {}, e.to_state ? h("strong", {}, STATES[e.to_state]) : e.type.replaceAll("_", " "), e.message ? `: ${e.message}` : ""))));
      more.hidden = events.length < 300;
      if (events.length) first = events[events.length - 1].id;
    };
    more.addEventListener("click", () => draw().catch(errorToast));
    await draw();
    fill(el, list, more);
  }

  async tab_requests(el) {
    const steps = (await get(this.url("/steps"))).filter((s) => s.kind === "model");
    if (!steps.length) { el.append(h("p", { class: "muted" }, "No model was asked yet.")); return; }
    for (const s of steps) {
      const c = s.context || {};
      const more = h("div");
      const d = h("details", { class: "step" }, h("summary", {}, badge(s.status, s.status === "done" ? "ok" : s.status === "running" ? "info" : "error"), ` ${(config.roles[s.role] || { name: s.role }).name} · ${s.provider_id} / ${s.model || "default"}`,
        h("span", { class: "muted small" }, ` · in ${s.prompt_tokens ?? `~${s.est_prompt_tokens}`}, out ${s.completion_tokens ?? `~${Math.round(s.output_chars / 4)}`} · ${s.finished_at ? minutes(s.finished_at - s.started_at) : "running"}`)), more);
      d.addEventListener("toggle", async () => {
        if (!d.open || d.dataset.loaded) return;
        d.dataset.loaded = "1";
        try {
          const full = await get(this.url(`/steps/${s.id}`));
          fill(more, h("p", { class: "small" }, h("strong", {}, "Why this model: "), s.routing || "chosen for this run"), s.error ? h("p", { class: "error small" }, s.error) : null,
            c.included ? h("div", { class: "small" }, h("strong", {}, `Sent: ${c.used_tokens} of ${c.room_tokens} tokens (estimated)`), h("ul", {}, ...c.included.map((x) => h("li", {}, `${x.title}${x.ref && x.kind !== "memory" ? ` ${x.ref}` : ""}${x.mode && x.mode !== "complete" ? `, ${x.mode}` : ""}: ${x.tokens}`, x.why ? h("span", { class: "muted" }, ` (${x.why})`) : null)))) : null,
            c.left_out && c.left_out.length ? h("div", { class: "small" }, h("strong", {}, "Left out for lack of room"), h("ul", {}, ...c.left_out.map((x) => h("li", {}, x.title || String(x), x.why ? ` (${x.why})` : "")))) : null,
            h("details", {}, h("summary", { class: "small" }, "Answer of the model"), h("pre", { class: "console" }, full.output_text || "(empty)")));
        } catch (e) { errorToast(e); }
      });
      el.append(d);
    }
  }

  async tab_task(el) {
    const r = this.run;
    const o = r.options;
    const list = (title, items) => (items && items.length ? h("div", {}, h("h4", {}, title), h("ul", { class: "small" }, ...items.map((x) => h("li", {}, x)))) : null);
    fill(el, h("h4", {}, "As you wrote it"), h("pre", { class: "console" }, r.request_text),
      r.spec ? h("p", {}, `Specification: ${r.spec.chars} characters. `, h("a", { href: this.url("/spec"), target: "_blank", rel: "noopener" }, "Show it")) : null,
      list("Restrictions", o.restrictions), list("May be changed", o.allowed_paths), list("Must not be changed", o.protected_paths), list("Files to look at first", o.files),
      list("Decisions and remarks", r.notes.filter((n) => n.kind === "decision").map((n) => `${n.source === "user" ? "You" : "Application"}: ${n.text}`)),
      list("Questions", r.notes.filter((n) => n.kind === "question").map((n) => `${n.text}${n.answer ? ` → ${n.answer}` : " (not answered)"}`)),
      list("What did not work", r.notes.filter((n) => n.kind === "failed_attempt").map((n) => n.text)),
      list("Files that are not in the working copy", r.left_out.map((f) => `${f.path}: ${f.note}`)));
  }
}

/** Passed tests are only good news if they look at what was asked for. */
const passedColour = (r) => (!r.completion || allShown(r) ? "ok" : "info");

/** Why a result does not count (reasons), what it leaves open (unsure) and what else was noticed (notes). */
function verdictList(v) {
  const all = v ? [...(v.reasons || []).map((x) => ["serious", x]), ...(v.unsure || []).map((x) => ["", x]), ...(v.notes || []).map((x) => ["muted", x])] : [];
  return all.length ? h("ul", { class: "warnings small" }, ...all.map(([c, x]) => h("li", { class: c }, x))) : null;
}

function testResult(r, verdict) {
  return h("div", { class: "small" }, h("p", {}, r.counts_known ? `${r.passed} passed, ${r.failed} failed, ${r.errors} errors, ${r.skipped} skipped` : "The output has no counts that the application can read",
    ` · exit code ${r.exit_code ?? "none"} · ${r.status}${r.duration_s ? ` · ${r.duration_s.toFixed(1)} s` : ""}${r.truncated ? " · output cut off" : ""}`),
  verdictList(verdict),
  r.failures.length ? h("ul", {}, ...r.failures.slice(0, 15).map((f) => h("li", {}, h("code", {}, f.test), f.message ? `: ${f.message}` : ""))) : null);
}

// ---- dashboard ------------------------------------------------------------------------------------------------------------
const GROUPS = [["waiting", "Wait for you"], ["active", "Working"], ["stopped", "Stopped"], ["finished", "Finished"]];

async function dashboard(body) {
  let filter = sessionStorage.getItem("agent.filter") || "";
  const area = h("div");
  body.append(area);
  const draw = (runs) => {
    clear(area);
    if (!runs.length) {
      area.append(h("div", { class: "empty" }, h("p", {}, "No runs yet."), h("p", {}, "Describe a change or import a specification. The agent plans it, proposes changes and tests them in a copy of your project."),
        h("a", { href: "#/agent/new" }, "Start the first run")));
      return;
    }
    const attention = runs.filter((r) => r.group === "waiting" || r.state === "BLOCKED").length;
    area.append(h("div", { class: "stats" }, ...GROUPS.map(([k, label]) => h("button", { class: `stat ${filter === k ? "active" : ""} ${k === "waiting" && attention ? "attention" : ""}`, "aria-pressed": String(filter === k), onclick: () => {
      filter = filter === k ? "" : k;
      sessionStorage.setItem("agent.filter", filter);
      draw(runs);
    } }, h("strong", {}, runs.filter((r) => r.group === k).length), label))));
    const shown = runs.filter((r) => !filter || r.group === filter);
    area.append(h("table", { class: "grid runs" }, h("thead", {}, h("tr", {}, ...["Run", "State", "Next", "Steps", "Requirements", "Tests", "Used", "Changed"].map((x) => h("th", {}, x)))),
      h("tbody", {}, ...shown.map((r) => h("tr", { dataset: { row: r.id } },
        h("td", {}, h("a", { href: `#/agent/run/${r.id}` }, r.title), h("div", { class: "muted small" }, `${r.project_name} · ${r.model}`)),
        h("td", {}, stateBadge(r), r.live ? h("div", { class: "muted small" }, `${r.live.provider_id}, ${minutes(Math.max(0, Date.now() / 1000 - r.live.since))}`) : null),
        h("td", { class: "small" }, r.group === "finished" ? "" : r.next, r.group === "stopped" ? h("div", { class: "muted" }, r.reason) : null),
        h("td", {}, r.steps.total ? `${r.steps.done} of ${r.steps.total}` : "–", r.steps.verified ? h("div", { class: "muted small" }, `${r.steps.verified} with passed tests`) : null),
        h("td", {}, levelBadge(r.completion) || h("span", { class: "muted small" }, "–"), r.completion && r.completion.level !== "empty" ? h("div", { class: "muted small" }, r.completion.text) : null),
        h("td", {}, r.result.verified ? badge("tests passed", passedColour(r)) : r.result.tests_text === "not tested" ? h("span", { class: "muted small" }, "not tested") : badge("not passed", "warn")),
        h("td", { class: "small" }, `${r.usage.requests} requests`, h("div", { class: "muted" }, `${r.usage.input_tokens + r.usage.output_tokens} tokens · ${minutes(r.usage.active_s)}`)),
        h("td", { class: "small" }, r.files ? `${r.files} file(s)` : "–", h("div", { class: "muted" }, fmtTime(r.updated_at))))))));
    if (!shown.length) area.append(h("p", { class: "muted" }, "Nothing here."));
  };
  const load = async () => {
    try {
      const runs = await get("/api/agent/runs");
      if (!area.isConnected) return;
      draw(runs);
      timer = setTimeout(load, runs.some((r) => r.group === "active") ? 3000 : 15000);
    } catch (e) { if (area.isConnected) { timer = setTimeout(load, 15000); console.warn(e); } }
  };
  await load();
}

// ---- project memory ---------------------------------------------------------------------------------------------------------
export async function memoryView(body, projectId) {
  const pid = projectId || sessionStorage.getItem("code.project") || (state.projects[0] || {}).id;
  if (!pid || !state.projects.some((p) => p.id === pid)) { body.append(h("p", { class: "muted" }, "Create a project first.")); return; }
  const sel = select(state.projects.map((p) => ({ value: p.id, label: p.name })), pid, { "aria-label": "Project", onchange: () => { location.hash = `#/agent/memory/${sel.value}`; } });
  const listEl = h("div");
  const draw = async () => {
    const m = await get(`/api/projects/${pid}/memory`);
    const url = (e) => `/api/projects/${pid}/memory/${e.id}`;
    const act = async (fn) => { try { await fn(); await draw(); } catch (e) { errorToast(e); } };
    clear(listEl);
    if (!m.items.length) listEl.append(h("p", { class: "muted" }, "Nothing noted yet."));
    for (const [title, items] of [["Used by the agent", m.items.filter((e) => m.trusted.includes(e.provenance) && e.status === "active")],
      ["Not used until you confirm it", m.items.filter((e) => !m.trusted.includes(e.provenance) && e.status !== "retired")],
      ["Out of date or retired", m.items.filter((e) => (m.trusted.includes(e.provenance) && e.status !== "active") || e.status === "retired")]]) {
      if (!items.length) continue;
      listEl.append(h("h3", {}, title), h("table", { class: "grid" }, h("tbody", {}, ...items.map((e) => h("tr", {},
        h("td", {}, badge(m.kinds[e.kind]), e.status === "stale" ? badge("its file changed", "warn") : null,
          e.too_long ? h("span", { class: "badge warn", title: "A question takes about 1,800 characters of the project memory along, and an entry is never cut. Divide this one into several." }, "too long for a conversation") : null, h("div", {}, e.text), h("div", { class: "muted small" }, `${m.provenance[e.provenance]} · ${fmtTime(e.updated_at)}${e.source_path ? ` · ${e.source_path}` : ""}${e.used ? ` · part of ${e.used} request(s), last ${fmtTime(e.used_at)}` : m.trusted.includes(e.provenance) ? " · not used yet" : ""}`)),
        h("td", { style: "width:1%;white-space:nowrap" },
          m.trusted.includes(e.provenance) && e.status === "active" ? null : h("button", { class: "link", onclick: () => act(() => patch(url(e), { confirm: true })) }, "Confirm"),
          h("button", { class: "link", onclick: async () => {
            const t = area(e.text, { rows: 5 });
            if ((await modal("Correct entry", t, [{ label: "Save", value: "ok", class: "primary" }])) === "ok") act(() => patch(url(e), { text: t.value }));
          } }, "Edit"),
          e.status === "retired" ? null : h("button", { class: "link", onclick: () => act(() => patch(url(e), { status: "retired" })) }, "Retire"),
          h("button", { class: "link danger", onclick: async () => { if (await confirmDialog("Delete entry", "Delete it for good?", "Delete", true)) act(() => del(url(e))); } }, "Delete")))))));
    }
    if (!form.childElementCount) {
      const kind = select(Object.entries(m.kinds).map(([value, label]) => ({ value, label })), "convention", { "aria-label": "Kind" });
      const text = area("", { rows: 2, maxlength: 4000, "aria-label": "Text", placeholder: "Example: All database access goes through the repository classes in app/store." });
      form.append(h("div", { class: "row" }, kind, h("button", { class: "primary", onclick: () => { if (text.value.trim()) act(async () => { await post(`/api/projects/${pid}/memory`, { kind: kind.value, text: text.value }); text.value = ""; }); } }, "Add")), text);
    }
  };
  const form = h("div", { class: "card" });
  body.append(h("div", { class: "row" }, h("strong", {}, "Project"), sel), h("p", { class: "muted" }, "Short facts that later runs of this project are given. What a model says is never used as a fact until you confirm it."), form, listEl);
  await draw();
}

// ---- page -------------------------------------------------------------------------------------------------------------------
export async function mount(view, hash = location.hash) {
  const current = drawing(view);
  await Promise.all([refreshProjects(), refreshProviders(), loadConfig()]);
  if (!current()) return;
  const [, , sub = "", id = ""] = hash.split("/"); // not the bar: see mount in chat.js
  const tabs = [["", "Runs"], ["new", "New run"], ["specs", "Specifications"], ["memory", "Project memory"]];
  view.append(h("div", { class: "toolbar" }, ...tabs.map(([k, l]) => h("a", { href: `#/agent${k ? "/" + k : ""}`, class: `tab-link ${sub === k || (k === "" && sub === "run") ? "active" : ""}` }, l))));
  const body = h("div", { class: "page" });
  view.append(body);
  if (sub === "run" && id) {
    panel = new RunPanel(body, id, { onGone: () => { location.hash = "#/agent"; } });
    await panel.load();
  } else if (sub === "new") await newRunForm(body, { projectId: id, onCreated: (run) => { location.hash = `#/agent/run/${run.id}`; } });
  else if (sub === "specs") {
    const specs = await import("./specs.js");
    leave = specs.stopSpecs;
    if (current()) await specs.specsView(body, id);
  }
  else if (sub === "memory") await memoryView(body, id);
  else await dashboard(body);
}

export function unmount() {
  if (leave) leave();
  leave = null;
  clearTimeout(timer);
  timer = null;
  if (panel) panel.stop();
  panel = null;
}

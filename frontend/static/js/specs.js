// A long specification, milestone by milestone: how it is divided, what each milestone needs, what the runs of the agent have shown.
import { startWith, stateBadge } from "./agent.js";
import { del, download, get, patch, post } from "./api.js";
import { state } from "./app.js";
import { levelBadge } from "./requirements.js";
import { badge, clear, confirmDialog, errorToast, fill, fmtTime, h, menu, modal, select, toast } from "./ui.js";

const STATES = { shown: ["shown", "ok", "Every requirement of it is shown by a test or was confirmed by you."], applied: ["applied, look at it", "warn", "The change is in the project, but not every requirement is shown."],
  changed: ["changed since", "warn", "Its requirements were shown, but its files are not the ones any more for which that is true."], undone: ["taken back", "warn", "The change of its run was reverted."],
  done: ["done, says you", "ok", "You declared it done. That is not evidence of a test."], skipped: ["left out", "", "You left it out."], waiting: ["waits for you", "warn", "Its run waits for a decision."],
  working: ["working", "info", "Its run is working."], stopped: ["stopped", "warn", "Its run is paused or blocked."], tried: ["tried", "", "Its runs ended without a change in the project."], open: ["open", "", "Nothing was started."] };
const mark = (s) => { const b = badge(STATES[s][0], STATES[s][1]); b.title = STATES[s][2]; return b; };
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
let timer = null;

export const stopSpecs = () => { clearTimeout(timer); timer = null; };

/** ``id``: empty for the list, "new" for the form, otherwise a specification. */
export async function specsView(body, id) {
  stopSpecs();
  if (id === "new") return form(body);
  return id ? one(body, id) : listing(body);
}

async function listing(body) {
  const all = await get("/api/specifications");
  fill(body, h("div", { class: "row wrap" }, h("p", { class: "muted" }, "A long specification is worked on milestone by milestone, in several runs, over days. This page keeps what was shown for each."), h("span", { class: "spacer" }),
    h("a", { class: "button", href: "#/agent/specs/new" }, "Import a specification")),
  all.length ? all.map((m) => h("article", { class: "card" }, h("h3", {}, h("a", { href: `#/agent/specs/${m.id}` }, m.title)), h("p", { class: "muted small" }, `${m.project_name} · ${fmtTime(m.created_at)}`), bar(m),
    m.current ? h("p", { class: "small" }, `Now: ${m.current.seq}. ${m.current.title} `, mark(m.current.state)) : null)) : h("div", { class: "empty" }, h("p", {}, "No specifications yet."),
    h("p", {}, "For one task of a few sentences use “New run”. For a document with several milestones begin here.")));
}

function bar(m) {
  const part = (n, cls) => (n ? h("i", { class: cls, style: `width:${(100 * n) / m.total}%` }) : null);
  return h("div", {}, h("div", { class: "spec-bar", role: "img", "aria-label": summary(m) }, part(m.shown, "shown"), part(m.done, "done"), part(m.skipped, "skipped"), part(m.applied, "applied")), h("p", { class: "small" }, summary(m)));
}

const summary = (m) => [`${m.shown} of ${plural(m.total, "milestone")} shown by tests`, m.done ? `${m.done} declared done by you` : "", m.applied ? `${m.applied} applied but not shown completely` : "", m.skipped ? `${m.skipped} left out` : ""].filter(Boolean).join(", ");

// ---- new --------------------------------------------------------------------------------------------------------------------
async function form(body) {
  const project = select([{ value: "", label: "— choose a project —" }, ...state.projects.map((p) => ({ value: p.id, label: p.name }))], sessionStorage.getItem("code.project") || "", { "aria-label": "Project" });
  const title = h("input", { maxlength: 200, placeholder: "as the title of the document" });
  const text = h("textarea", { rows: 14, placeholder: "Paste a specification in Markdown, or load a file. It is kept word for word.", "aria-label": "Specification" });
  const file = h("input", { type: "file", accept: ".md,.markdown,.txt,.rst", hidden: true, onchange: async () => { const f = file.files[0]; file.value = ""; if (f) { text.value = await f.text(); chosen = null; preview(); } } });
  const found = h("div");
  let chosen = null, again = null, asked = 0;
  const create = h("button", { class: "primary", type: "submit", disabled: true }, "Keep this specification");
  const preview = async () => {
    const mine = ++asked;
    create.disabled = true;
    if (!text.value.trim() || !project.value) { fill(found, text.value.trim() ? h("p", { class: "muted small" }, "Choose the project to see how the document would be divided.") : null); return; }
    try {
      const d = await post(`/api/projects/${project.value}/specifications/preview`, { text: text.value, starts: chosen });
      if (mine !== asked) return;
      create.disabled = !d.parts.length;
      const how = { names: "Divided at headings such as “Milestone 1” or “Phase 2”.", sections: "There are no headings such as “Milestone 1”. These sections ask for something, so they are proposed.", chosen: "Divided at the headings you chose.", none: "" }[d.how];
      const pick = h("details", { open: !d.parts.length }, h("summary", {}, "Choose the headings yourself"), d.sections.map((s) => h("label", { class: "check", style: `padding-left:${Math.max(0, s.level - 1) * 16}px` },
        h("input", { type: "checkbox", checked: s.chosen, onchange: (e) => {
          const now = new Set(d.sections.filter((x) => x.chosen).map((x) => x.line));
          if (e.target.checked) now.add(s.line); else now.delete(s.line);
          chosen = [...now].sort((a, b) => a - b);
          preview();
        } }), ` ${s.title}`)));
      fill(found, d.missing.map((x) => h("p", { class: "warn-box small" }, x)), h("p", { class: "small" }, how, " No model was asked."), d.parts.map((p, i) => h("div", { class: "card" }, h("h4", {}, `${i + 1}. ${p.title}`), lookView(p))),
        d.restrictions.length ? h("div", { class: "info-box small" }, h("p", {}, "Holds for every milestone:"), h("ul", {}, d.restrictions.slice(0, 20).map((x) => h("li", {}, x)))) : null, pick);
    } catch (e) { errorToast(e); }
  };
  text.addEventListener("input", () => { chosen = null; clearTimeout(again); again = setTimeout(preview, 600); });
  project.addEventListener("change", preview);
  const submit = async (e) => {
    e.preventDefault();
    try { location.hash = `#/agent/specs/${(await post(`/api/projects/${project.value}/specifications`, { title: title.value, text: text.value, starts: chosen })).id}`; } catch (ex) { errorToast(ex); }
  };
  fill(body, h("form", { class: "form", onsubmit: submit }, h("h2", {}, "Import a specification"), h("p", { class: "muted" }, "It is divided into milestones. Each one becomes the task of a run when you start it. Nothing starts by itself."),
    h("label", {}, "Project", project), h("label", {}, "Title", title), h("div", { class: "row" }, h("button", { type: "button", onclick: () => file.click() }, "Load a file…"), file), text, found, h("div", { class: "row" }, create)));
}

function lookView(p) {
  const list = (label, items) => (items.length ? h("div", { class: "small" }, label, items.map((x) => [" ", h("code", {}, x)])) : null);
  return h("div", {}, h("p", { class: "muted small" }, `${plural(p.testable, "requirement")} that a test can show${p.requirements > p.testable ? `, ${p.requirements - p.testable} other` : ""} · ${p.size} (${p.why.join(", ")}) · about ${p.tokens} tokens`),
    list("Files that it names:", p.files), list("Files that do not exist yet:", p.new_files),
    p.missing.map((x) => h("p", { class: "warn-box small" }, x)),
    p.unclear.length ? h("details", {}, h("summary", { class: "small" }, `${plural(p.unclear.length, "point")} not clear enough to be checked`), h("ul", { class: "small" }, p.unclear.map((u) => h("li", {}, u.text, h("div", { class: "muted" }, u.why))))) : null);
}

// ---- one --------------------------------------------------------------------------------------------------------------------
async function one(body, id) {
  const url = `/api/specifications/${id}`, open = new Set();
  let seen = "";
  const load = async (m = null) => {
    clearTimeout(timer);
    const now = m || (await get(url));
    if (!body.isConnected) return;
    const key = JSON.stringify(now);
    if (key !== seen) { seen = key; draw(now); }
    if (now.parts.some((p) => p.state === "working")) timer = setTimeout(look, 5000);
  };
  const look = () => load().catch((e) => { console.warn(e); if (body.isConnected) timer = setTimeout(look, 8000); });
  const change = (p, what) => patch(`${url}/milestones/${p.id}`, what).then(load).catch(errorToast);

  const begin = async (p) => {
    try {
      const t = await get(`${url}/milestones/${p.id}/task`);
      if (t.earlier_open.length && !(await confirmDialog("Start this milestone", `These milestones come before it and are not finished: ${t.earlier_open.join("; ")}.`, "Go on"))) return;
      startWith(t.project_id, { request: t.request, spec: t.spec, command: t.command, relevant: t.relevant.join("\n"), part_id: t.part_id, title: t.title });
    } catch (e) { errorToast(e); }
  };
  const decide = async (p, status, label, words) => {
    const note = h("textarea", { rows: 3, maxlength: 2000, value: p.note });
    if ((await modal(label, h("div", {}, h("p", {}, words), h("label", {}, "Note (optional)", note)), [{ label, value: "ok", class: "primary" }])) === "ok") change(p, { status, note: note.value });
  };
  const correct = async (p) => {
    const title = h("input", { value: p.title, maxlength: 200 }), text = h("textarea", { rows: 16, value: p.text });
    const r = await modal("Correct the milestone", h("div", {}, h("p", { class: "muted small" }, "The next run gets this text. The imported document stays as it was."), h("label", {}, "Title", title), h("label", {}, "Text", text)), [{ label: "Save", value: "ok", class: "primary" }]);
    if (r === "ok") change(p, { title: title.value, text: text.value });
  };

  function part(p, m) {
    const e = p.evidence, busy = ["waiting", "working", "stopped"].includes(p.state), over = ["shown", "done", "skipped"].includes(p.state);
    return h("details", { class: `card milestone ${p.state}`, open: open.has(p.id) || (m.current && m.current.id === p.id), ontoggle: (ev) => { if (ev.target.open) open.add(p.id); else open.delete(p.id); } },
      h("summary", {}, h("strong", {}, `${p.seq}. ${p.title}`), " ", mark(p.state), e ? h("span", { class: "muted small" }, ` ${e.verified + e.confirmed} of ${e.total} requirements shown`) : null),
      p.note ? h("p", { class: "small" }, h("strong", {}, "Your note: "), p.note) : null,
      e ? h("div", {}, h("p", { class: "small" }, levelBadge(e), ` ${e.text}`), e.not_shown.length ? h("details", {}, h("summary", { class: "small" }, `${plural(e.not_shown.length, "requirement")} not shown`), h("ul", { class: "small" }, e.not_shown.map((x) => h("li", {}, h("code", {}, x.key), ` ${x.text} `, h("span", { class: "muted" }, `(${x.state})`))))) : null) : null,
      p.changed_later.length ? h("p", { class: "warn-box small" }, "Later runs changed files of this milestone: ", p.changed_later.join(", "), ". Its tests passed for the earlier text. Run the tests of the project again to be sure.") : null,
      p.changed_by_hand.length ? h("p", { class: "warn-box small" }, "Changed since, outside of a run: ", p.changed_by_hand.join(", "), ". What was shown was shown for the earlier text of these files.") : null,
      p.text_changed_after ? h("p", { class: "warn-box small" }, "The text of this milestone was changed after its run.") : null,
      over || ["applied", "changed"].includes(p.state) ? null : lookView(p.look),
      p.runs.length ? h("table", { class: "grid small" }, h("tbody", {}, p.runs.map((r) => h("tr", {}, h("td", {}, h("a", { href: `#/agent/run/${r.id}` }, r.title), h("div", { class: "muted" }, r.group === "finished" ? r.reason : r.next)), h("td", {}, stateBadge(r)),
        h("td", {}, r.result.tests_text), h("td", { class: "muted" }, fmtTime(r.updated_at)))))) : null,
      h("details", {}, h("summary", { class: "small" }, "The text"), h("pre", { class: "console" }, p.text)),
      h("div", { class: "row wrap" }, busy ? h("a", { class: "button", href: `#/agent/run/${p.runs.find((r) => r.group !== "finished").id}` }, "Open its run") : p.state === "skipped" ? null : h("button", { class: over || ["applied", "changed"].includes(p.state) ? "" : "primary", onclick: () => begin(p) }, p.runs.length ? "Start another run…" : "Prepare a run…"),
        p.status === "open" ? [h("button", { onclick: () => decide(p, "done", "Declare it done", "This is your decision. It is shown as yours, not as shown by tests.") }, "Declare done…"), h("button", { onclick: () => decide(p, "skipped", "Leave it out", "The milestone stays in the list and can be taken up again.") }, "Leave out…")]
          : h("button", { onclick: () => change(p, { status: "open" }) }, "Take it up again"),
        h("button", { onclick: () => correct(p) }, "Correct the text…")));
  }

  const draw = (m) => {
    const u = m.usage, top = body.scrollTop;
    fill(body, h("div", { class: "row wrap" }, h("a", { href: "#/agent/specs" }, "← All specifications"), h("h2", {}, m.title), h("span", { class: "spacer" }), h("button", { onclick: () => download(`${url}/report`, "specification-progress.md") }, "Handoff as Markdown"),
      menu("More", [{ label: "Delete", danger: true, run: async () => {
        if (!(await confirmDialog("Delete the specification", "Delete the document and its milestones? The runs of the agent stay.", "Delete", true))) return;
        try { await del(url); toast("Deleted", "ok"); location.hash = "#/agent/specs"; } catch (e) { errorToast(e); }
      } }], { align: "right" })),
    bar(m),
    m.waiting.length ? h("div", { class: "warn-box small" }, "Waits for you: ", m.waiting.map((w, i) => [i ? ", " : "", h("a", { href: `#/agent/run/${w.run_id}` }, w.title), ` (${w.next})`])) : null,
    h("dl", { class: "kv" }, m.current ? [h("dt", {}, "Now"), h("dd", {}, `${m.current.seq}. ${m.current.title} `, mark(m.current.state))] : [h("dt", {}, "Now"), h("dd", {}, "Every milestone is finished or left out.")],
      h("dt", {}, "Models"), h("dd", {}, `${plural(u.requests, "request")}, ${u.tokens} tokens · ${u.paid_requests ? `$${u.usd.toFixed(4)} known${u.unknown ? `, ${plural(u.unknown, "request")} of unknown cost` : ""}` : "no request that can cost money"}`),
      h("dt", {}, "Last checkpoint"), h("dd", {}, m.checkpoint ? [h("a", { href: `#/agent/run/${m.checkpoint.run_id}` }, m.checkpoint.title), `, ${fmtTime(m.checkpoint.at)}`] : "nothing was started")),
    m.parts.map((p) => part(p, m)),
    m.restrictions.length ? h("div", { class: "info-box small" }, h("p", {}, "Holds for every milestone:"), h("ul", {}, m.restrictions.map((x) => h("li", {}, x)))) : null,
    h("p", { class: "muted small" }, "“Shown” means that a test ran on exactly the version that was applied, or that you confirmed the requirement. What a model says about its own work is not counted."));
    body.scrollTop = top;
  };
  clear(body);
  await load();
}

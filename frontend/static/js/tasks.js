// Everything that works, waits, stopped or ended, from all parts of the application. Approvals are given where they can be read, not here.
import { api } from "./api.js";
import { refreshAgentBadge, refreshProjects, state } from "./app.js";
import { badge, confirmDialog, drawing, errorToast, fill, fmtTime, h, select, statusBadge } from "./ui.js";

const GROUPS = [["waiting", "Wait for you"], ["active", "Working"], ["stopped", "Stopped"], ["finished", "Finished"]];
let timer = null;

const span = (s) => (s === null || s === undefined ? "" : s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : s < 172800 ? `${(s / 3600).toFixed(1)} h` : `${Math.round(s / 86400)} days`);
const words = (s) => s.toLowerCase().replaceAll("_", " ");

export async function mount(view) {
  unmount();
  const current = drawing(view);
  await refreshProjects();
  if (!current()) return;
  const kept = JSON.parse(sessionStorage.getItem("tasks.filter") || "{}");
  let group = kept.group || "", seen = "", kinds = {}, entries = [];
  const project = select([{ value: "", label: "All projects" }, ...state.projects.map((p) => ({ value: p.id, label: p.name }))], state.projects.some((p) => p.id === kept.project) ? kept.project : "", { "aria-label": "Project" });
  const kind = select([{ value: "", label: "All kinds" }], "", { "aria-label": "Kind" });
  const stats = h("div", { class: "stats" }), list = h("div"), page = h("div", { class: "page" }, h("div", { class: "row wrap filters" }, h("h1", {}, "Tasks"), h("span", { class: "spacer" }), project, kind), stats, list);
  view.append(page);
  const remember = () => sessionStorage.setItem("tasks.filter", JSON.stringify({ group, project: project.value, kind: kind.value }));

  const act = (a) => async (e) => {
    if (a.ask && !(await confirmDialog(`${a.label}?`, a.ask, a.label, a.danger))) return;
    e.target.disabled = true;
    // Updating an index answers only when it is finished, so the list is asked for at the same time.
    const sent = api(a.method, a.url, a.body === null ? undefined : a.body);
    setTimeout(() => load().catch(errorToast), 700);
    try { await sent; } catch (ex) { errorToast(ex); }
    await load().catch(errorToast);
    refreshAgentBadge();
  };
  const goTo = (e) => () => {
    if (!e.open) return;
    sessionStorage.setItem("code.project", e.open.project);
    sessionStorage.setItem("code.tab", e.open.tab);
  };

  const row = (e) => h("article", { class: `task ${e.group}`, "aria-label": e.title, dataset: { row: `${e.kind}/${e.id}` } },
    h("div", { class: "row wrap" }, e.bad ? badge(words(e.state), "error") : e.group === "waiting" ? badge(words(e.state), "warn") : statusBadge(words(e.state)), h("a", { href: e.link, onclick: goTo(e) }, e.title),
      h("span", { class: "spacer" }), e.group === "waiting" ? h("a", { class: "button", href: e.link, onclick: goTo(e) }, "Look at it") : null,
      e.actions.map((a) => h("button", { class: a.danger ? "danger" : "", onclick: act(a) }, a.label))),
    h("div", { class: "muted small" }, kinds[e.kind], e.project ? ` · ${e.project}` : "", e.group === "finished" ? ` · ${fmtTime(e.updated_at)}` : ` · since ${fmtTime(e.started_at)}`,
      e.group === "active" ? h("span", { "data-elapsed": `${e.kind}/${e.id}` }, ` · ${span(e.elapsed_s)}`) : e.group === "finished" && e.elapsed_s ? ` · took ${span(e.elapsed_s)}` : "",
      e.work_s ? ` · ${span(e.work_s)} of work` : ""),
    e.detail ? h("div", { class: `small ${e.bad ? "error" : ""}` }, e.detail) : null,
    e.progress ? h("div", { class: "row small" }, h("div", { class: "meter", role: "progressbar", "aria-valuenow": e.progress.done, "aria-valuemax": e.progress.total, "aria-label": e.progress.unit },
      h("i", { style: `width:${Math.min(100, (100 * e.progress.done) / Math.max(1, e.progress.total))}%` })), h("span", { class: "muted" }, `${e.progress.done} of ${e.progress.total} ${e.progress.unit}`)) : null,
    e.group !== "finished" && e.kept ? h("div", { class: "muted small" }, e.kept) : null);

  const draw = () => {
    const mine = entries.filter((e) => (!project.value || e.project_id === project.value) && (!kind.value || e.kind === kind.value));
    fill(stats, GROUPS.map(([k, label]) => h("button", { class: `stat ${group === k ? "active" : ""} ${k === "waiting" && mine.some((e) => e.group === k) ? "attention" : ""}`, "aria-pressed": String(group === k),
      onclick: () => { group = group === k ? "" : k; remember(); draw(); } }, h("strong", {}, mine.filter((e) => e.group === k).length), label)));
    const shown = GROUPS.filter(([k]) => !group || group === k).map(([k, label]) => [k, label, mine.filter((e) => e.group === k)]).filter(([, , l]) => l.length);
    fill(list, shown.length ? shown.map(([k, label, l]) => h("section", { "aria-label": label }, h("h2", {}, label), l.slice(0, k === "finished" ? 60 : 500).map(row)))
      : h("div", { class: "empty" }, h("p", {}, entries.length ? "Nothing here with this choice." : "Nothing works or waits."),
        entries.length ? null : h("p", {}, "Answers, runs of the coding agent, reviews, indexes, commands, requests for notebooks and backups appear here while they work, wait or have failed.")));
  };

  const load = async () => {
    clearTimeout(timer);
    try {
      const r = await api("GET", "/api/activity");
      if (!page.isConnected) return;
      if (!Object.keys(kinds).length) {
        kinds = r.kinds;
        for (const [value, label] of Object.entries(kinds)) kind.append(h("option", { value }, label));
        kind.value = kinds[kept.kind] ? kept.kind : "";
      }
      entries = r.entries;
      const mark = JSON.stringify(entries.map((e) => [e.id, e.state, e.group, e.detail, e.progress, e.title]));
      if (mark !== seen) { if (seen) refreshAgentBadge(); seen = mark; draw(); } else {
        for (const e of entries) { const el = e.group === "active" && list.querySelector(`[data-elapsed="${CSS.escape(`${e.kind}/${e.id}`)}"]`); if (el) el.textContent = ` · ${span(e.elapsed_s)}`; }
      }
    } finally { // also after a failed request: the server may be starting again
      if (page.isConnected) timer = setTimeout(() => { if (document.hidden) wait(); else load().catch(() => {}); }, entries.some((e) => e.group === "active") ? 3000 : 20000);
    }
  };
  const wait = () => document.addEventListener("visibilitychange", () => { if (page.isConnected) load().catch(() => {}); }, { once: true });
  for (const el of [project, kind]) el.addEventListener("change", () => { remember(); draw(); });
  await load();
}

export function unmount() { clearTimeout(timer); timer = null; }

// Administration: resource monitoring, providers, workers, inference jobs and the audit log.
import { get, post } from "./api.js";
import { state } from "./app.js";
import { jobEl } from "./batch.js";
import { viewCosts } from "./costs.js";
import { providerBadge, viewEmbeddings, viewProviders } from "./providers.js";
import { viewReranking } from "./reranking.js";
import { viewServices } from "./research.js";
import { viewUsage } from "./routing.js";
import { badge, clear, confirmDialog, drawing, errorToast, fill, fmtBytes, fmtTime, h, modal, select, statusBadge, toast } from "./ui.js";

let timer = null;

export async function mount(view) {
  if (!state.user || !state.user.is_admin) {
    view.append(h("p", { class: "error" }, "Administrator access required."));
    return;
  }
  const sub = location.hash.split("/")[2] || "status";
  const tabs = [["status", "Status"], ["providers", "Providers"], ["embeddings", "Embeddings"], ["usage", "Usage and routing"], ["costs", "Costs and connections"], ["workers", "Workers"], ["jobs", "Jobs"], ["batch", "Batch jobs"], ["audit", "Audit log"]];
  view.append(h("div", { class: "toolbar" }, ...tabs.map(([k, l]) => h("a", { href: `#/admin/${k}`, class: `tab-link ${sub === k ? "active" : ""}` }, l))));
  const body = h("div", { class: "page" });
  view.append(body);
  await ({ status: viewStatus, providers: async (el, redraw) => { await viewProviders(el, redraw); await viewServices(el, redraw); }, embeddings: async (el, redraw) => { await viewEmbeddings(el, redraw); await viewReranking(el, redraw); }, usage: viewUsage, costs: viewCosts, workers: viewWorkers, jobs: viewJobs, batch: viewBatch, audit: viewAudit }[sub] || viewStatus)(body, again);
}

export function unmount() { if (timer) clearTimeout(timer); timer = null; }

/** Draw the page again, and leave the reader where they were. */
async function again() {
  if (!location.hash.startsWith("#/admin")) return; // left meanwhile: this would draw over another page
  const page = () => document.querySelector("#view .page"), at = page() ? page().scrollTop : 0, el = document.activeElement;
  const card = el && el.closest && el.closest("[data-provider]"), text = el && el.textContent;
  unmount();
  try { await mount(clear(document.getElementById("view"))); } catch (e) { errorToast(e); return; }
  if (page()) page().scrollTop = at;
  const same = card && document.querySelector(`[data-provider="${CSS.escape(card.dataset.provider)}"]`);
  const button = same && [...same.querySelectorAll("button")].find((b) => b.textContent === text);
  if (button) button.focus({ preventScroll: true });
}

function kv(obj) {
  return h("dl", { class: "kv" }, ...Object.entries(obj || {}).flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, String(v))]));
}

async function viewStatus(body) {
  // The page is drawn again all the time: a screen reader hears one line about what was started, not the page.
  const box = h("div", { "aria-live": "off" }), news = h("p", { class: "sr-only", role: "status" });
  body.append(news, box);
  const wanted = drawing(body);
  let failures = 0;
  const show = async () => {
    unmount();
    try {
      const [s, o] = await Promise.all([get("/api/admin/status"), get("/api/admin/operations")]);
      if (!wanted()) return;
      failures = 0;
      const focused = document.activeElement && box.contains(document.activeElement) ? document.activeElement.getAttribute("data-key") : null;
      const scrolled = [...box.querySelectorAll(".table-wrap")].map((t) => t.scrollLeft);
      fill(box, ...operationsPart(o, show), ...statusPart(s));
      box.querySelectorAll(".table-wrap").forEach((t, i) => { t.scrollLeft = scrolled[i] || 0; });
      const said = tidings(o.backups);
      if (news.textContent !== said) news.textContent = said;
      if (focused) { const el = box.querySelector(`[data-key="${CSS.escape(focused)}"]`); if (el) el.focus(); }
      timer = setTimeout(show, o.backups.running ? 1500 : 15000);
    } catch (e) {
      if (!wanted()) return;
      if (!box.firstChild) throw e;
      // What is shown is old now, and says so. A server that restarts comes back.
      if (!failures++) {
        news.textContent = "The server does not answer.";
        const old = box.querySelector(".overall");
        const now = h("div", { class: "overall error" }, h("strong", {}, "The server does not answer"), h("span", { class: "muted" }, ` ${e.message}. The values below are from before; trying again.`));
        if (old) old.replaceWith(now); else box.prepend(now);
      }
      timer = setTimeout(show, 5000);
    }
  };
  await show();
}

/** What a person who started a backup or a check wants to be told. */
function tidings(b) {
  const what = (x) => (x.what === "backup" ? "The backup" : `The check of ${x.name}`);
  if (b.running) return `${what(b.running)} is running.`;
  const r = b.last_result;
  return r ? `${what(r)} ${r.ok ? "is finished." : `failed: ${r.error}`}` : "";
}

const plural = (n, one, many) => `${n} ${n === 1 ? one : many || `${one}s`}`;
const unknown = "cannot be measured here";

function ago(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 90) return "just now";
  if (s < 5400) return `${Math.round(s / 60)} minutes ago`;
  if (s < 129600) return `${Math.round(s / 3600)} hours ago`;
  return `${Math.round(s / 86400)} days ago`;
}

function duration(s) {
  const d = Math.floor(s / 86400), hours = Math.floor(s / 3600) % 24, m = Math.floor(s / 60) % 60;
  return d ? `${plural(d, "day")} ${plural(hours, "hour")}` : hours ? `${plural(hours, "hour")} ${m} min` : `${m} min`;
}

/** A bar for "used of a limit". Without a limit there is no bar: half of an unknown amount is no information. */
function usage(label, used, limit, note = "") {
  if (used === null || used === undefined) return h("div", { class: "usage" }, h("div", { class: "usage-label" }, h("span", {}, label), h("span", { class: "muted" }, unknown)));
  const pct = limit ? Math.min(100, Math.round((100 * used) / limit)) : null;
  const level = pct === null || pct < 80 ? "" : pct < 92 ? "high" : "full";
  return h("div", { class: "usage" },
    h("div", { class: "usage-label" }, h("span", {}, label), h("strong", {}, limit ? `${fmtBytes(used)} of ${fmtBytes(limit)}` : fmtBytes(used))),
    pct === null ? null : h("div", { class: `meter ${level}`, role: "meter", "aria-label": label, "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": pct, "aria-valuetext": `${pct} percent` },
      h("i", { style: `width:${pct}%` })),
    h("div", { class: "small muted" }, [pct === null ? "" : `${pct} %${level ? (level === "full" ? ", nearly full" : ", getting full") : ""}`, note].filter(Boolean).join(" · ")));
}

function operationsPart(o, show) {
  const app = o.application, m = o.machine, st = o.storage, w = o.waiting, g = o.going_on;
  const attention = o.checks.filter((c) => c.status !== "ok").sort((a, b) => (a.status === "fail" ? 0 : 1) - (b.status === "fail" ? 0 : 1));
  if (!o.database_ok) attention.unshift({ status: "fail", name: "database", message: "the database cannot be read" });
  const failed = attention.some((c) => c.status === "fail");
  const waits = [[w.commands, "command", "asks for approval", "ask for approval"], [w.runs, "coding run", "waits for a decision", "wait for a decision"], [w.stopped_runs, "coding run", "is paused or blocked", "are paused or blocked"],
    [w.patches, "patch", "is proposed", "are proposed", "patches"], [w.reviews, "review", "is paused", "are paused"], [w.evaluations, "evaluation", "waits or is paused", "wait or are paused"]]
    .filter(([n]) => n).map(([n, one, is, are, many]) => `${plural(n, one, many)} ${n === 1 ? is : are}`);
  const busy = [[g.answers, "answer"], [g.runs, "coding run"], [g.commands, "command"], [g.indexing, "index", "indexes"], [g.reviews, "review"], [g.evaluations, "evaluation"], [g.jobs, "job"]].filter(([n]) => n).map((x) => plural(...x));
  return [
    h("div", { class: `overall ${failed ? "error" : attention.length ? "warn" : "ok"}` },
      h("strong", {}, failed ? "Something does not work" : attention.length ? `Running; ${plural(attention.length, "thing")} to look after` : "Everything is in order"),
      h("span", { class: "muted" }, ` Version ${o.version}, running for ${duration(o.uptime_s)}`)),
    attention.length ? h("ul", { class: "attention" }, ...attention.map((c) => h("li", {}, badge(c.status === "fail" ? "problem" : "notice", c.status === "fail" ? "error" : "warn"), h("strong", {}, ` ${c.name}: `), c.message))) : null,
    h("div", { class: "cards" },
      h("section", { class: "card" }, h("h3", {}, app.container ? "This container" : "This application"),
        app.container ? usage("Memory", app.container_memory_bytes, app.memory_limit_bytes, app.memory_limit_bytes ? "without file cache" : "no limit is set")
          : usage("Memory", app.memory_bytes, app.memory_limit_bytes),
        kv({ ...(app.container ? { "server process": app.memory_bytes ? fmtBytes(app.memory_bytes) : unknown } : {}), "processor limit": app.cpu_limit ?? "none",
          "average use": app.cpu_percent_since_start === null ? "too early to tell" : `${app.cpu_percent_since_start} % of one core` })),
      h("section", { class: "card" }, h("h3", {}, "Whole machine"),
        usage("Memory", m.memory_bytes && m.available_bytes !== null ? m.memory_bytes - m.available_bytes : null, m.memory_bytes, "all programs"),
        kv({ processors: m.cpus, "load (1, 5, 15 min)": m.load.length ? m.load.join(" / ") : unknown })),
      h("section", { class: "card" }, h("h3", {}, "Storage"),
        usage("Disk with the data", st.disk_used, st.disk_used + st.disk_free, `${fmtBytes(st.disk_free)} free`),
        kv({ database: fmtBytes(st.database_bytes), workspaces: fmtBytes(st.workspaces_bytes), uploads: fmtBytes(st.uploads_bytes), backups: fmtBytes(st.backups_bytes),
          ...(st.previous_data_bytes ? { "data from before a restore": fmtBytes(st.previous_data_bytes) } : {}) })),
      h("section", { class: "card" }, h("h3", {}, "Now"),
        kv({ "going on": busy.join(", ") || "nothing", "waits for a person": waits.join(", ") || "nothing" })),
      h("section", { class: "card" }, h("h3", {}, "Upgrade"),
        h("p", {}, o.upgrade.ready ? badge("ready", "ok") : badge("not yet", "warn"), o.upgrade.ready ? " Nothing speaks against an upgrade." : " First:"),
        o.upgrade.ready ? null : h("ul", { class: "warnings" }, ...o.upgrade.reasons.map((r) => h("li", {}, r))),
        h("p", { class: "small muted" }, `Database schema ${o.schema.now ?? "?"} of ${o.schema.newest}. An upgrade is made on the machine with ./airagctl upgrade; it makes a backup first.`))),
    backupsPart(o.backups, show)];
}

const lacks = (c) => [c.missing ? `${plural(c.missing, "upload or workspace", "uploads or workspaces")} missing` : "", c.damaged ? `${plural(c.damaged, "upload")} not what was uploaded` : ""].filter(Boolean).join(", ");

function backupsPart(b, show) {
  // Not "disabled" while one is at work: the button would lose the focus of the keyboard.
  const act = async (path) => { if (b.running) return; try { await post(path); await show(); } catch (e) { errorToast(e); } };
  const r = b.last_result, off = b.running ? "true" : null;
  const running = b.running ? badge(b.running.what === "backup" ? "making a backup…" : "checking…", "info") : null;
  const last = !b.last || !b.last.created_at ? "No backup was made here yet."
    : `The last backup was made ${ago(b.last.created_at)} (${fmtBytes(b.last.bytes)}, ${b.last.seconds} s)${b.last.verified ? " and passed its check then." : "; it was not checked."}${b.last.there ? "" : " Its file is not here any more."}${b.last.unchanged === false ? " The file has changed since." : ""}`;
  return h("section", { class: "card", id: "backups" },
    h("div", { class: "row wrap" }, h("h3", {}, "Backups"), h("span", { class: "spacer" }), running,
      h("button", { class: "primary", "data-key": "backup", "aria-disabled": off, onclick: () => act("/api/admin/backups") }, "Make a backup now")),
    h("p", {}, last),
    r && !r.ok ? h("div", { class: "warn-box" }, tidings({ last_result: r })) : null,
    r && r.ok && r.state === "degraded" ? h("div", { class: "warn-box" }, h("strong", {}, `${r.name} is incomplete. `), `The archive is undamaged, but ${lacks(r)}. ./airagctl verify names them; an older backup may have them.`)
      : r && r.ok && r.problems ? h("p", { class: "warn small" }, `${r.name}: ${plural(r.problems, "remark")}; ./airagctl verify shows them.`) : null,
    b.files.length ? h("div", { class: "table-wrap" }, h("table", { class: "grid" }, h("thead", {}, h("tr", {}, ...["Backup", "Made", "Size", "Last check", ""].map((x) => h("th", {}, x)))),
      h("tbody", {}, ...b.files.map((f) => h("tr", {}, h("td", { class: "wrap-any" }, f.name, f.kind === "backup" ? null : h("span", {}, " ", f.kind === "before-upgrade" ? badge("before an upgrade", "muted") : f.kind === "imported" ? badge("imported or renamed", "muted") : badge("without the files of projects", "warn"))), h("td", {}, fmtTime(f.created_at), f.created_known ? null : h("span", { class: "muted" }, " (time of the file)")), h("td", {}, fmtBytes(f.bytes)),
        h("td", {}, f.check ? badge(`${f.condition}, ${ago(f.check.at)}`, { good: "ok", incomplete: "warn" }[f.condition] || "error")
          : f.changed_since_check ? badge("changed since its check", "warn") : h("span", { class: "muted" }, f.earlier_check ? "not checked by this version" : "not checked"),
          f.condition === "incomplete" ? h("span", { class: "small" }, ` ${lacks(f.check)}`) : null),
        h("td", {}, h("button", { "data-key": `check-${f.name}`, "aria-label": `Check ${f.name}`, "aria-disabled": off, onclick: () => act(`/api/admin/backups/${encodeURIComponent(f.name)}/verify`) }, "Check"))))))) : null,
    b.count > b.files.length ? h("p", { class: "small muted" }, `${b.count - b.files.length} older ones are not shown.`) : null,
    b.files.length ? h("p", { class: "small muted" }, "A check says what was found when it was made. A disk can damage a file later without a trace, so restoring, upgrading, pruning and exporting read the whole backup again.") : null,
    h("p", { class: "small muted" }, "These files are on the same disk as the data. Copy them to another machine: ./airagctl export-backup. Restoring and deleting are done on the machine with ./airagctl restore and prune."));
}

function statusPart(s) {
  return [
    h("div", { class: "cards" },
      h("section", { class: "card" }, h("h3", {}, "Counts"), kv(s.counts)),
      h("section", { class: "card" }, h("h3", {}, "Records"),
        kv({ "inference jobs": fmtCounts(s.inference_jobs), workers: fmtCounts(s.workers), executions: fmtCounts(s.executions), "review runs": fmtCounts(s.workflow_runs),
          sandbox: s.sandbox ? `${s.sandbox.backend} (${s.sandbox.available ? "available" : "unavailable"})` : "disabled" }))),
    h("h3", {}, "Providers"),
    h("div", { class: "table-wrap" }, h("table", { class: "grid" }, h("thead", {}, h("tr", {}, ...["Provider", "Kind", "Locality", "May receive", "State", "Requests today", "Errors", "Avg latency"].map((x) => h("th", {}, x)))),
      h("tbody", {}, ...s.providers.map((p) => h("tr", {},
        h("td", {}, p.id, p.enabled ? "" : h("span", { class: "muted" }, " (disabled)")), h("td", {}, p.kind), h("td", {}, p.locality),
        h("td", {}, ...p.approved.map((c) => badge(c))), h("td", {}, providerBadge(state.providers.find((x) => x.id === p.id) || {})),
        h("td", {}, String(p.usage_today.requests || 0)), h("td", {}, String(p.usage_today.errors || 0)),
        h("td", {}, p.avg_latency_ms ? `${p.avg_latency_ms} ms` : "—")))))),
    s.indexing.length ? h("div", {}, h("h3", {}, "Indexing"), h("ul", { class: "plain small" }, ...s.indexing.map((i) => h("li", {}, `${i.name}: `, statusBadge(i.status), ` ${fmtTime(i.last_indexed_at)}`, i.error ? h("span", { class: "error" }, ` ${i.error}`) : null)))) : null,
    h("h3", {}, "Recent errors"),
    s.recent_errors.length ? h("pre", { class: "console small" }, s.recent_errors.map((e) => `${fmtTime(e.ts)} ${e.level} ${e.logger}: ${e.msg}`).join("\n")) : h("p", { class: "muted" }, "None since the start.")];
}

function fmtCounts(o) { const e = Object.entries(o || {}); return e.length ? e.map(([k, v]) => `${k}: ${v}`).join(", ") : "none"; }

// -- workers ----------------------------------------------------------------------------------------
async function viewWorkers(body) {
  const [pools, enrollments] = await Promise.all([get("/api/workers"), get("/api/workers/enrollments")]);
  const poolIds = pools.map((p) => p.pool_id);
  body.append(h("p", { class: "muted" }, "Remote GPU/TPU notebooks connect outbound to the worker API with a single-use enrollment token. Launch notebooks manually and follow each provider's terms; nothing here keeps notebooks alive. Google forbids workers in Colab sessions that are free of charge, and no rule of Kaggle that permits them was found (read on 2026-12-29). Jobs that you carry by hand need no worker: provider \"Notebook, by hand\"."));
  if (!poolIds.length) body.append(h("p", { class: "warn-box" }, "No worker_pool providers are configured. Add one under Providers (kind worker_pool)."));
  else {
    const poolSel = select(poolIds.map((x) => ({ value: x, label: x })), poolIds[0], { "aria-label": "Pool" });
    const label = h("input", { placeholder: "label, e.g. kaggle-gpu-session", maxlength: 100, "aria-label": "Label" });
    const ttl = h("input", { type: "number", min: 1, max: 168, value: 12 });
    body.append(h("section", { class: "card" }, h("h3", {}, "Create enrollment token"),
      h("div", { class: "row wrap" }, poolSel, label, h("label", { class: "inline" }, "TTL (h) ", ttl),
        h("button", { class: "primary", onclick: async () => {
          try {
            const r = await post("/api/workers/enrollments", { pool_id: poolSel.value, label: label.value, ttl_hours: Number(ttl.value), max_uses: 1 });
            const tok = h("input", { value: r.token, readonly: true, class: "mono", "aria-label": "Token", onfocus: (e) => e.target.select() });
            await modal("Enrollment token (shown once)", h("div", {}, h("p", {}, r.note), tok,
              h("button", { onclick: async () => { try { await navigator.clipboard.writeText(r.token); toast("Copied", "ok"); } catch { tok.select(); } } }, "Copy"),
              h("p", { class: "muted small" }, `Expires ${fmtTime(r.expires_at)}. Revoke it if it is exposed.`)));
            again();
          } catch (e) { errorToast(e); }
        } }, "Create"))));
  }
  for (const p of pools) {
    body.append(h("section", { class: "card" }, h("h3", {}, `Pool ${p.pool_id}`, " ", badge(`${p.active_workers} active`, p.active_workers ? "ok" : "")),
      h("p", { class: "small muted" }, `Jobs: ${fmtCounts(p.jobs)}`),
      p.workers.length ? h("table", { class: "grid small" }, h("thead", {}, h("tr", {}, ...["Worker", "Status", "Models", "Last heartbeat", "Done/failed", ""].map((x) => h("th", {}, x)))),
        h("tbody", {}, ...p.workers.map((w) => h("tr", {}, h("td", {}, w.name || w.id), h("td", {}, statusBadge(w.status)),
          h("td", {}, w.models.map((m) => m.id).join(", ")), h("td", {}, fmtTime(w.last_heartbeat_at)), h("td", {}, `${w.jobs_completed}/${w.jobs_failed}`),
          h("td", {}, w.status === "active" ? h("button", { class: "link danger", onclick: async () => {
            if (!(await confirmDialog("Revoke worker", `Revoke ${w.name || w.id}? Its token stops working immediately.`, "Revoke", true))) return;
            try { await post(`/api/workers/${w.id}/revoke`); again(); } catch (e) { errorToast(e); }
          } }, "Revoke") : null))))) : h("p", { class: "muted small" }, "No workers have registered.")));
  }
  body.append(h("h3", {}, "Enrollment tokens"),
    h("table", { class: "grid small" }, h("thead", {}, h("tr", {}, ...["ID", "Pool", "Label", "Created", "Expires", "Uses", ""].map((x) => h("th", {}, x)))),
      h("tbody", {}, ...enrollments.map((e) => h("tr", {}, h("td", {}, h("code", {}, e.id)), h("td", {}, e.pool_id), h("td", {}, e.label), h("td", {}, fmtTime(e.created_at)),
        h("td", {}, fmtTime(e.expires_at)), h("td", {}, `${e.uses}/${e.max_uses}`),
        h("td", {}, e.revoked_at ? badge("revoked", "muted") : h("button", { class: "link danger", onclick: async () => {
          try { await post(`/api/workers/enrollments/${e.id}/revoke`); again(); } catch (ex) { errorToast(ex); }
        } }, "Revoke")))))));
}

async function viewBatch(body) {
  const jobs = await get("/api/batch/jobs");
  body.append(h("p", { class: "muted" }, "Jobs that you carry by hand: download the file, run it in a notebook that you start yourself, and import the result. Neither file contains a key. What comes back is the text of a model and is treated as such. The steps are described in docs/rc8/BATCH_WORKFLOW.md."));
  if (!jobs.length) body.append(h("p", { class: "muted" }, "No jobs. Choose a provider of the kind “notebook, by hand” in a conversation to prepare one."));
  for (const j of jobs) body.append(jobEl(j, again));
}

async function viewJobs(body) {
  const jobs = await get("/api/jobs");
  body.append(h("table", { class: "grid small" }, h("thead", {}, h("tr", {}, ...["Job", "Pool", "Model", "Class.", "Status", "Attempts", "Worker", "Output", "Created", "Error"].map((x) => h("th", {}, x)))),
    h("tbody", {}, ...jobs.map((j) => h("tr", {}, h("td", {}, h("code", {}, j.id.slice(0, 14))), h("td", {}, j.pool_id), h("td", {}, j.model || ""), h("td", {}, j.classification),
      h("td", {}, statusBadge(j.status)), h("td", {}, String(j.attempts)), h("td", {}, j.worker_id ? j.worker_id.slice(0, 14) : ""), h("td", {}, `${j.output_chars || 0} chars`),
      h("td", {}, fmtTime(j.created_at)), h("td", { class: "error" }, j.error || ""))))));
  if (!jobs.length) body.append(h("p", { class: "muted" }, "No inference jobs."));
}

async function viewAudit(body) {
  const rows = await get("/api/admin/audit?limit=300");
  body.append(h("table", { class: "grid small" }, h("thead", {}, h("tr", {}, ...["Time", "Actor", "Action", "Target", "Details"].map((x) => h("th", {}, x)))),
    h("tbody", {}, ...rows.map((r) => h("tr", {}, h("td", {}, fmtTime(r.ts)), h("td", { title: r.actor || "" }, r.actor_name || r.actor || ""), h("td", {}, r.action),
      h("td", {}, `${r.target_type || ""} ${r.target_id || ""}`), h("td", {}, h("code", { class: "clip" }, JSON.stringify(r.details))))))));
}

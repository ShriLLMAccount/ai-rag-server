// Administration: resource monitoring, providers, workers, inference jobs and the audit log.
import { del, get, post, postText, put } from "./api.js";
import { refreshProviders, state } from "./app.js";
import { CLASSIFICATIONS, badge, clear, confirmDialog, drawing, errorToast, fill, fmtBytes, fmtTime, h, modal, select, statusBadge, toast } from "./ui.js";

let timer = null;

export async function mount(view) {
  if (!state.user || !state.user.is_admin) {
    view.append(h("p", { class: "error" }, "Administrator access required."));
    return;
  }
  const sub = location.hash.split("/")[2] || "status";
  const tabs = [["status", "Status"], ["providers", "Providers"], ["workers", "Workers"], ["jobs", "Jobs"], ["batch", "Batch jobs"], ["audit", "Audit log"]];
  view.append(h("div", { class: "toolbar" }, ...tabs.map(([k, l]) => h("a", { href: `#/admin/${k}`, class: `tab-link ${sub === k ? "active" : ""}` }, l))));
  const body = h("div", { class: "page" });
  view.append(body);
  await ({ status: viewStatus, providers: viewProviders, workers: viewWorkers, jobs: viewJobs, batch: viewBatch, audit: viewAudit }[sub] || viewStatus)(body);
}

export function unmount() { if (timer) clearTimeout(timer); timer = null; }

function again() {
  unmount();
  mount(clear(document.getElementById("view"))).catch(errorToast);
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
    [w.patches, "patch", "is proposed", "are proposed", "patches"], [w.reviews, "review", "is paused", "are paused"]]
    .filter(([n]) => n).map(([n, one, is, are, many]) => `${plural(n, one, many)} ${n === 1 ? is : are}`);
  const busy = [[g.answers, "answer"], [g.runs, "coding run"], [g.commands, "command"], [g.indexing, "index", "indexes"], [g.reviews, "review"], [g.jobs, "job"]].filter(([n]) => n).map((x) => plural(...x));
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

function backupsPart(b, show) {
  // Not "disabled" while one is at work: the button would lose the focus of the keyboard.
  const act = async (path) => { if (b.running) return; try { await post(path); await show(); } catch (e) { errorToast(e); } };
  const r = b.last_result, off = b.running ? "true" : null;
  const running = b.running ? badge(b.running.what === "backup" ? "making a backup…" : "checking…", "info") : null;
  const last = !b.last || !b.last.created_at ? "No backup was made here yet."
    : `The last backup was made ${ago(b.last.created_at)} (${fmtBytes(b.last.bytes)}, ${b.last.seconds} s)${b.last.verified ? " and passed its check then." : "; it was not checked."}${b.last.there ? "" : " Its file is not here any more."}`;
  return h("section", { class: "card", id: "backups" },
    h("div", { class: "row wrap" }, h("h3", {}, "Backups"), h("span", { class: "spacer" }), running,
      h("button", { class: "primary", "data-key": "backup", "aria-disabled": off, onclick: () => act("/api/admin/backups") }, "Make a backup now")),
    h("p", {}, last),
    r && !r.ok ? h("div", { class: "warn-box" }, tidings({ last_result: r })) : null,
    r && r.ok && r.problems ? h("p", { class: "warn small" }, `${r.name}: ${plural(r.problems, "remark")}; ./airagctl verify shows them.`) : null,
    b.files.length ? h("div", { class: "table-wrap" }, h("table", { class: "grid" }, h("thead", {}, h("tr", {}, ...["Backup", "Made", "Size", "Last check", ""].map((x) => h("th", {}, x)))),
      h("tbody", {}, ...b.files.map((f) => h("tr", {}, h("td", { class: "wrap-any" }, f.name, f.kind === "backup" ? null : h("span", {}, " ", f.kind === "before-upgrade" ? badge("before an upgrade", "muted") : badge("without the files of projects", "warn"))), h("td", {}, fmtTime(f.created_at)), h("td", {}, fmtBytes(f.bytes)),
        h("td", {}, f.check ? badge(`${f.check.ok ? "good" : "damaged"}, ${ago(f.check.at)}`, f.check.ok ? "ok" : "error") : h("span", { class: "muted" }, "not recorded")),
        h("td", {}, h("button", { "data-key": `check-${f.name}`, "aria-label": `Check ${f.name}`, "aria-disabled": off, onclick: () => act(`/api/admin/backups/${encodeURIComponent(f.name)}/verify`) }, "Check"))))))) : null,
    b.count > b.files.length ? h("p", { class: "small muted" }, `${b.count - b.files.length} older ones are not shown.`) : null,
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
    h("div", { class: "table-wrap" }, h("table", { class: "grid" }, h("thead", {}, h("tr", {}, ...["Provider", "Kind", "Locality", "Approved", "Health", "Requests today", "Errors", "Avg latency"].map((x) => h("th", {}, x)))),
      h("tbody", {}, ...s.providers.map((p) => h("tr", {},
        h("td", {}, p.id, p.enabled ? "" : h("span", { class: "muted" }, " (disabled)")), h("td", {}, p.kind), h("td", {}, p.locality),
        h("td", {}, ...p.approved.map((c) => badge(c))), h("td", {}, healthBadge(p.availability)),
        h("td", {}, String(p.usage_today.requests || 0)), h("td", {}, String(p.usage_today.errors || 0)),
        h("td", {}, p.avg_latency_ms ? `${p.avg_latency_ms} ms` : "—")))))),
    s.indexing.length ? h("div", {}, h("h3", {}, "Indexing"), h("ul", { class: "plain small" }, ...s.indexing.map((i) => h("li", {}, `${i.name}: `, statusBadge(i.status), ` ${fmtTime(i.last_indexed_at)}`, i.error ? h("span", { class: "error" }, ` ${i.error}`) : null)))) : null,
    h("h3", {}, "Recent errors"),
    s.recent_errors.length ? h("pre", { class: "console small" }, s.recent_errors.map((e) => `${fmtTime(e.ts)} ${e.level} ${e.logger}: ${e.msg}`).join("\n")) : h("p", { class: "muted" }, "None since the start.")];
}

function fmtCounts(o) { const e = Object.entries(o || {}); return e.length ? e.map(([k, v]) => `${k}: ${v}`).join(", ") : "none"; }

function healthBadge(a) {
  if (!a) return badge("unknown");
  if (a.circuit_open) return badge("circuit open", "error");
  if (a.healthy === true) return badge(`healthy${a.latency_ms ? ` ${Math.round(a.latency_ms)} ms` : ""}`, "ok");
  if (a.healthy === false) return badge("unhealthy", "error");
  return badge("unknown");
}

// -- providers --------------------------------------------------------------------------------------
async function viewProviders(body) {
  const providers = await refreshProviders();
  body.append(h("p", { class: "muted" }, "A provider only receives data whose classification it is approved for. ",
    h("strong", {}, "local_only"), " can only be approved for local providers. Secrets are referenced by environment-variable name (api_key_ref), never stored here."),
  h("button", { class: "primary", onclick: () => editProvider(null) }, "Add provider"));
  for (const p of providers) {
    const a = p.availability || {};
    body.append(h("section", { class: "card" },
      h("div", { class: "row wrap" }, h("h3", {}, p.display_name), badge(p.id), badge(p.kind), badge(p.locality), healthBadge(a),
        p.enabled ? null : badge("disabled", "muted"), p.managed_by === "config" ? badge("config file", "muted") : null),
      h("p", { class: "small" }, "Approved: ", ...p.approved_classifications.map((c) => badge(c)), p.base_url ? h("span", { class: "muted" }, ` · ${p.base_url}`) : null),
      a.last_error ? h("p", { class: "error small" }, a.last_error) : null,
      keyStatus(p),
      capabilityBadges(p),
      h("p", { class: "small muted" }, `Models: ${modelList(p)}`,
        ` · today ${p.usage_today.requests || 0} requests, ${p.usage_today.errors || 0} errors`, p.pool ? ` · ${p.pool.active_workers} active worker(s)` : ""),
      h("div", { class: "row" },
        h("button", { onclick: () => diagnoseProvider(p) }, "Diagnose…"),
        h("button", { onclick: async () => { try { const r = await post(`/api/providers/${p.id}/health`); toast(`${p.id}: ${r.healthy ? "healthy" : "unhealthy"} ${r.detail || r.last_error || ""}`, r.healthy ? "ok" : "warn"); again(); } catch (e) { errorToast(e); } } }, "Check health"),
        p.managed_by !== "config" ? h("button", { onclick: () => editProvider(p) }, "Edit") : null,
        p.managed_by !== "config" ? h("button", { class: "danger", onclick: async () => {
          if (!(await confirmDialog("Delete provider", `Delete provider ${p.id}?`, "Delete", true))) return;
          try { await del(`/api/providers/${p.id}`); again(); } catch (e) { errorToast(e); }
        } }, "Delete") : null)));
  }
}

// Credentials are never shown: only whether the environment variable named by api_key_ref is set for the server process.
function keyStatus(p) {
  const ref = (p.config || {}).api_key_ref;
  if (!ref) return ["gemini", "openrouter"].includes(p.kind) || (p.locality === "cloud" && p.kind !== "batch_export" && p.kind !== "worker_pool")
    ? h("p", { class: "warn small" }, "No API key reference is configured for this cloud provider.") : null;
  return h("p", { class: "small" }, "API key: ", badge(`${ref}`, "muted"), " ",
    p.key_status === "set" ? badge("variable is set", "ok") : badge("variable is NOT set for the server process", "error"));
}

function capabilityBadges(p) {
  const r = p.capability_report;
  if (!r) return null;
  const on = (k, label) => badge(`${label}${r[k] && r[k].source === "configured" ? " (declared)" : ""}`, r[k] && r[k].supported ? "ok" : "muted");
  return h("p", { class: "small" }, "Capabilities: ", on("streaming", "streaming"), " ", on("vision", "image input"), " ", on("embeddings", "embeddings"), " ",
    on("usage_reporting", "usage"), " ", on("cancellation", "cancel"), " ",
    badge("tools / structured output: not implemented", "muted"));
}

function modelList(p) {
  const ms = (p.models || []).map((m) => {
    if (typeof m === "string") return m;
    const bits = [m.id];
    if (m.context_length) bits.push(`${m.context_length} ctx`);
    if (m.free === true) bits.push("free");
    else if (m.free === false) bits.push("PAID");
    return bits.length > 1 ? `${bits[0]} (${bits.slice(1).join(", ")})` : bits[0];
  });
  return ms.length ? ms.slice(0, 12).join(", ") + (ms.length > 12 ? ` … +${ms.length - 12}` : "") : "(none discovered)";
}

const HINTS = {
  network: "Could not reach the server. Check the base URL and port, that the server is running, any firewall, and (cloud providers) that this server's network allows the host.",
  authentication: "The key was rejected or is missing. The environment variable named in api_key_ref must be set for the AIRAG server process itself (not just your shell) and the server restarted. Gemini reports an invalid or expired key as HTTP 400.",
  model_discovery: "The server answered but did not list models in the expected format. Generation may still work: run it with the test prompt.",
  model_availability: "The model id is not in the server's list. Check spelling; for Ollama run `ollama pull <model>`. Some servers (llama.cpp) answer to any name.",
  generation: "The model did not produce text. Common causes: model not loaded or out of memory on the server, quota or rate limit (see the message and retry_after), a prompt longer than the context window, or a filtered response.",
  streaming: "The answer arrived as one piece. A reverse proxy may be buffering the stream; chat still works but tokens appear all at once.",
  usage_reporting: "The server did not report token counts; usage and quota tracking will be approximate.",
  embedding: "The embedding model failed or returned inconsistent vectors. Check the model id and that the server was started with embeddings enabled (llama.cpp: --embedding).",
};

async function diagnoseProvider(p) {
  const gen = h("input", { type: "checkbox" });
  const model = h("input", { placeholder: `model (default ${(p.config || {}).default_model || "first configured"})` });
  const emb = h("input", { placeholder: "embedding model id (optional)" });
  const out = h("div", { class: "small" });
  const run = h("button", { class: "primary", onclick: async () => {
    if (gen.checked && p.locality === "cloud" &&
        !(await confirmDialog("Send a test prompt to a cloud provider?", "This sends one tiny synthetic prompt (no user data) and may count against the provider's free quota.", "Send", false))) return;
    run.disabled = true; clear(out).append(h("p", { class: "muted" }, "Running…"));
    try {
      const r = await post(`/api/providers/${p.id}/diagnose`, { generate: gen.checked, model: model.value.trim() || null, embed_model: emb.value.trim() || null });
      const mark = { ok: badge("PASS", "ok"), fail: badge("FAIL", "error"), skipped: badge("skipped", "muted"), info: badge("info", "muted") };
      clear(out).append(
        h("table", { class: "grid small" }, h("thead", {}, h("tr", {}, ...["Stage", "Result", "Detail"].map((x) => h("th", {}, x)))),
          h("tbody", {}, ...r.steps.map((st) => h("tr", {}, h("td", {}, st.name.replace("_", " ")), h("td", {}, mark[st.status] || st.status),
            h("td", {}, st.detail || "", st.ms ? h("span", { class: "muted" }, ` (${Math.round(st.ms)} ms)`) : null,
              st.status === "fail" && HINTS[st.name] ? h("div", { class: "muted" }, "→ " + HINTS[st.name]) : null))))),
        h("p", {}, r.summary.inference_verified ? badge("inference verified: a real generation succeeded", "ok")
          : badge("inference NOT verified" + (gen.checked ? "" : " (run with the test prompt to verify)"), "error")),
        r.summary.failed.length ? h("p", { class: "error small" }, `Failed: ${r.summary.failed.join(", ")}`) : null);
    } catch (e) { clear(out).append(h("p", { class: "error" }, e.message || String(e))); }
    run.disabled = false;
  } }, "Run diagnostics");
  await modal(`Diagnose ${p.id}`, h("div", { class: "form" },
    h("p", { class: "muted small" }, "Checks network, authentication, model discovery and availability. A reachable server or a listed model is not proof that it can answer: tick the box to also send one tiny synthetic prompt and verify real generation and streaming."),
    h("label", { class: "inline" }, gen, " Also send a test prompt (and test embeddings if a model id is given)"), model, emb, run, out));
}

const QUICK = {
  "llama.cpp server on this machine": { kind: "openai_compatible", preset: "llama_cpp", locality: "local", base: "http://127.0.0.1:8080/v1", approved: ["public", "private", "sensitive", "local_only"], note: "Start llama-server on loopback (and note this app uses port 8080 by default: pick another port)." },
  "Ollama on this machine (native API)": { kind: "ollama", locality: "local", base: "http://127.0.0.1:11434", approved: ["public", "private", "sensitive", "local_only"], extra: { keep_alive: "5m" }, note: "The native API lets AIRAG set the context window; list the model's context_length below so long prompts are not silently truncated." },
  "Ollama on a private-network machine": { kind: "ollama", locality: "private_remote", base: "http://inference-box.example.invalid:11434", approved: ["public", "private"], note: "Use a private address or name you control. local_only data is never sent to it." },
  "Google AI Studio (Gemini, native API)": { kind: "gemini", locality: "cloud", base: "", approved: ["public"], key: "AIRAG_GEMINI_API_KEY", note: "Free-tier terms may allow use of prompts to improve products: keep this at public data unless you have read the current terms for your plan. Model ids and quotas change: list the model you want below, then run Diagnose." },
  "OpenRouter (free models only)": { kind: "openai_compatible", preset: "openrouter", locality: "cloud", base: "https://openrouter.ai/api/v1", approved: ["public"], key: "AIRAG_OPENROUTER_API_KEY", extra: { free_only: true }, note: "free_only refuses any model not known to be free before sending a request. Free availability changes; the data policy depends on the upstream model." },
  "Notebook: manual batch export": { kind: "batch_export", locality: "cloud", base: "", approved: ["public"], extra: { export_ttl_hours: 24 }, note: "No network connection to a notebook: you carry a job file by hand (see docs/rc3/BATCH_WORKFLOW.md). Approve only data you accept leaving this machine." },
};

async function editProvider(p) {
  const id = h("input", { value: p ? p.id : "", disabled: !!p, pattern: "[a-z0-9_-]+", maxlength: 64 });
  const name = h("input", { value: p ? p.display_name : "" });
  const kind = select(["openai_compatible", "gemini", "ollama", "batch_export", "worker_pool", "simulated"].map((k) => ({ value: k, label: k })), p ? p.kind : "openai_compatible");
  const preset = select([{ value: "", label: "(none)" }, ...["llama_cpp", "ollama", "vllm", "openrouter", "gemini", "openai"].map((k) => ({ value: k, label: k }))], (p && p.config.preset) || "");
  const locality = select(["local", "private_remote", "cloud"].map((k) => ({ value: k, label: k })), p ? p.locality : "cloud");
  const baseUrl = h("input", { value: p ? p.base_url : "", placeholder: "https://api.example.invalid/v1" });
  const keyRef = h("input", { value: (p && p.config.api_key_ref) || "", placeholder: "AIRAG_KEY_EXAMPLE (environment variable name)" });
  const models = h("input", { value: p ? (p.config.models || []).map((m) => (typeof m === "string" ? m : m.id)).join(", ") : "", placeholder: "model-a, model-b" });
  const enabled = h("input", { type: "checkbox", checked: p ? p.enabled : true });
  const approved = CLASSIFICATIONS.map((c) => [c, h("input", { type: "checkbox", checked: p ? p.approved_classifications.includes(c) : c === "public" })]);
  const extra = h("textarea", { rows: 4, class: "mono", value: JSON.stringify(Object.fromEntries(Object.entries(p ? p.config : {}).filter(([k]) => !["api_key_ref", "models", "preset"].includes(k))), null, 2) });
  // models keep their per-model settings (context_length, vision, ...) when only names are edited
  const existingModels = Object.fromEntries(((p && p.config.models) || []).map((m) => (typeof m === "string" ? [m, { id: m }] : [m.id, m])));
  const note = h("p", { class: "muted small" });
  const quick = select([{ value: "", label: "(choose a starting point)" }, ...Object.keys(QUICK).map((k) => ({ value: k, label: k }))], "");
  quick.addEventListener("change", () => {
    const q = QUICK[quick.value];
    if (!q) return;
    kind.value = q.kind; preset.value = q.preset || ""; locality.value = q.locality; baseUrl.value = q.base || "";
    keyRef.value = q.key || ""; for (const [c, cb] of approved) cb.checked = q.approved.includes(c);
    extra.value = JSON.stringify(q.extra || {}, null, 2); note.textContent = q.note || "";
    if (!id.value && !p) id.value = quick.value.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40);
    if (!name.value) name.value = quick.value;
  });
  const r = await modal(p ? `Edit ${p.id}` : "Add provider", h("div", { class: "form" },
    p ? null : h("label", {}, "Starting point", quick), note,
    h("label", {}, "ID", id), h("label", {}, "Display name", name), h("label", {}, "Kind", kind), h("label", {}, "Preset (openai_compatible)", preset),
    h("label", {}, "Locality", locality), h("label", {}, "Base URL", baseUrl), h("label", {}, "API key environment variable", keyRef),
    h("label", {}, "Models (comma separated)", models),
    h("p", { class: "muted small" }, "Per-model settings (context_length, max_output_tokens, vision) go in the JSON below as a models list, e.g. {\"models\": [{\"id\": \"name\", \"context_length\": 8192}]}; for Ollama set context_length so the context window is sent."),
    h("fieldset", {}, h("legend", {}, "Approved classifications"), ...approved.map(([c, cb]) => h("label", { class: "inline" }, cb, ` ${c}`))),
    h("label", { class: "inline" }, enabled, " Enabled"),
    h("label", {}, "Other settings (JSON)", extra),
    h("p", { class: "muted small" }, "Cloud providers must use https. Approving private or sensitive data for a cloud provider sends that data to a third party.")),
  [{ label: "Save", value: "ok", class: "primary" }]);
  if (r !== "ok") return;
  let cfg;
  try { cfg = JSON.parse(extra.value || "{}"); } catch (e) { toast(`Invalid JSON: ${e.message}`, "error"); return; }
  if (keyRef.value.trim()) cfg.api_key_ref = keyRef.value.trim();
  if (preset.value) cfg.preset = preset.value;
  const ms = models.value.split(",").map((x) => x.trim()).filter(Boolean);
  if (ms.length) cfg.models = ms.map((m) => existingModels[m] || m);
  const appr = approved.filter(([, cb]) => cb.checked).map(([c]) => c);
  if (appr.some((c) => c !== "public") && locality.value === "cloud" &&
      !(await confirmDialog("Approve non-public data for a cloud provider?", `You are approving ${appr.join(", ")} data for a cloud provider. That data will leave this server.`, "I understand", true))) return;
  const pid = p ? p.id : id.value.trim();
  try {
    await put(`/api/providers/${pid}`, { id: pid, kind: kind.value, display_name: name.value || pid, locality: locality.value, base_url: baseUrl.value.trim(),
      approved_classifications: appr, enabled: enabled.checked, priority: p ? p.priority : 100, config: cfg });
    toast("Provider saved", "ok");
    again();
  } catch (e) { errorToast(e); }
}

// -- workers ----------------------------------------------------------------------------------------
async function viewWorkers(body) {
  const [pools, enrollments] = await Promise.all([get("/api/workers"), get("/api/workers/enrollments")]);
  const poolIds = pools.map((p) => p.pool_id);
  body.append(h("p", { class: "muted" }, "Remote GPU/TPU notebooks connect outbound to the worker API with a single-use enrollment token. Launch notebooks manually and follow each provider's terms; nothing here keeps notebooks alive."));
  if (!poolIds.length) body.append(h("p", { class: "warn-box" }, "No worker_pool providers are configured. Add one under Providers (kind worker_pool)."));
  else {
    const poolSel = select(poolIds.map((x) => ({ value: x, label: x })), poolIds[0]);
    const label = h("input", { placeholder: "label, e.g. kaggle-gpu-session", maxlength: 100 });
    const ttl = h("input", { type: "number", min: 1, max: 168, value: 12 });
    body.append(h("section", { class: "card" }, h("h3", {}, "Create enrollment token"),
      h("div", { class: "row wrap" }, poolSel, label, h("label", { class: "inline" }, "TTL (h) ", ttl),
        h("button", { class: "primary", onclick: async () => {
          try {
            const r = await post("/api/workers/enrollments", { pool_id: poolSel.value, label: label.value, ttl_hours: Number(ttl.value), max_uses: 1 });
            const tok = h("input", { value: r.token, readonly: true, class: "mono", onfocus: (e) => e.target.select() });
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
  body.append(h("p", { class: "muted" }, "Manually carried batch jobs: download the job file, run it in a notebook you start yourself (airag_batch.py), then import the result file. No credentials are in either file; imported text is untrusted model output. See docs/rc3/BATCH_WORKFLOW.md."));
  if (!jobs.length) body.append(h("p", { class: "muted" }, "No batch jobs. Chat with a provider of kind batch_export to prepare one."));
  for (const j of jobs) {
    const file = h("input", { type: "file", accept: ".json,application/json" });
    body.append(h("section", { class: "card" },
      h("div", { class: "row wrap" }, h("code", {}, j.id), statusBadge(j.status), badge(j.classification), badge(j.provider_id), badge(j.model)),
      h("p", { class: "small muted" }, `created ${fmtTime(j.created_at)} · expires ${fmtTime(j.expires_at)}`, j.imported_at ? ` · imported ${fmtTime(j.imported_at)} (${j.result_chars} chars)` : ""),
      j.status === "exported" ? h("div", { class: "row wrap" },
        h("a", { class: "button", href: `/api/batch/jobs/${j.id}/file`, download: `${j.id}.job.json` }, "Download job file"), file,
        h("button", { class: "primary", onclick: async () => {
          if (!file.files[0]) { toast("Choose the result file first", "warn"); return; }
          try {
            const d = await postText(`/api/batch/jobs/${j.id}/result`, await file.files[0].text());
            toast(`Imported ${d.chars} characters into the conversation`, "ok"); again();
          } catch (e) { errorToast(e); }
        } }, "Import result")) : null));
  }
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
    h("tbody", {}, ...rows.map((r) => h("tr", {}, h("td", {}, fmtTime(r.ts)), h("td", {}, r.actor || ""), h("td", {}, r.action),
      h("td", {}, `${r.target_type || ""} ${r.target_id || ""}`), h("td", {}, h("code", { class: "clip" }, JSON.stringify(r.details))))))));
}

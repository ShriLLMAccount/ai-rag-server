// Administration: resource monitoring, providers, workers, inference jobs and the audit log.
import { del, get, post, put } from "./api.js";
import { refreshProviders, state } from "./app.js";
import { CLASSIFICATIONS, badge, clear, confirmDialog, errorToast, fmtBytes, fmtTime, h, modal, select, statusBadge, toast } from "./ui.js";

let timer = null;

export async function mount(view) {
  if (!state.user || !state.user.is_admin) {
    view.append(h("p", { class: "error" }, "Administrator access required."));
    return;
  }
  const sub = location.hash.split("/")[2] || "status";
  const tabs = [["status", "Status"], ["providers", "Providers"], ["workers", "Workers"], ["jobs", "Jobs"], ["audit", "Audit log"]];
  view.append(h("div", { class: "toolbar" }, ...tabs.map(([k, l]) => h("a", { href: `#/admin/${k}`, class: `tab-link ${sub === k ? "active" : ""}` }, l))));
  const body = h("div", { class: "page" });
  view.append(body);
  await ({ status: viewStatus, providers: viewProviders, workers: viewWorkers, jobs: viewJobs, audit: viewAudit }[sub] || viewStatus)(body);
}

export function unmount() { if (timer) clearTimeout(timer); timer = null; }

function again() {
  unmount();
  mount(clear(document.getElementById("view"))).catch(errorToast);
}

const kb = (x) => (x === undefined || x === null ? "?" : fmtBytes(x * 1024));

function kv(obj) {
  return h("dl", { class: "kv" }, ...Object.entries(obj || {}).flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, String(v))]));
}

async function viewStatus(body) {
  const s = await get("/api/admin/status");
  const sys = s.system || {};
  const memUsedPct = sys.memtotal_kb ? Math.round(100 * (1 - sys.memavailable_kb / sys.memtotal_kb)) : null;
  body.append(
    h("div", { class: "cards" },
      h("section", { class: "card" }, h("h3", {}, "Application"),
        kv({ version: s.version, schema: s.schema_version, uptime: `${Math.round((s.process.uptime_s || 0) / 60)} min`,
          "process RSS": kb(s.process.vmrss_kb), "peak RSS": kb(s.process.vmhwm_kb), "active generations": s.active_generations })),
      h("section", { class: "card" }, h("h3", {}, "Host"),
        kv({ cpus: sys.cpus, load: (sys.loadavg || []).join(" / "), memory: `${kb(sys.memtotal_kb - sys.memavailable_kb)} used of ${kb(sys.memtotal_kb)}${memUsedPct !== null ? ` (${memUsedPct}%)` : ""}`,
          swap: `${kb((sys.swaptotal_kb || 0) - (sys.swapfree_kb || 0))} of ${kb(sys.swaptotal_kb)}` })),
      h("section", { class: "card" }, h("h3", {}, "Storage"),
        kv({ disk: `${fmtBytes(s.storage.disk_used)} used, ${fmtBytes(s.storage.disk_free)} free`, database: fmtBytes(s.storage.database_bytes),
          uploads: fmtBytes(s.storage.uploads_bytes), workspaces: fmtBytes(s.storage.workspaces_bytes), backups: fmtBytes(s.storage.backups_bytes),
          logs: fmtBytes(s.storage.logs_bytes) })),
      h("section", { class: "card" }, h("h3", {}, "Counts"), kv(s.counts)),
      h("section", { class: "card" }, h("h3", {}, "Activity"),
        kv({ "inference jobs": fmtCounts(s.inference_jobs), workers: fmtCounts(s.workers), executions: fmtCounts(s.executions), "review runs": fmtCounts(s.workflow_runs),
          sandbox: s.sandbox ? `${s.sandbox.backend} (${s.sandbox.available ? "available" : "unavailable"})` : "disabled" }))),
    h("h3", {}, "Providers"),
    h("table", { class: "grid" }, h("thead", {}, h("tr", {}, ...["Provider", "Kind", "Locality", "Approved", "Health", "Requests today", "Errors", "Avg latency"].map((x) => h("th", {}, x)))),
      h("tbody", {}, ...s.providers.map((p) => h("tr", {},
        h("td", {}, p.id, p.enabled ? "" : h("span", { class: "muted" }, " (disabled)")), h("td", {}, p.kind), h("td", {}, p.locality),
        h("td", {}, ...p.approved.map((c) => badge(c))), h("td", {}, healthBadge(p.availability)),
        h("td", {}, String(p.usage_today.requests || 0)), h("td", {}, String(p.usage_today.errors || 0)),
        h("td", {}, p.avg_latency_ms ? `${p.avg_latency_ms} ms` : "—"))))),
    s.indexing.length ? h("div", {}, h("h3", {}, "Indexing"), h("ul", { class: "plain small" }, ...s.indexing.map((i) => h("li", {}, `${i.name}: `, statusBadge(i.status), ` ${fmtTime(i.last_indexed_at)}`, i.error ? h("span", { class: "error" }, ` ${i.error}`) : null)))) : null,
    h("h3", {}, "Recent errors"),
    s.recent_errors.length ? h("pre", { class: "console small" }, s.recent_errors.map((e) => `${fmtTime(e.ts)} ${e.level} ${e.logger}: ${e.msg}`).join("\n")) : h("p", { class: "muted" }, "None."));
  timer = setTimeout(() => { if (location.hash.startsWith("#/admin") && !location.hash.match(/#\/admin\/(?!status)/)) again(); }, 15000);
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
      h("p", { class: "small muted" }, `Models: ${(p.models || []).map((m) => m.id || m).join(", ") || "(none discovered)"}`,
        ` · today ${p.usage_today.requests || 0} requests, ${p.usage_today.errors || 0} errors`, p.pool ? ` · ${p.pool.active_workers} active worker(s)` : ""),
      h("div", { class: "row" },
        h("button", { onclick: async () => { try { const r = await post(`/api/providers/${p.id}/health`); toast(`${p.id}: ${r.healthy ? "healthy" : "unhealthy"} ${r.detail || r.last_error || ""}`, r.healthy ? "ok" : "warn"); again(); } catch (e) { errorToast(e); } } }, "Check health"),
        p.managed_by !== "config" ? h("button", { onclick: () => editProvider(p) }, "Edit") : null,
        p.managed_by !== "config" ? h("button", { class: "danger", onclick: async () => {
          if (!(await confirmDialog("Delete provider", `Delete provider ${p.id}?`, "Delete", true))) return;
          try { await del(`/api/providers/${p.id}`); again(); } catch (e) { errorToast(e); }
        } }, "Delete") : null)));
  }
}

async function editProvider(p) {
  const id = h("input", { value: p ? p.id : "", disabled: !!p, pattern: "[a-z0-9_-]+", maxlength: 64 });
  const name = h("input", { value: p ? p.display_name : "" });
  const kind = select(["openai_compatible", "worker_pool", "simulated"].map((k) => ({ value: k, label: k })), p ? p.kind : "openai_compatible");
  const preset = select([{ value: "", label: "(none)" }, ...["llama_cpp", "ollama", "vllm", "openrouter", "gemini", "openai"].map((k) => ({ value: k, label: k }))], (p && p.config.preset) || "");
  const locality = select(["local", "private_remote", "cloud"].map((k) => ({ value: k, label: k })), p ? p.locality : "cloud");
  const baseUrl = h("input", { value: p ? p.base_url : "", placeholder: "https://api.example.invalid/v1" });
  const keyRef = h("input", { value: (p && p.config.api_key_ref) || "", placeholder: "AIRAG_KEY_EXAMPLE (environment variable name)" });
  const models = h("input", { value: p ? (p.config.models || []).map((m) => (typeof m === "string" ? m : m.id)).join(", ") : "", placeholder: "model-a, model-b" });
  const enabled = h("input", { type: "checkbox", checked: p ? p.enabled : true });
  const approved = CLASSIFICATIONS.map((c) => [c, h("input", { type: "checkbox", checked: p ? p.approved_classifications.includes(c) : c === "public" })]);
  const extra = h("textarea", { rows: 4, class: "mono", value: JSON.stringify(Object.fromEntries(Object.entries(p ? p.config : {}).filter(([k]) => !["api_key_ref", "models", "preset"].includes(k))), null, 2) });
  const r = await modal(p ? `Edit ${p.id}` : "Add provider", h("div", { class: "form" },
    h("label", {}, "ID", id), h("label", {}, "Display name", name), h("label", {}, "Kind", kind), h("label", {}, "Preset (openai_compatible)", preset),
    h("label", {}, "Locality", locality), h("label", {}, "Base URL", baseUrl), h("label", {}, "API key environment variable", keyRef),
    h("label", {}, "Models (comma separated)", models),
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
  if (ms.length) cfg.models = ms;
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

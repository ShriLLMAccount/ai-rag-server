// Which provider would be asked, and why not the others; what was sent; what is known about limits. And the settings of a project.
import { get, patch, post } from "./api.js";
import { refreshProjects, refreshProviders, state } from "./app.js";
import { modelPicker } from "./models.js";
import { CLASSIFICATIONS, badge, confirmDialog, errorToast, fill, fmtTime, h, modal, select, toast } from "./ui.js";

const table = (head, rows) => h("div", { class: "table-wrap" }, h("table", { class: "grid small" }, h("thead", {}, h("tr", {}, ...head.map((x) => h("th", {}, x)))), h("tbody", {}, ...rows)));
const CODES = { auth: "key refused", rate_limited: "asked to wait", timeout: "no answer in time", unavailable: "not reachable", policy: "refused by a rule, or quota used up", bad_request: "request not accepted",
  context_length: "text too long", capacity: "busy", internal: "error at the provider" };
const usd = (v) => (v === null || v === undefined ? "?" : `$${v > 0 && v < 0.01 ? v.toFixed(6) : v.toFixed(2)}`);
const PER = { daily: "a day", weekly: "a week", monthly: "a month" };

/** One limit in words, always with who says it. */
export function limitWords(l) {
  const n = (v) => (l.what === "usd" ? usd(v) : `${v.toLocaleString()} ${l.what}`), known = (v) => v !== null && v !== undefined;
  const amount = known(l.limit) ? known(l.remaining) ? `${n(l.remaining)} of ${n(l.limit)} left` : `at most ${n(l.limit)}` : known(l.remaining) ? `${n(l.remaining)} left` : "no limit set for this key";
  const per = l.per ? ` ${PER[l.per] || `(${l.per})`}` : l.resets_at ? `, counted anew at ${fmtTime(l.resets_at)}` : "";
  return `${amount}${per}`;
}
function limits(list) {
  if (!list.length) return h("span", { class: "muted" }, "unknown");
  return h("ul", { class: "plain" }, ...list.map((l) => h("li", {}, limitWords(l), l.model ? ` for ${l.model}` : "", " ", h("span", { class: "muted" }, l.source === "you" ? "(set by you, counted here)" : `(said by the provider, ${fmtTime(l.seen_at)})`))));
}
const window_ = (p) => (p.window ? h("span", {}, p.window.toLocaleString(), " ", h("span", { class: "muted" }, { you: "set by you", provider: "stated by the provider", assumed: "assumed" }[p.window_source])) : "");

function order(r) {
  const part = r.providers.filter((p) => p.role !== "none"), rest = r.providers.filter((p) => p.role === "none");
  const place = (p) => (p.place === null ? badge("not asked", "warn") : p.place === 0 ? badge("asked first", "ok") : badge("if that fails", "info"));
  const cells = (p) => [h("td", {}, h("strong", {}, p.display_name), " ", h("span", { class: "muted" }, { local: "this computer", private_remote: "another computer of yours", cloud: "outside your network" }[p.locality])),
    h("td", { class: "wrap-any" }, p.model || h("span", { class: "muted" }, "no model chosen")), h("td", {}, window_(p))];
  return h("div", {}, h("p", { class: "small muted" }, { project: "This is what the settings of the project say.", last: "No provider is set for this, so a new conversation begins with the one used last.",
    first: "No provider is set for this and none was used before, so a new conversation begins with one that cannot cost money.", asked: "" }[r.from]),
  part.length ? table(["Place", "Provider", "Model", "Context (tokens)", "Why not", "Limits"], part.map((p) => h("tr", {}, h("td", {}, place(p)), ...cells(p), h("td", {}, p.reason || (p.limited_for_s ? `it asked to wait ${p.limited_for_s} s` : "")), h("td", {}, limits(p.limits)))))
    : h("p", {}, "No provider would be asked. Choose one in the conversation or in the settings of the project."),
  rest.length ? h("details", {}, h("summary", { class: "small" }, `${rest.length} other provider${rest.length > 1 ? "s are" : " is"} set up and would not be asked, because nobody named ${rest.length > 1 ? "them" : "it"}`),
    table(["Provider", "Model", "Context (tokens)", "Could it be named?"], rest.map((p) => h("tr", {}, ...cells(p), h("td", {}, p.reason ? `no: ${p.reason}` : "yes"))))) : "",
  h("details", {}, h("summary", { class: "small" }, "When another provider steps in, and when it does not"), h("ul", { class: "small" },
    h("li", {}, "Only providers that are named as a fallback, in the conversation or in the project, and each is checked for the data, the costs and the connection again directly before a request."),
    h("li", {}, "Only if the one before has failed before any word of the answer arrived. If a part of the answer is there, or nobody knows whether the provider has worked on the request, nothing is asked again by itself."),
    h("li", {}, "A provider that may cost money never replaces one that you allowed only for free, and one that may not receive the data is never asked."),
    h("li", {}, "If a text is too long for a model, the shorter version is shown with what was left out. No other model is taken for that."))));
}

function explain() {
  const project = select([{ value: "", label: "no project" }, ...state.projects.map((p) => ({ value: p.id, label: p.name }))], sessionStorage.getItem("code.project") || "", { "aria-label": "Project" });
  const use = select([{ value: "chat", label: "a conversation" }, { value: "code", label: "work on code" }], "chat", { "aria-label": "Used for" });
  const cls = select(CLASSIFICATIONS.map((c) => ({ value: c, label: c.replace("_", " ") })), "private", { "aria-label": "Class of the data" });
  const out = h("div", { "aria-live": "polite" });
  const draw = async () => {
    try { fill(out, order(await get(`/api/routing?${new URLSearchParams({ classification: cls.value, project_id: project.value, use: use.value })}`))); } catch (e) { errorToast(e); }
  };
  for (const s of [project, use, cls]) s.addEventListener("change", draw);
  draw();
  return h("section", { class: "card", id: "routing" }, h("h3", {}, "Who would be asked"), h("p", { class: "muted small" }, "Worked out now with the same checks as for a real request. Nothing is sent."),
    h("div", { class: "form-grid" }, h("label", {}, "Project", project), h("label", {}, "For", use), h("label", {}, "Data is", cls)), out);
}

export async function viewUsage(body, again) {
  const [u] = await Promise.all([get("/api/usage?days=14"), refreshProjects(), refreshProviders()]);
  const name = (id) => (u.providers.find((p) => p.id === id) || { display_name: id }).display_name, tokens = (r) => (r.prompt_tokens || r.completion_tokens ? `${r.prompt_tokens.toLocaleString()} + ${r.completion_tokens.toLocaleString()}` : "–");
  const ask = (p) => h("button", { class: "link", title: "Sends only the key, and costs nothing", onclick: async (ev) => {
    ev.currentTarget.disabled = true;
    try { await post(`/api/providers/${p.id}/limits`); await again(); } catch (e) { errorToast(e); await again(); }
  } }, "Ask the provider now");
  body.append(explain(), h("section", { class: "card", id: "limits" }, h("h3", {}, "Limits"),
    h("p", { class: "muted small" }, "What a provider has said itself, and what you have set. AIRAG knows no other limits: what is not written here is unknown, not unlimited. What a provider said is forgotten when its count begins anew, and after a restart."),
    table(["Provider", "Sent today", "Tokens in + out", "Limits", ""], u.providers.map((p) => h("tr", {}, h("td", {}, p.display_name, p.enabled ? "" : h("span", { class: "muted" }, " (disabled)")),
      h("td", {}, `${p.today.requests}${p.today.errors ? `, ${p.today.errors} failed` : ""}`), h("td", {}, tokens(p.today)), h("td", {}, p.kind === "simulated" ? "none: no model is involved" : limits(p.limits)), h("td", {}, p.can_ask ? ask(p) : ""))))),
  h("section", { class: "card" }, h("h3", {}, "The last 14 days"), h("p", { class: "muted small" }, "Counted by AIRAG, days begin at 00:00 UTC. Other programs that use the same account are not in it. Tokens are what the provider reported; ",
    "– means that it reported none. What it cost stands under ", h("a", { href: "#/admin/costs" }, "Costs and connections"), "."),
  u.days.length ? table(["Day", "Provider", "Requests", "Failed", "Tokens in + out"], u.days.map((r) => h("tr", {}, h("td", {}, r.day), h("td", {}, name(r.provider_id)), h("td", {}, r.requests), h("td", {}, r.errors || ""), h("td", {}, tokens(r)))))
    : h("p", {}, "Nothing was sent.")),
  h("section", { class: "card" }, h("h3", {}, "What failed"), h("p", { class: "muted small" }, "The kind of failure and the time, never what was asked or what the provider wrote."),
    u.failures.length ? table(["When", "Provider", "Model", "What happened", ""], u.failures.map((f) => h("tr", {}, h("td", {}, fmtTime(f.at)), h("td", {}, name(f.provider_id)), h("td", { class: "wrap-any" }, f.model), h("td", {}, CODES[f.code] || f.code.toLowerCase()),
      h("td", { class: "muted" }, f.maybe_processed ? "the provider may have worked on it, so nothing was asked again by itself" : "")))) : h("p", {}, "No failure is noted.")));
}

/** The words of a command as one line that a shell would split in the same way. */
export const commandText = (words) => (words || []).map((x) => (!x || /[^\w@%+=:,./-]/.test(x) ? `'${x.replaceAll("'", `'"'"'`)}'` : x)).join(" ");

/** Everything about a project that is not a file: name, class, who is asked, test command. */
export async function projectSettings(pid) {
  await refreshProviders();
  let p;
  try { p = await get(`/api/projects/${pid}`); } catch (e) { errorToast(e); return false; }
  const s = p.settings;
  const name = h("input", { value: p.name, maxlength: 120 }), about = h("textarea", { rows: 2, maxlength: 2000, value: p.description || "" });
  const cls = select(CLASSIFICATIONS.map((c) => ({ value: c, label: c.replace("_", " ") })), p.classification);
  const command = h("input", { value: commandText(s.test_command), placeholder: "python -m pytest -v" });
  const hidden = h("textarea", { rows: 2, value: (s.index_excludes || []).join("\n"), placeholder: "One path or pattern per line, for example data/**" });
  const others = (chosen, first) => {
    const box = h("div");
    const draw = () => {
      const kept = box.childElementCount ? [...box.querySelectorAll("input:checked")].map((i) => i.value) : chosen;
      fill(box, ...state.providers.filter((x) => x.enabled && x.id !== (first() || {}).provider_id).map((x) => {
        const ok = x.approved_classifications.includes(cls.value);
        return h("label", { class: "inline" }, h("input", { type: "checkbox", value: x.id, checked: ok && kept.includes(x.id), disabled: !ok }), ` ${x.display_name}${ok ? "" : ` (not approved for ${cls.value.replace("_", " ")})`}`);
      }));
    };
    return { box, draw, get: () => [...box.querySelectorAll("input:checked")].map((i) => i.value) };
  };
  const choice = (value, empty) => {
    const el = h("div"); let picker, rest;
    const draw = () => {
      picker = modelPicker(cls.value, picker ? picker.get() || {} : value, { empty });
      rest = others(rest ? rest.get() : value.fallbacks || [], () => picker.get());
      const more = h("details", { open: !!(value.fallbacks || []).length }, h("summary", { class: "small" }, "If it fails before it answers, ask"), rest.box);
      const show = () => { more.hidden = !picker.get(); rest.draw(); };
      picker.el.addEventListener("change", show);
      show();
      fill(el, picker.el, more);
    };
    draw();
    return { el, draw, get: () => (picker.get() ? { ...picker.get(), fallbacks: rest.get() } : null) };
  };
  const chat = choice({ provider_id: s.default_provider, model: s.default_model, fallbacks: s.fallbacks }, "the one used last");
  const code = choice(s.for_code || {}, "the same as for conversations");
  cls.addEventListener("change", () => { chat.draw(); code.draw(); });
  const save = async () => {
    const lower = CLASSIFICATIONS.indexOf(cls.value) < CLASSIFICATIONS.indexOf(p.classification);
    if (lower && !(await confirmDialog(`Make this project ${cls.value.replace("_", " ")}?`, `Providers that are approved for ${cls.value.replace("_", " ")} data may then receive its files and documents, also those that could not until now. Conversations keep their own class.`, "Yes, change it"))) return false;
    const c = chat.get();
    try {
      await patch(`/api/projects/${pid}`, { name: name.value, description: about.value, classification: cls.value, settings: {
        default_provider: c ? c.provider_id : "", default_model: c ? c.model || "" : "", fallbacks: c ? c.fallbacks : [], for_code: code.get(),
        test_command: command.value, index_excludes: hidden.value.split("\n").map((x) => x.trim()).filter(Boolean) } });
      await refreshProjects();
      toast("Saved. It applies to new conversations; those that exist keep their provider.", "ok");
      return true;
    } catch (e) { errorToast(e); return false; }
  };
  return (await modal("Project settings", h("div", { class: "project-settings" }, h("label", {}, "Name", name), h("label", {}, "Description", about), h("label", {}, "Its files and documents are", cls),
    h("h4", {}, "New conversations begin with"), chat.el, h("h4", {}, "Work on code begins with"), code.el,
    h("label", {}, "Usual test command (suggested in the agent form; it runs only after you approve it)", command), h("label", {}, "Leave out of the search index", hidden)),
  [{ label: "Save", class: "primary", value: true, run: save }])) === true;
}

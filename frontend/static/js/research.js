// Excerpts from web pages as sources of an answer: entered by hand, or found by a search service after a person has approved the exact question.
import { del, get, patch, post, put } from "./api.js";
import { dated, webOrigin } from "./evidence.js";
import { badge, clear, confirmDialog, errorToast, fill, fmtTime, h, modal, select, toast } from "./ui.js";

const DONE = { sent: ["on its way", "info"], failed: ["not carried out", "warn"], unknown: ["not known whether it was carried out", "warn"] };
const link = (x) => h("a", { href: x.url, target: "_blank", rel: "noopener noreferrer" }, x.title || x.url);

/** The dialog of one conversation. ``chat``: the view that gets the chosen excerpts. */
export async function openResearch(chat) {
  const c = chat.conv, base = `/api/conversations/${c.id}/research`;
  let r;
  try { r = await get(base); } catch (e) { errorToast(e); return; }
  const kept = h("section", {}), search = h("section", {});
  const load = async () => { r = await get(base); drawKept(); drawSearch(); };
  const chosen = (x) => chat.pendingAttachments.some((a) => a.web && a.id === x.id);
  const take = (list) => { for (const x of list) if (!chosen(x) && !chat.webExcerpt(x)) return; };

  function drawKept() {
    kept.hidden = !r.excerpts.length;
    fill(kept, h("h3", {}, "Excerpts of this conversation"),
      h("p", { class: "small muted" }, "The marked ones go along with your next question. The model gets the text below, not the page."),
      ...r.excerpts.map((x) => h("div", { class: "source excerpt" },
        h("label", { class: "inline" }, h("input", { type: "checkbox", checked: chosen(x), onchange: (e) => { if (chat.webExcerpt(x, e.target.checked) === false) e.target.checked = false; } }), h("span", { class: "sr-only" }, `Use ${x.title} for the next question`)), " ",
        link(x), " ", h("button", { class: "link", "aria-label": `Delete the excerpt ${x.title}`, onclick: async () => {
          if (!(await confirmDialog("Delete this excerpt?", "Answers that were given it keep their copy.", "Delete", true))) return;
          try { await del(`${base}/excerpts/${x.id}`); chat.webExcerpt(x, false); await load(); } catch (e) { errorToast(e); }
        } }, "Delete"),
        h("div", { class: "muted small wrap-any" }, webOrigin(x)), h("details", {}, h("summary", { class: "small" }, "Text"), h("pre", { class: "snippet" }, x.text)))));
  }

  function results(q) {
    const boxes = q.results.map((x, i) => [i, h("input", { type: "checkbox" }), x]);
    return h("div", { class: "results" },
      boxes.map(([, box, x]) => h("div", { class: "source" }, h("label", { class: "inline" }, box, h("span", { class: "sr-only" }, `Choose ${x.title}`)), " ", link(x),
        h("div", { class: "muted small wrap-any" }, x.url, x.published ? ` · dated ${dated(x)}` : ""), h("p", { class: "small excerpt-text" }, x.text))),
      h("button", { class: "primary", onclick: async (e) => {
        const picks = boxes.filter(([, box]) => box.checked).map(([i]) => i);
        if (!picks.length) { toast("Mark the results that the model may see.", "warn"); return; }
        e.currentTarget.disabled = true;
        try { take(await post(`${base}/excerpts`, { query_id: q.id, picks })); await load(); kept.scrollIntoView({ block: "nearest" }); } catch (err) { errorToast(err); }
      } }, "Use the marked ones for the next question"));
  }

  function past(q, open) {
    const [words, kind] = DONE[q.status] || [`${q.results.length} result${q.results.length === 1 ? "" : "s"}`, "ok"];
    return h("details", { open, class: "past" }, h("summary", {}, `“${q.query}” `, badge(words, kind), h("span", { class: "muted small" }, ` ${q.service_name}, ${fmtTime(q.asked_at)}`)),
      q.error ? h("p", { class: "warn-box small wrap-any" }, q.error) : null,
      q.status === "done" && !q.results.length ? h("p", { class: "small muted" }, "Nothing was found.") : null, q.results.length ? results(q) : null);
  }

  function drawSearch(newest = null) {
    const usable = r.services.filter((s) => !s.why_not), said = search.querySelector("textarea");
    const head = h("h3", {}, "Ask a search service");
    if (!r.services.length) {
      fill(search, head, h("p", { class: "small muted" }, "None is set up, so nothing can be asked. An administrator can add one under Admin, Providers. Excerpts that you enter yourself need none."));
      return;
    }
    const allowed = h("input", { type: "checkbox", checked: r.on, onchange: async () => {
      try { c.settings = (await patch(`/api/conversations/${c.id}`, { settings: { web_research: allowed.checked } })).settings; await load(); } catch (e) { allowed.checked = !allowed.checked; errorToast(e); }
    } });
    const query = h("textarea", { rows: 2, maxlength: 400, "aria-label": "Question for the search service", placeholder: "What the search service is asked, word for word" });
    query.value = said ? said.value : "";
    const which = select(r.services.map((s) => ({ value: s.id, label: `${s.display_name}${s.why_not ? " (not at present)" : ""}`, disabled: Boolean(s.why_not) })), (usable[0] || {}).id || "", { "aria-label": "Search service" });
    const count = select([3, 5, 10].map((n) => ({ value: String(n), label: `${n} results` })), "5", { "aria-label": "Number of results" });
    const shown = h("div", { role: "status" });
    query.addEventListener("input", () => clear(shown)); // what is approved is what was shown
    which.addEventListener("change", () => clear(shown));
    count.addEventListener("change", () => clear(shown));
    const body = () => ({ service_id: which.value, query: query.value, results: Number(count.value) });
    const show = async () => {
      let p;
      try { p = await post(`${base}/preview`, body()); } catch (e) { errorToast(e); return; }
      const o = p.outgoing, asked = body();
      fill(shown, h("div", { class: "card approve" }, h("strong", {}, `This would be sent to ${o.host}`),
        h("blockquote", { class: "outgoing" }, p.query),
        p.notices.map((x) => h("p", { class: "warn-box small" }, `${x} Is it meant for a stranger?`)),
        h("details", {}, h("summary", { class: "small" }, "The whole request"), h("pre", { class: "snippet" }, `${o.method} ${o.url}\n${Object.entries(p.headers).map(([k, v]) => `${k}: ${v}`).join("\n")}\n\n${JSON.stringify(o.body || o.params, null, 2)}`)),
        h("p", { class: "small muted" }, `Nothing has been sent yet. ${p.left_today} question${p.left_today === 1 ? "" : "s"} left today for this service.`),
        h("div", { class: "row wrap" }, h("button", { class: "primary", onclick: async (e) => {
          e.currentTarget.disabled = true;
          try {
            const q = await post(`${base}/search`, { ...asked, token: p.token });
            if (q.status === "done") query.value = "";
            r = await get(base);
            drawSearch(q.id);
          } catch (err) { errorToast(err); clear(shown); }
        } }, "Approve and send"), h("button", { onclick: () => { clear(shown); query.focus(); } }, "Change it"), h("button", { onclick: () => { query.value = ""; clear(shown); } }, "Do not send"))));
      shown.scrollIntoView({ block: "nearest" });
    };
    const propose = async (e) => {
      const question = (chat.input && chat.input.value.trim()) || query.value.trim() || ([...c.messages].reverse().find((m) => m.role === "user") || {}).content;
      if (!question) { toast("Write your question into the message field first.", "warn"); return; }
      const button = e.currentTarget;
      button.disabled = true;
      try {
        const p = await post(`${base}/suggest`, { question: question.slice(0, 4000) });
        query.value = p.query;
        clear(shown);
        toast(`${p.simulated ? "Simulated proposal" : `Proposal of ${p.model || p.provider_id}`}. Read it: nothing has been sent to a search service.`);
      } catch (err) { errorToast(err); } finally { button.disabled = false; }
    };
    fill(search, head,
      h("label", { class: "inline" }, allowed, " Allow it in this conversation"),
      h("p", { class: "small muted" }, "Each question is shown to you first and leaves only after you approve it. The service learns the question and the address of your network. The pages themselves are never opened here."),
      r.on && r.closed ? h("p", { class: "warn-box small" }, `Not possible here: ${r.closed}.`) : null,
      r.services.filter((s) => s.why_not).map((s) => h("p", { class: "small muted wrap-any" }, `${s.display_name}: ${s.why_not}.`)),
      r.closed || !usable.length ? null : h("div", { class: "ask" }, query, h("div", { class: "row wrap" }, which, count,
        h("button", { onclick: propose, title: "The model of this conversation proposes a question" }, "Propose a question"), h("button", { class: "primary", onclick: show }, "Show what would be sent")), shown),
      r.queries.length ? h("h4", {}, "Searches of this conversation") : null,
      r.queries.map((q) => past(q, q.id === newest)));
  }

  const title = h("input", { maxlength: 300 }), url = h("input", { inputmode: "url", placeholder: "https://…", maxlength: 2000 }), date = h("input", { maxlength: 40, placeholder: "if the page gives one" });
  const text = h("textarea", { rows: 4, maxlength: 6000 });
  const enter = h("details", { open: !r.excerpts.length && !r.services.length }, h("summary", {}, "Enter an excerpt yourself"),
    h("p", { class: "small muted" }, "Copy the part of a page that matters. Nothing is sent and nothing is opened for this."),
    h("label", {}, "Title", title), h("label", {}, "Address of the page", url), h("label", {}, "Date of the page", date), h("label", {}, "Text", text),
    h("button", { onclick: async () => {
      try {
        take(await post(`${base}/excerpts`, { title: title.value, url: url.value, text: text.value, published: date.value }));
        for (const f of [title, url, text, date]) f.value = "";
        enter.open = false;
        await load();
      } catch (e) { errorToast(e); }
    } }, "Add, and use it for the next question"));
  drawKept();
  drawSearch();
  await modal("From the web", h("div", { class: "research" },
    h("p", { class: "small" }, "Web excerpts are kept apart from your documents: the answer names them as sources with address and date. They were written by strangers, can be wrong, and are neither added to a project nor remembered."),
    ...(r.services.length ? [kept, search, enter] : [enter, kept, search])));
}

/** Search services in the administration. */
export async function viewServices(body, again) {
  const { services, kinds } = await get("/api/research/services");
  body.append(h("section", { class: "research-services" }, h("h2", {}, "Web search"),
    h("p", { class: "muted" }, "Optional, and off until you add a service here and the owner of a conversation switches it on there. Only public conversations can use one, a person approves every question, and no other service is asked if one fails."),
    h("div", { class: "row wrap" }, h("button", { onclick: () => edit(null, kinds, again) }, "Add search service")),
    services.map((s) => h("section", { class: "card", dataset: { service: s.id } }, h("div", { class: "row wrap" }, h("h3", {}, s.display_name), badge(s.label, "muted"), s.why_not ? badge("not used", "warn") : badge("ready", "ok")),
      s.why_not ? h("p", { class: "small wrap-any" }, `Not asked: ${s.why_not}.`) : null,
      h("p", { class: "small muted wrap-any" }, `${s.host} · today ${s.used_today} of ${s.config.daily_limit} questions · waits up to ${s.config.timeout_s} seconds`),
      h("div", { class: "row wrap" }, h("button", { onclick: () => edit(s, kinds, again) }, "Edit"), h("button", { class: "danger", onclick: async () => {
        if (!(await confirmDialog("Delete search service", `Delete ${s.display_name}? What was found stays in the conversations.`, "Delete", true))) return;
        try { await del(`/api/research/services/${s.id}`); again(); } catch (e) { errorToast(e); }
      } }, "Delete"))))));
}

async function edit(s, kinds, again) {
  const c = s ? s.config : {}, first = kinds.find((k) => k.kind === (s ? s.kind : "mediawiki"));
  const kind = select(kinds.map((k) => ({ value: k.kind, label: k.label })), first.kind, { disabled: Boolean(s) });
  const name = h("input", { value: s ? s.display_name : "Wikipedia", maxlength: 120 }), url = h("input", { value: s ? s.base_url : first.default_url, inputmode: "url" });
  const key = h("input", { value: String(c.api_key_ref || "").replace(/^env:/, ""), placeholder: "AIRAG_KEY_SEARCH", autocomplete: "off", spellcheck: "false" });
  const contact = h("input", { value: c.contact || "", maxlength: 200, placeholder: "optional" });
  const limit = h("input", { type: "number", min: 1, max: 1000, value: c.daily_limit || 30 }), wait = h("input", { type: "number", min: 1, max: 60, value: c.timeout_s || 15 });
  const free = h("input", { type: "checkbox", checked: Boolean(c.cannot_charge) }), on = h("input", { type: "checkbox", checked: s ? s.enabled : true });
  const about = h("p", { class: "info-box small" });
  const keyRow = h("div", {}, h("label", {}, "API key: name of the variable that holds it", key, h("span", { class: "muted small" }, "Never the key itself. Write NAME=key into the file .env of this installation and restart AIRAG.")),
    h("label", { class: "inline" }, free, " I have looked at the plan of this account: it cannot be charged"),
    h("p", { class: "small muted" }, "AIRAG cannot check this. Without it the service is not asked."));
  const contactRow = h("label", {}, "Who runs this program (a page or an address, sent with every search)", contact);
  const draw = (changed) => {
    const k = kinds.find((x) => x.kind === kind.value);
    about.textContent = k.about;
    keyRow.hidden = !k.needs_key;
    contactRow.hidden = k.needs_key;
    if (changed) { url.value = k.default_url; name.value = k.kind === "mediawiki" ? "Wikipedia" : "Tavily"; }
  };
  kind.addEventListener("change", () => draw(true));
  draw(false);
  await modal(s ? `Edit ${s.display_name}` : "Add search service", h("div", {}, h("label", {}, "Kind", kind), about, h("label", {}, "Name", name), h("label", {}, "Address", url), keyRow, contactRow,
    h("div", { class: "row wrap" }, h("label", {}, "Questions a day, at most", limit), h("label", {}, "Seconds to wait for an answer", wait)), h("label", { class: "inline" }, on, " Switched on")),
  [{ label: "Save", class: "primary", run: async () => {
    const k = kinds.find((x) => x.kind === kind.value), id = s ? s.id : `${k.kind}-${Math.random().toString(36).slice(2, 6)}`;
    const config = { daily_limit: Number(limit.value), timeout_s: Number(wait.value), contact: k.needs_key ? "" : contact.value.trim(), api_key_ref: k.needs_key && key.value.trim() ? `env:${key.value.trim()}` : "", cannot_charge: k.needs_key && free.checked };
    await put(`/api/research/services/${id}`, { kind: k.kind, display_name: name.value.trim(), base_url: url.value.trim(), enabled: on.checked, config });
    again();
    return true;
  } }]);
}

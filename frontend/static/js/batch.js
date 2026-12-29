// A job for a notebook that is carried by hand: read it, download it, import the result, withdraw it. Used by the chat, the agent and the administration.
import { get, post, postText } from "./api.js";
import { badge, confirmDialog, errorToast, fmtBytes, fmtTime, h, modal, statusBadge, toast } from "./ui.js";

const url = (id, what) => `/api/batch/jobs/${encodeURIComponent(id)}/${what}`;

async function showContent(id) {
  const c = await get(url(id, "content"));
  await modal("What the job file contains", h("div", {},
    h("p", {}, `${c.characters.toLocaleString()} characters for ${c.model}, classified as `, badge(c.classification),
      `. The file has ${fmtBytes(c.file_bytes)} and holds nothing else about you: no key, no user name, no address of this server.`),
    c.current_classification && c.current_classification !== c.classification ? h("p", { class: "warn-box small" }, `The conversation has been changed to ${c.current_classification} since. The file may no longer be downloaded.`) : null,
    c.sources.length ? h("p", { class: "small wrap-any" }, "Passages from: ", c.sources.join(", ")) : null,
    c.messages.map((m) => h("details", { open: m.role === "user" }, h("summary", {}, m.role), h("pre", { class: "snippet" }, m.content)))));
}

/** The buttons for a job that waits for its result. ``done`` is called after something has changed. */
export function jobActions(id, done, { cancel = true } = {}) {
  const file = h("input", { type: "file", accept: ".json,application/json", "aria-label": "Result file" });
  return h("div", { class: "row wrap" },
    h("button", { onclick: () => showContent(id).catch(errorToast) }, "Show what is sent"),
    h("a", { class: "button", href: url(id, "file"), download: `${id}.job.json` }, "Download job file"), file,
    h("button", { class: "primary", onclick: async (ev) => {
      if (!file.files[0]) { toast("Choose the result file first.", "warn"); return; }
      const button = ev.currentTarget;
      button.disabled = true;
      try {
        const d = await postText(url(id, "result"), await file.files[0].text());
        toast(d.other_model ? `Imported. It was written by ${d.model}, not by the model you asked for.` : `Imported ${d.chars} characters.`, d.other_model ? "warn" : "ok", 9000);
        done();
      } catch (e) { errorToast(e); button.disabled = false; }
    } }, "Import result"),
    cancel ? h("button", { class: "danger", onclick: async () => {
      if (!(await confirmDialog("Cancel this job?", "A result for it can no longer be imported. A copy of the file that you have already uploaded to a notebook is not deleted by this.", "Cancel job", true))) return;
      try { await post(url(id, "cancel")); done(); } catch (e) { errorToast(e); }
    } }, "Cancel job") : null);
}

export function jobEl(j, done) {
  return h("section", { class: "card" },
    h("div", { class: "row wrap" }, h("code", { class: "wrap-any" }, j.id), statusBadge(j.status), badge(j.classification), badge(j.provider_id), badge(j.model)),
    h("p", { class: "small muted" }, `created ${fmtTime(j.created_at)} · expires ${fmtTime(j.expires_at)}`, j.imported_at ? ` · imported ${fmtTime(j.imported_at)} (${j.result_chars} characters)` : ""),
    j.status === "exported" ? jobActions(j.id, done) : null);
}

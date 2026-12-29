// A job for a notebook that is carried by hand: read it, download it, import the result, withdraw it. Used by the chat, the agent and the administration.
import { fetchFile, get, post, postText } from "./api.js";
import { badge, confirmDialog, errorToast, fmtBytes, fmtTime, h, modal, statusBadge, toast } from "./ui.js";

const url = (id, what) => `/api/batch/jobs/${encodeURIComponent(id)}/${what}`;

async function showContent(id) {
  const c = await get(url(id, "content"));
  await modal("What the job file contains", h("div", {},
    h("p", {}, `${c.characters.toLocaleString()} characters for ${c.model}, classified as `, badge(c.classification),
      `. The file has ${fmtBytes(c.file_bytes)} and holds nothing else about you: no key, no user name, no address of this server.`),
    c.current_classification && c.current_classification !== c.classification ? h("p", { class: "warn-box small" }, `Its conversation or project is ${c.current_classification} by now.`) : null,
    c.status === "exported" && !c.allowed ? h("p", { class: "warn-box small" }, `The file cannot be downloaded at the moment: ${c.provider_name} may not receive ${c.current_classification} data.`) : null,
    c.sources.length ? h("p", { class: "small wrap-any" }, "Passages from: ", c.sources.join(", ")) : null,
    c.messages.map((m) => h("details", { open: m.role === "user" }, h("summary", {}, m.role), h("pre", { class: "snippet" }, m.content)))));
}

const OVER = { expired: "This job has expired: its result can no longer be imported. Prepare a new one with Retry or Regenerate.", cancelled: "This job was cancelled.",
  imported: "The result of this job was imported." };

/** The buttons for a job that waits for its result. ``done`` is called after something has changed, here or in another window. ``fresh``: the
 * state of the job has just been read. */
export function jobActions(id, done, { cancel = true, fresh = false } = {}) {
  const file = h("input", { type: "file", accept: ".json,application/json", "aria-label": "Result file" });
  /** Whether the job still waits. If not, the reader is told, and the page is drawn again if it knows more by now. */
  const waits = async () => {
    const j = await get(`/api/batch/jobs/${encodeURIComponent(id)}`);
    if (j.status === "exported") return true;
    box.replaceChildren(h("p", { class: "warn-box small" }, OVER[j.status] || `This job is ${j.status}.`));
    return j.status === "expired" ? false : null;
  };
  const refused = async (e) => {
    errorToast(e);
    if ([409, 410].includes(e.status) && (await waits().catch(() => true)) === null) done();
  };
  const box = h("div", { class: "row wrap job" },
    h("button", { onclick: () => showContent(id).catch(errorToast) }, "Show what is sent"),
    h("button", { onclick: () => fetchFile(url(id, "file"), `${id}.job.json`).catch(refused) }, "Download job file"), file,
    h("button", { class: "primary", onclick: async (ev) => {
      if (!file.files[0]) { toast("Choose the result file first.", "warn"); return; }
      const button = ev.currentTarget;
      button.disabled = true;
      try {
        const d = await postText(url(id, "result"), await file.files[0].text());
        toast(d.other_model ? `Imported. It was written by ${d.model}, not by the model you asked for.` : `Imported ${d.chars} characters.`, d.other_model ? "warn" : "ok", 9000);
        done();
      } catch (e) { button.disabled = false; refused(e); }
    } }, "Import result"),
    cancel ? h("button", { class: "danger", onclick: async () => {
      if (!(await confirmDialog("Cancel this job?", "A result for it can no longer be imported. A copy of the file that you have already uploaded to a notebook is not deleted by this.", "Cancel job", true))) return;
      try { await post(url(id, "cancel")); done(); } catch (e) { refused(e); }
    } }, "Cancel job") : null);
  if (!fresh) waits().catch(() => null); // one that has expired is still a waiting one for the conversation
  return box;
}

export function jobEl(j, done) {
  return h("section", { class: "card" },
    h("div", { class: "row wrap" }, h("code", { class: "wrap-any" }, j.id), statusBadge(j.status), badge(j.classification), badge(j.provider_id), badge(j.model)),
    h("p", { class: "small muted" }, `created ${fmtTime(j.created_at)} · expires ${fmtTime(j.expires_at)}`, j.imported_at ? ` · imported ${fmtTime(j.imported_at)} (${j.result_chars} characters)` : ""),
    j.status === "exported" ? jobActions(j.id, done, { fresh: true }) : null);
}

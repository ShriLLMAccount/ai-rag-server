// Files on their way into a conversation: sending them with progress, a look at what can be read in them.
import { get, upload } from "./api.js";
import { badge, fmtBytes, h, modal } from "./ui.js";

export const isImage = (f) => /^image\/(png|jpeg|gif|webp)$/.test(f.mime || "");
const address = (f) => `/api/files/${f.id}/content`;

/** Shows the file, or the beginning of the text that the application can read in it: the same that a model would get. */
export async function lookAt(f) {
  const t = await get(`/api/files/${f.id}/text`);
  await modal(f.filename, h("div", {},
    h("p", { class: "small muted" }, `${fmtBytes(t.size)}, ${t.mime}${t.pages ? `, ${t.pages} pages` : ""} `, badge(t.classification)),
    isImage(f) ? h("img", { src: address(f), alt: f.filename, class: "preview-image" }) : null,
    t.note ? h("p", { class: "info-box small" }, t.note) : null,
    t.text ? h("pre", { class: "snippet tall" }, t.text) : null,
    t.total > t.text.length ? h("p", { class: "small muted" }, `The first ${t.text.length} of ${t.total} characters.`) : null,
    h("p", { class: "small" }, h("a", { href: address(f), download: f.filename }, "Download"))));
}

/** What a request says about attached files: uploaded ones by their id, files of the project by path and lines. */
export function along(files) {
  return { attachment_ids: files.filter((f) => !f.workspace && !f.web).map((f) => f.id), web: files.filter((f) => f.web).map((f) => f.id),
    files: files.filter((f) => f.workspace).map((f) => ({ path: f.filename, start: f.start || null, end: f.end || null })) };
}

/** One attached file: a small picture or its name; a click shows more. ``onOpen`` opens files of the project. */
export function fileChip(f, onRemove = null, onOpen = null) {
  if (f.workspace) {
    const name = `${f.filename.split("/").pop()}${f.start ? `:${f.start}-${f.end}` : ""}`;
    return h("span", { class: "chip file" }, onOpen ? h("button", { class: "link", title: `${f.filename}: open it`, onclick: () => onOpen(f) }, name) : h("span", { title: f.filename }, name),
      onRemove ? h("button", { class: "link", "aria-label": `Remove ${name}`, onclick: onRemove }, "×") : null);
  }
  if (f.web) {
    return h("span", { class: "chip web", title: f.url }, badge("web", "info"), f.filename,
      onRemove ? h("button", { class: "link", "aria-label": `Remove ${f.filename}`, onclick: onRemove }, "×") : null);
  }
  return h("span", { class: `chip ${isImage(f) ? "picture" : ""}` },
    h("button", { class: "link", title: `Look at ${f.filename}`, onclick: () => lookAt(f).catch((e) => modal(f.filename, h("p", {}, e.message))) },
      isImage(f) ? h("img", { src: address(f), alt: "", loading: "lazy" }) : null, f.filename),
    f.size ? h("span", { class: "muted" }, fmtBytes(f.size)) : null,
    onRemove ? h("button", { class: "link", "aria-label": `Remove ${f.filename}`, onclick: onRemove }, "×") : null);
}

/** Send several files one after the other. ``box`` shows a line for each; one that is refused does not stop the others.
 * Returns the stored ones. */
export async function sendFiles(files, fields, box, onDone = () => {}, path = "/api/files") {
  const done = [];
  for (const f of files) {
    const form = new FormData(), stop = new AbortController();
    form.append("file", f, f.name || "screenshot.png");
    for (const [k, v] of Object.entries(fields)) if (v !== null && v !== undefined) form.append(k, v);
    const bar = h("progress", { max: 1, value: 0 }), what = h("span", { class: "muted" }, "sending");
    const line = h("span", { class: "chip", role: "status" }, f.name || "screenshot.png", bar, what, h("button", { class: "link", "aria-label": `Stop sending ${f.name}`, onclick: () => stop.abort() }, "×"));
    box.append(line);
    try {
      const rec = await upload(path, form, (x) => { bar.value = x; if (x >= 1) what.textContent = "being read"; }, stop.signal);
      done.push(rec);
      await onDone(rec, f);
      line.remove();
    } catch (e) {
      if (e.name === "AbortError") { line.remove(); continue; }
      line.classList.add("failed");
      line.replaceChildren(`${f.name}: ${e.message} `, h("button", { class: "link", "aria-label": "Close", onclick: () => line.remove() }, "×"));
    }
  }
  return done;
}

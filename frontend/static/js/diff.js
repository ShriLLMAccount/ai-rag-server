// Unified diffs with line numbers. All text is inserted as text.
import { badge, h } from "./ui.js";

export function diffView(text) {
  const pre = h("pre", { class: "diff" });
  let a = 0; // next line number on the old and the new side, and how many lines of the hunk are still to come
  let b = 0;
  let oldLeft = 0;
  let newLeft = 0;
  for (const line of String(text || "").replace(/\n$/, "").split("\n")) {
    let cls = "";
    let left = "";
    let right = "";
    const hunk = oldLeft <= 0 && newLeft <= 0 ? /^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/.exec(line) : null;
    if (hunk) {
      cls = "d-hunk";
      [a, b] = [Number(hunk[1]), Number(hunk[3])];
      [oldLeft, newLeft] = [Number(hunk[2] ?? 1), Number(hunk[4] ?? 1)];
    } else if (oldLeft <= 0 && newLeft <= 0) {
      if (/^(---|\+\+\+|diff --git) /.test(line)) cls = "d-file";
    } else if (line.startsWith("+")) { cls = "d-add"; right = b++; newLeft--; }
    else if (line.startsWith("-")) { cls = "d-del"; left = a++; oldLeft--; }
    else if (!line.startsWith("\\")) { left = a++; right = b++; oldLeft--; newLeft--; }
    pre.append(h("span", { class: cls }, h("i", { class: "ln", "data-n": left }), h("i", { class: "ln", "data-n": right }), line + "\n"));
  }
  return pre;
}

/** One block per file: ``files`` have path, op, diff and lines [added, removed]. ``extra(file)`` may add controls. */
export function fileDiffs(files, { open = true, extra = null } = {}) {
  return h("div", { class: "file-diffs" }, ...files.map((f) => {
    const d = h("details", { class: "file-diff", open: open && files.length < 12 },
      h("summary", {}, badge({ create: "new", modify: "changed", delete: "deleted" }[f.op] || f.op, f.op === "delete" ? "error" : f.op === "create" ? "ok" : "info"),
        h("code", {}, f.path), f.lines ? h("span", { class: "muted small" }, ` +${f.lines[0]} −${f.lines[1]}`) : null,
        h("span", { class: "spacer" }), extra ? extra(f) : null));
    let drawn = false;
    const draw = () => { if (d.open && !drawn) { drawn = true; d.append(f.diff ? diffView(f.diff) : h("p", { class: "muted small" }, "No text to show.")); } };
    d.addEventListener("toggle", draw);
    draw();
    return d;
  }));
}

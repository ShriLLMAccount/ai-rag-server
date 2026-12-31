# Browser interface and accessibility

Frozen commit `9b72d87`, Chromium only. Findings CLAUDE-003 and CLAUDE-082 to CLAUDE-090 in [FINDINGS.md](FINDINGS.md). Scripts: `review/rc10a/repro/ui`.

| Question | Verdict |
|---|---|
| Can one person with one tab work with it? | PASS |
| Several tabs, devices or administrators at once | FAIL in four cases: old forms and old pages win or confuse (082, 084, 085) and double presses act twice (003) |
| Errors are told honestly | CONDITIONAL PASS: yes for every change that was tried; no at the sign-in while the server fails (083) |
| Keyboard, narrow window, enlarged text | PASS for the pages that were tried |
| Automatic accessibility rules | CONDITIONAL PASS: no contrast or label error, but errors in roles (087) |
| Screen reader, Firefox, Safari, telephone | INSUFFICIENT EVIDENCE |

## How it was examined

* Chromium only (Playwright 1.63.0, headless, device scale 1), axe-core 4.14.1, against the unmodified server on a temporary data folder.
* Providers are scripts or the built-in simulation. No model, no search service, no real key was used. `LocalRunner` stands in for the
  container sandbox: commands really ran, but not isolated. So nothing here says anything about the sandbox or about real models.
* Every script is in `repro/` and starts its own server: `python run.py <script>.cjs` (needs `AIRAG_SRC`; axe needs `AXE`; pictures `OUT`).
* The machine was shared (load 5 to 10 on 4 cores). Times are orders of magnitude, not limits; each was measured once unless a median is given.
* The scripts dup_scan (whole site), axe and layout were first run with project ids that the sandbox refuses (`p_1`). Pages are drawn the
  same with them; everything that runs a command, and tabs, sessions, dup_effects, was run again with valid ids. See "Second runs".

## Causes in common

(1) Forms and conversations are sent without the version they were drawn from; only files have that. (2) There is no common rule that a button is busy until its answer has come.
(3) Some error handlers treat every error as the same.

## Numbers

| Check | Result |
|---|---|
| Double clicks, requests held and dropped (dup_scan) | 227 double clicks, 42 distinct changing requests, 14 sent twice, 28 once |
| Double clicks with effect (dup_effects) | 6 of 8 actions made two objects at least once (memory Add not in every run; a review only if the second dialog button is pressed twice too); Commit and Approve plan made one, with an error message on the page |
| axe | 139 views, 0 colour-contrast, 0 label; views by rule: heading-order 70 (moderate), empty-table-header 18 (minor), aria-required-attr 12 (critical), list 10 (serious), scrollable-region-focusable 8 (serious), aria-required-children 4 (critical) |
| Layout 390/768/1024/1440 px and 200 % (light) | 110 views, 0 pages wider than the window, 0 controls outside it |
| Layout 320 px | 20 pages, 0 wider than the window |
| Keyboard | 10 pages from first to last stop (13 to 50 stops): every stop visible, every stop with a focus ring, no trap |
| Failing changes (HTTP 500 and cut connection) | 8 actions x 2: a reason was shown each time, never a success message |
| Failing GET requests | 21 pages: each says that something failed |
| Harmless markup in message, title, project name, file name, memory, task, document | 9 pages: shown as text, 0 elements created, 0 javascript: or data: links |
| Open a conversation with 600 messages | 542 ms, longest block 329 ms, 16923 elements (all messages are drawn) |
| Send and get a short answer in it | 1239 ms (the whole conversation is drawn again) |
| One key in the editor, median of 15 | 200 lines 15 ms, 2000 lines 39 ms, 5000 lines 104 ms, 20000 lines 203 ms |
| 1500 files in one folder | opened in 112 ms, 1504 rows |
| Index 1504 small files from the page | 2.3 s, rows come in pages of 100 |
| 1503 conversations | 500 listed, 119 ms |

## What holds

* First-time journey on an empty server: guided start, demo without a model, project, documents, question, sources, reload with the same text.
* Upload of 16 files at once: 13 read, 2 not read with a reason (too large; binary), 1 not stored again because its content was there
  already, and said so. The page's counts (15, 2) are those of the API. A second file of the same name leads to a question: replace or keep both.
  An empty file is accepted as "read".
* Agent run from the page to the end: plan, a rejection with a reason, reload in the middle, tests, change, final approval, applied. The page and
  the API agreed at 7 of 7 steps, and the file had the corrected line.
* File changed in two tabs: "File changed on the server", nothing is overwritten. Two tabs that send at once: both questions are stored in order.
* Server killed in the middle of an answer and started again: the page says so, comes back by itself, the answer is marked "interrupted"
  with "application restarted during generation", and what was typed meanwhile is still in the field.
* Stop: the API says "cancelled", the page too, and the next message can be written.
* Drafts survive back and forward; the address survives an expired session; quick changes between conversations or projects show the last choice.
* Dialogs keep the focus, close with Escape and give the focus back; menus and tool tabs work with arrow keys; Escape then Tab leaves the editor.
* Headers read from the answer: a Content-Security-Policy with `script-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`, plus
  nosniff, no-referrer, X-Frame-Options DENY. `style-src` allows inline styles.
* `lang="en"`, a level-1 heading on each of 20 pages (two where an answer itself contains a level-1 heading), a title per main area.
  Sub-pages of one area share its title: 9 different titles on 20 pages.
* With "reduce motion" no animation was running on 20 pages.

## Small observations, no findings

* At 390 px the main navigation scrolls sideways without a hint that Evaluation and Admin are further right.
* On a phone width the file list stays above the editor after a file was opened, so the text starts at about 460 px of 760.
* A page that is opened for the first time without a connection shows "Failed to fetch dynamically imported module" and does not come back by
  itself. "Try again" works.
* After opening a file from the search field the focus stays in the search field.
* Typing in files above about 5000 lines feels slow.

## Second runs

* With valid ids: tabs, sessions, dup_effects gave the same results as before. layout: again 110 views, 0 problems. axe: only the addresses with
  `#/code` and `#/agent` (50 views, 25 each); the same rules with the same counts for the code pages. The other pages were not repeated.
* dup_scan was started again for the code pages only and hit the time limit twice on the loaded machine, so its numbers are those of the first
  run. The important cases are confirmed independently by dup_effects.
* dup_scan tries only the first of several buttons with the same name on a page and at most 70 a page, and not the form for a new
  specification. 14 is therefore a lower bound.

## Not examined

* Firefox, Safari, a real phone, touch, real screen readers, forced colours, printing. RC9 documents the first four as untested itself.
* axe results marked "incomplete" (axe could not decide) were not looked at, so "no contrast violation" is not a proof for every element.
* Layout pictures were compared by eye for part of the pages only; the dark theme by eye on three pages (agent run, chat, narrow editor).
* Pages and code not read: review_edit.js, costs.js, reranking.js, models.js, diff.js, evidence.js, math.js, highlight.js, the rest of
  providers.js; specs.js, evaluation.js, batch.js, requirements.js, research.js, routing.js only in part.
* Not tried in the browser: real provider set-up with a key, reverting a patch, notebook jobs and workers, exporting and importing, restoring a backup, web
  research, image upload, two administrators in different browsers, hours of use without a reload, throttled bandwidth (only delayed requests).
* Text lost after a failed save: 3 dialogs tried; the memory correction, the password and new names only read.

# Findings of the internal reviews

Eight separate review contexts look at commit `587336d`, each with one subject; two more at the corrections (section 9). They are part of the same AI-assisted development, and no audit by an outside party. State of each finding: **open**, **corrected** (with a test), **rejected** (with the reason), **limit** (written down).

## 1. Costs and connections

| | Severity | What was wrong | State |
|---|---|---|---|
| F1 | high | An evaluation said "no request costs money" although a paid embedding model was used; its limit did not cover embeddings | corrected |
| F2 | high | "One request at a time" ended after four minutes, also while an answer was still arriving | corrected |
| F3 | medium | A token number that is missing counted as zero | corrected |
| F4 | medium | A cost of zero counted as free although the same answer named a cost at another company (own key at OpenRouter) | corrected |
| F5 | medium | After a free provider was deleted, its conversations used a paid replacement | corrected |
| F6 | medium | Creating another entry with the same key lifted the stop of the account | corrected |
| F7 | medium | A paused evaluation went on after the rule about costs had changed | corrected |
| F8 | medium | With a budget, an old price was used if the list could not be fetched | corrected |
| F9 | medium | What is held against a budget could be less than the request can cost | corrected |
| F10 | low | A cost that cannot be read counted as "said nothing"; a huge number broke the answer off | corrected |
| F11 | low | A provider test that waits for its turn was sent although the provider had been switched off | corrected |
| F12 | low | `airag try` did not notice offline mode or a switch-off while it works | corrected |
| F13 | low | `airag eval run` records its requests as those of the server | rejected: the command sets its own name (`cli._ctx`); the test of the reviewer did not go through it |
| F14 | low | Four sentences in the documents and the interface did not match | corrected |
| – | unconfirmed | With a clock far ahead, tidying up could delete the reason of a stop | corrected |
| – | unconfirmed | A server declared as one's own needs no decision, also at a public address | limit, in COST_CONTROLS.md |

Tests: `tests/integration/test_rc9_review_costs.py`; 31 of its 34 cases fail without the corrections.

## 2. Conversations and workspace

| | Severity | What was wrong | State |
|---|---|---|---|
| A1 | high | A failed import with "overwrite" deleted files that had been there before | corrected |
| W20 | high | "+ File" with the name of an existing file emptied it | corrected |
| W21 | high | An upload replaced a file of the same name without a question or a copy | corrected |
| W6 | medium | Two that save at the same moment could both succeed, one lost its text | corrected |
| C1 | high | The kept draft was deleted when Enter was pressed, not when the server had the message | corrected |
| C2 | medium | Text typed while changing an earlier question was lost when a setting changed or the page was loaded again | corrected |
| W23 | medium | Deleting a file did not mention text in the open tab that was not saved | corrected |
| W22 | medium | Changing one line of a file with Windows line ends changed all of them | corrected |
| W1 | medium | Of two differences for one file in one answer, the first was silently lost | corrected |
| R1 | high | A milestone stayed "shown" after its change was taken back | corrected |
| V1 | high | A restriction of two halves counted as verified when only the first was looked at | corrected |
| T2, T3 | medium, low | Tasks did not show a proposal that a run left behind, nor waiting things behind 40 newer ones | corrected |
| G2 | high | "Commit the ticked files" with all ticked also committed files that were never shown | corrected |
| G1, G3 | medium, low | Names with blanks were cut, and names were read as patterns, so another file could be committed | corrected |
| C4 | medium | *Stop* before the first word did not end the request | corrected |
| C5 | medium | Deleting a conversation did not end its running answer | corrected |
| C3 | medium | While an answer arrives, choosing another conversation changed only the address | corrected |
| C6 | medium | Attachments outlive their conversation without a word | corrected |
| T1 | medium | A TAR with a file name that is not UTF-8 made the project unusable | corrected |
| D1 | medium | UTF-16 text was refused as binary, against the documents | corrected |
| W24, A2, W5, W7, W2, W4 | low | Conflict dialog about one's own save; "keep existing" refused the archive; odd names; moving a folder into itself; a difference that renames; `a.py` and `./a.py` | corrected |
| – | unconfirmed | Automatic title over a rename; files left staged by a failed commit; the tree of files ended at 5,000 entries without a word | corrected |
| – | unconfirmed | Search ignores case only for ASCII letters; the export leaves out earlier versions | limit, see KNOWN_LIMITATIONS |

## 3. Memory, search, web research

| | Severity | What was wrong | State |
|---|---|---|---|
| R3-1 | high | A file given along was cut into pieces before secrets were blacked out: a private key across a cut was sent in part | corrected |
| R3-2 | medium | The approval of a web search could be used more than once | corrected |
| R3-3 | medium | Titles of web pages, written by strangers, stood in the text of the user and in notes of the application | corrected |
| R3-4 | medium | A summary counted an answer of a notebook that had not arrived yet, so it was never sent later | corrected |
| R3-5 | medium | A long entry of the project memory never went along, without a word | corrected |
| R3-6 | medium | The check of answers knows denials in English only, and called the opposite confirmed in other languages | corrected |
| R3-7 | medium | The title of a web page was markup in an exported conversation | corrected |
| R3-8 | low | A file given along that is not indexed was shown as deleted | corrected |
| R3-9 | low | The preview of a question asked the local reranking model, against its own words | corrected |
| R3-10 | low | A huge number in the answer of a reranking model broke the question off | corrected |
| R3-11 | low | An entry of the memory that was edited stayed out of date | corrected |
| R3-12 | low | Entries in other scripts than Latin were never chosen by shared words | corrected |
| R3-13 | low | The text of an attachment could close its own frame | corrected |
| R3-14 | low | Passages that did not fit were left out without a note | corrected |
| – | unconfirmed | After "replace document" the old text is found until the next indexing run | limit: the page says that the document waits to be read |

Tests: `tests/integration/test_rc9_review_memory.py`; 25 of its 34 cases fail without the corrections. The other nine are controls: what was right before is still right.

Still possible in the check of statements: exchanged roles ("A calls B" and "B calls A"), conditions that are left out ("unless", "if"), units that differ only in upper and lower case (MB and Mb),
1.500 as one and a half or fifteen hundred, and two things with their properties exchanged in one sentence. See [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), point 16.

## 4. Routing, compatibility, several models

| | Severity | What was wrong | State |
|---|---|---|---|
| R4-1 | medium | A worker of a notebook still got a waiting question after the approval had been withdrawn | corrected |
| R4-2 | medium | Requests to a worker or to another own machine that may have been processed were repeated by themselves | corrected for workers. Rejected for an own machine: RC8 repeats there on purpose and tests it. It costs nothing, and the named fallback is not asked |
| R4-3 | medium | The tokens and the model name of a provider that failed were shown for the fallback | corrected |
| R4-4 | medium | An empty answer of a cloud provider, which was worked on, started the fallback by itself | corrected |
| R4-5 | medium | A question larger than the window of the model was sent anyway | corrected |
| R4-6 | medium | A fallback without a chosen model was asked without naming one | corrected |
| R4-7 | medium | Different defects quoted from one line were merged, which made an agreement that nobody had expressed | corrected |
| R4-8 | medium | An invented quotation passed if another field held a real line | corrected |
| R4-9 | medium | In reviews of a patch, true quotations of deleted lines were reported as not existing | corrected |
| R4-10 | medium | A review in which every reviewer returned nothing was "completed" | corrected |
| R4-11 | low | Limits of an OpenRouter key never went out of date | corrected |
| R4-12 | low | The size of the context, set by the owner, was shown as assumed; one setting had no effect | corrected |
| R4-13 | low | Rate limits of one model were shown for another | corrected |
| R4-14 | low | Reviews dropped the name of the model that really answered | corrected |
| R4-15 | low | A cancelled review sent requests after a restart | corrected |
| R4-16 | low | The last check before a fallback did not repeat the rule "free first" | corrected |
| R4-17 | low | A context error within a cloud answer was followed by a second request | corrected |
| R4-18 | low | A byte order mark lost the first event; a very long `Retry-After` counted as none | corrected |
| R4-19 | low | Two sizes of a model at one provider gave a false warning about different providers | corrected |

## 5. Evaluation and grading

| | Severity | What was wrong | State |
|---|---|---|---|
| E1 (D1) | high | Stopping the server or the evaluation marked a question on its way as not asked; going on sent it twice | corrected |
| E2 | high | Going on after the entry of the provider was changed sent the rest to the new address without a new preview | corrected |
| E3 (D2) | high | An evaluation of the command could not be stopped on the page; a start of the server took it over | corrected |
| E4 | high | Runs that cannot be compared were compared without a warning: failed, unfinished, other questions, another computer | corrected |
| E5 | high | "Within chance" counted repetitions as independent questions, and failed for small numbers | corrected |
| E6 | high | Words in the solutions had no right border: "no" was found in "North", so wrong answers passed | corrected |
| E7 | medium | The embedding model was not recorded, nor that a search had to do without it | corrected |
| E8 | medium | A changed price did not need a new preview | corrected |
| E9, E10 | medium | A question left by a killed command stayed "running"; an evaluation could end with open questions, or hang | corrected |
| E11 | medium | The export contained paths and addresses of the installation, and private notes | corrected |
| E12 | medium | "Requests at most" ignored the automatic repetition | corrected |
| E13 | low | One faulty set broke every page; empty cells of the CSV; a damaged report file; the longest block of code; the solutions of the held-out set could be read | corrected |
| E14 | low | Wrong statements in two documents and on the page | corrected |
| – | unconfirmed | Version after an upgrade; an own second machine is called an outside provider | corrected |

Tests: `tests/integration/test_rc9_review_evaluation.py`; 44 of its 86 cases fail without the corrections. The others are controls, most of them right answers that the older rules graded well too. The numbers in
[EVALUATION_RESULTS.md](EVALUATION_RESULTS.md) were measured again with the corrected rules.

## 6. Privacy and security

No access to the data of another user was found.

| | Severity | What was wrong | State |
|---|---|---|---|
| S1 | high | Deleting a folder with more than 5,000 folders in it kept no copy, against the promise | corrected |
| S2 | high | Blacking out private keys took quadratic time: one normal user could stop the server for everybody | corrected |
| S3 | high | A question with thousands of invented codes did the same through one search per code | corrected |
| S4 | medium | A workbook of 2 KB could become 250 MB of text | corrected |
| S5 | medium | A table within a table was read twice, at each level | corrected |
| S6 | medium | No limit for processes that read documents at the same time | corrected |
| S7 | medium | A picture with a small defect was sent with its place and time, against the promise | corrected |
| S8 | medium | Switching off a user did not end their running work | corrected |
| S9 | medium | Normal users saw budgets, prices and use of the installation in two lists | corrected |
| S10 | low | A key in the address of a provider was accepted and shown | corrected |
| S11 | low | A message with thousands of `>` could not be displayed | corrected |
| S12 | low | Wrong types gave an internal error instead of a refusal | corrected |
| S13 | low | A number with 309 digits ended the check of an answer | corrected |
| – | unconfirmed | Specifications are read again at each call; the daily limit of a search service is shared by all users; no limit of reviews per user | limit: a server for people who know each other; requests to models are limited per provider |

Tests: `tests/integration/test_rc9_review_security.py`. A picture whose data cannot be removed is now refused instead of sent. Two older tests used damaged PNG files as pictures; they use whole ones now.

## 7. Use in a browser, accessibility

In order: no sideways scrolling on 19 pages from 1440 to 320 pixels, text contrast except for U8, dialogs keep and return the focus, menus work with the keyboard, the demonstration from beginning to end.

| | Severity | What was wrong | State |
|---|---|---|---|
| U1 | high | In a low window (a laptop at 200 % zoom, a phone on its side) the conversation showed no message and the code page no files. Older than RC9 | corrected |
| U2 | medium | When loading failed, pages said that there are no projects, or stayed empty | corrected |
| U3 | medium | A dialog that asks before deleting had the focus on the red button: holding Enter down deleted | corrected |
| U4 | medium | The dialog "Cancel" on Tasks had the buttons "Cancel" (ends the run) and "Close" | corrected |
| U5 | medium | Lists that redraw themselves threw the keyboard focus away | corrected |
| U6 | medium | While an answer arrives, the page jumped to its end again and again, and a screen reader got the whole text each time. Older than RC9 | corrected |
| U7 | medium | First steps without the sample project gave the reason only at the last of three steps | corrected |
| U8 | medium | Contrast too low: red button in dark mode, comments and numbers in code, placeholders, borders of fields | corrected |
| U9 | medium | The tree of files and the tabs did not react to arrow keys, and the editor did not show that it has the focus | corrected |
| U10 | medium | The form for a review lost its text when one looked at another page | corrected |
| U11 | low | One title for all pages, no focus after a change of page, pages without a main heading, choices without a name | corrected |
| U12 | low | Errors in forms were only a notice that disappears | corrected |
| U13 | low | "No documents yet" although files were waiting to be read | corrected |
| U14 | low | "Copy" did nothing over plain http under another name than localhost | corrected |
| U15 | low | Boxes to tick shrank beside long labels on a phone | corrected |

Test: `tests/e2e/usability_walk.cjs`. What holds now is described in [USER_EXPERIENCE.md](USER_EXPERIENCE.md).

## 8. Deployment, upgrade, regression

Nothing that RC8 could do is gone: no route, option, command or setting. No test was weakened.

| | Severity | What was wrong | State |
|---|---|---|---|
| D1 | high | A normal stop of the server marked the question of an evaluation that was on its way to a cloud provider as not yet asked. Going on sent it twice without a word | corrected |
| D2 | high | An evaluation started with the command beside a running server could not be cancelled on the page, and a restart of the server made both work on it | corrected |
| D3 | high | Restoring an older backup took back a stricter connection mode, cost rules and budgets without a word | corrected |
| D4 | medium | Reviews made by RC8 were repeated without their pasted text, and listed with 0 findings until opened | corrected |
| D5 | medium | The index page said that search works by meaning while every such request was refused (no cost decision, offline mode, stopped account) | corrected |
| D6 | low | The real upgrade, the log of the start and `airag status` did not name providers without a cost decision | corrected |
| D7 | low | Admin, Status did not know evaluations, neither running nor waiting | corrected |
| D8 | low | Keys of research services were missing in the list "set these credentials again" | corrected |
| D9 | low | A cancelled application test left its temporary directories | corrected |
| D10 | low | Two wrong sentences in the demonstration guide | corrected |
| D11 | low | A budget scanned all cost records of the account for each request | corrected |
| – | unconfirmed | The commit is unknown to evaluations in a container | corrected: `airagctl build` hands it over |
| – | unconfirmed | After a restore a paused evaluation has lost its index | limit: it is made again when the evaluation goes on; with an outside embedding model that is paid once more, within the limit of the evaluation |

Tests: `tests/integration/test_rc9_review_deployment.py`; all 10 fail without the corrections.

## 9. The corrections themselves

Two more contexts, which had seen none of the reviews before, looked only at what had changed since `587336d` (`587336d..ddb537d`). Every finding below was reproduced before it was corrected. Most of them had been **made by a
correction**; L12, L15 and L16 are older.

| | Severity | What was wrong | State |
|---|---|---|---|
| L1 | high | Right code of a model was graded as failed when an example of its use followed it: the last long block was taken for the file | corrected: the block that defines what the given file defines |
| L2 | high | Strict mode confirmed "The SEM images do not show cracks" against a source that says they do: "SEM" was read as the Portuguese "without" and took back the "not" | corrected |
| L3 | high | After "Reject" with the keyboard the focus went to "Reject" of the next command: Enter pressed twice refused both | corrected: only a button of the same item gets the focus back |
| L4 | high | Leaving a conversation, or loading the page again, while passages are looked for put the question back into the field although the server went on with it: sent again, it was asked twice | corrected: the page asks the server which questions are on their way, and follows them |
| L5 | medium | The later question about a cost at OpenRouter ignored what another company charges for one's own key: "unknown" became "zero" | corrected |
| L6 | medium | "9 €" before a line that begins with a number was read as the amount "€ 2" | corrected (`rules/3`) |
| L7 | medium | A restore dropped an unconfirmed cost older than two months, and with it the stop of a provider for which only free requests are allowed | corrected |
| L8 | medium | Text for the next question went into the field of an earlier question that was open for a change | corrected |
| L9 | medium | Of two files whose names differ only in a blank at the end, one was read, deleted and brought back as the other | corrected |
| L10 | medium | Committing a renamed file also committed a new, unticked file with the old name | corrected |
| L11 | medium | One file name that is not UTF-8, or has a tab, made the commit of all ticked files fail; more than 2,000 changes were cut without a word | corrected: such a file cannot be ticked and the reason is shown, the number of the others is named |
| L12 | medium | A damaged `.tar.gz` was imported as good: the checksum at its end was never read, and a damaged header counted as the end | corrected |
| L13 | medium | A difference that renames `a` to `b` and `b` to `c`, or swaps two names, lost a text; a renamed file could not be executed any more; renaming a missing file proposed an empty one | corrected |
| L14 | medium | Another display name for a provider ended a paused evaluation | corrected |
| L15 | low | Names in a TAR that are not UTF-8 broke the report of the import | corrected |
| L16 | low | Work of a disabled account that waits was "cancelled" again every five seconds | corrected |
| L17 | low | "Stop" was forgotten if the command that worked on the evaluation was already dead | corrected |
| L18 | low | A request that was refused after the backup counted as unknown after a restore | corrected |
| L19 | low | The longest answer was cut to a window size that nobody had named, and the page then advised a setting without effect | corrected |
| L20 | low | If another conversation could not be loaded, a dead piece of an answer stayed on the page | corrected |
| L21 | low | Single carriage returns were changed when a file was saved, without the notice about line ends | corrected |

Three more came from the complete runs after these corrections, not from a reviewer:

| | Severity | What was wrong | State |
|---|---|---|---|
| L22 | high | In every installation made with `pip`, also in the Docker image, two of the six sets of questions could not be read: `pip` puts `__pycache__` beside the two Python files that belong to their documents. Before review 8 the whole page *Evaluation* failed for that reason. The tests ran from the source tree and did not see it | corrected; the CI job for the image now reads all sets and runs the fixed situations **inside the image** |
| L23 | low | When an index was ready, the part *Search* of the workspace was empty until the server had answered once more. What was typed in this moment, or Enter, was lost | corrected: the part is drawn in one go |
| L24 | medium | If that part was drawn again while a search was on its way, the results were written into the old drawing, which nobody sees; if it was drawn a moment after the answer, results of the new index were called old, and the reason why only keywords were searched was missing. Two journeys failed on GitHub because of it | corrected; `late_walk.cjs` tries both orders with a slow connection |

Tests: `tests/integration/test_rc9_late_review.py` (37 of 49 cases fail without the corrections, the others hold what was right before) and `tests/e2e/late_walk.cjs`. Tried by both contexts without a finding: reservations of
costs under 120 random requests that end in every way, twenty that save one file at once, eight approvals of one change at once, pictures of 20 kinds, private keys in 60,000 random texts.

One more context looked at these corrections (`ddb537d..e330e5e`). It reproduced ten mistakes; eight of them (L25, L26, L29 to L34) had been made by the corrections above, wholly or in part, and L27 and L28 were the half that these had left:

| | Severity | What was wrong | State |
|---|---|---|---|
| L25 | high | Strict mode confirmed the opposite of a French, Spanish or Portuguese source ("livré avec batterie" against "livré SANS batterie") if the word for "without" was in capitals, or if an English name such as "proof of concept" stood in the sentence: the correction of L2 looked for one English word only | corrected twice, see L35 |
| L26 | medium | In *Documents*, "Stop" lost the keyboard focus every second while an index was made, because the text of its card changes | corrected: rows and cards are known by their name, not by their first words |
| L27 | medium | A proxy that answered 502 to 524 during the search put the question back into the field while the server went on with it: sent again, it was asked twice (the other half of L4) | corrected: the page asks the server, as after a lost connection |
| L28 | medium | A restore dropped a cost that was unknown at the time of the backup and was learned afterwards, and with it the stop of a provider for which only free requests are allowed (the other half of L7) | corrected |
| L29 | medium | "Since 2024 € 9" was read as 2024 euros, and right answers were graded as wrong: made by the correction of L6. No stored answer has such a sentence | corrected (`rules/4`) |
| L30 | low | While the page looked at one conversation over a slow connection, "Send" in another one did nothing for some seconds | corrected |
| L31 | low | A file name with a line end or a tab at its edge was refused; before, the file was found | corrected |
| L32 | low | In a difference that changes `b` and then renames `a` to `b` and `b` to `c`, the change to `b` was lost; two renames of one file after another were refused | corrected |
| L33 | low | "What is the name of the restaurant?": a restaurant that no source mentions was noticed only as the first word of the answer; "Is the plumber called when …?" was taken for a question for a name | corrected. "What are the names of the lorries?" stays without an answer if the sources only say "trucks" |
| L34 | low | If a model quoted the old file first and gave a function another name, the old file was graded | corrected. No task of the present sets asks for that |

A last context looked at the corrections of L25 to L34 (`e330e5e..de94918`), with 246 sentences, 2,200 answers and 381 differences of its own. It found eight more; L41 and L42 are older:

| | Severity | What was wrong | State |
|---|---|---|---|
| L35 | high | To count the words of both languages (L25) was wrong as well: "Le Forfait Sans Engagement" or "The résumé template uses sans-serif fonts" now confirmed their opposite, as did short headings such as "PRODUIT SANS GLUTEN" before | corrected in another way: which language it is, is **not guessed any more**. The two texts are compared for "sans", "sin" and "sem"; if only one has the word, the statement is not confirmed. Of 130 opposites in that collection the first version confirmed 31, the second 47, this one none; see also L43 |
| L36 | medium | "The bread has the ingredients flour, water and salt" was withheld for "What are the names of the ingredients?" (correction of L33) | corrected |
| L37 | medium | A model that corrected only the indentation of a file got the example after it graded (correction of L34) | corrected |
| L38 | low | "Adults 9 € 6 to 14 years 4 €" and similar lines were read as 6 euros, and "Since 2024 € 9 were due" still as 2024 (correction of L29) | corrected: the other signs of a line, years and ages decide |
| L39 | low | Of "x.txt" and "x.txt ", the wrong one was taken if a line end followed the name (correction of L31) | corrected |
| L40 | low | Of two requests in the same moment, one with an unknown cost could be lost at a restore; from a backup that is newer than the present data, a finished request counted as under way again (correction of L28) | corrected |
| L41 | medium | A question sent while the server starts again behind a proxy stood nowhere any more, and the page did not look again (older; the other half of L27) | corrected: 502 and up are treated as a lost connection |
| L42 | low | The error page of a proxy was shown as text, also to a person who had pressed "Stop" (older) | corrected |

The same context looked once more at what was made of its findings (`de94918..ba2b8af`), with 1,000 new rows. All six points are about the corrections above:

| | Severity | What was wrong | State |
|---|---|---|---|
| L43 | high | Two gaps in the comparison of L35: a passage that names both cases ("Avec badge la porte s'ouvre, sans badge elle reste fermée") confirmed the exchanged one, and Portuguese with the word "do" was taken for English | corrected. Of 689 opposites `e330e5e` confirms 156, this version 25; each of these 25 was confirmed before as well, most exchange two cases of one sentence ([KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md), 16) |
| L44 | high | While one conversation waited for a server behind a proxy, "Send" did nothing in all others (correction of L41) | corrected |
| L45 | medium | A reason that AIRAG gives itself with 503, such as a full disk, was shown as a lost connection (correction of L41) | corrected: only an answer that does not come from AIRAG counts as one |
| L46 | medium | Asked in other words ("Name of the restaurant?"), or with "is called when", an invented restaurant was confirmed (correction of L36) | corrected |
| L47 | low | "Tickets from 9 € 2 days in advance" was read as 2 euros (correction of L38) | corrected |
| L48 | low | In English without small words ("SEM images show 3 cracks") a right answer that leaves out "SEM" is withheld | left on purpose, on the safe side |

Two more came from a failed run on GitHub (`c186aa5`), not from a reviewer. The run failed because the journeys took the message "Index updated" of the step before for the one that they waited for, and searched too early: a mistake of the test, which waits for the
answer to its own click now. It was shown by slowing the index down: the old test fails in the same way, the new one passes. The search for the cause found two mistakes of the page:

| | Severity | What was wrong | State |
|---|---|---|---|
| L49 | medium | In the workspace, if the part *Search* was opened twice over a slow connection, the late first drawing took the results of the next search, and the page went on showing older ones | corrected |
| L50 | medium | The same with *Assistant*: a second assistant, which nobody saw, took the session that was chosen. By the code, a question about marked lines could also begin two sessions (read, not tried) | corrected |

Both have a step in `late_walk.cjs` that fails without the correction.

**Tests for L25 to L48:** 79 new cases in `test_rc9_late_review.py` and eight steps in `late_walk.cjs`. 31 of the cases fail on `e330e5e` and 21 on `ba2b8af`; the others hold what one of the versions had right. The collections of this context (3,274 rows)
were run again on the last state. The 48 stored answers of the real models get the same grades with `rules/4`, and the check of documents gives the same verdict for all 2,599 stored statements.

**These last corrections, from L43 on, were not looked at again**, nor were those for Groq and Cloudflare in [WORK_LOG.md](WORK_LOG.md).

**What this says:** the check of statements and the grading by rules are patterns for language, and every correction of a pattern has had a gap so far. Independent reviews should look there first, with sentences of their own.

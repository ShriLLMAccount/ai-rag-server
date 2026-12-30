# Findings of the internal reviews

Eight separate review contexts look at commit `587336d`, each with one subject. They are part of the same AI-assisted development, and no audit by an outside party. State of each finding: **open**, **corrected** (with a test), **rejected** (with the reason), **limit** (written down).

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
| A1 | high | A failed import with "overwrite" deleted files that had been there before | open |
| W20 | high | "+ File" with the name of an existing file emptied it | open |
| W21 | high | An upload replaced a file of the same name without a question or a copy | open |
| W6 | medium | Two that save at the same moment could both succeed, one lost its text | open |
| C1 | high | The kept draft was deleted when Enter was pressed, not when the server had the message | open |
| C2 | medium | Text typed while changing an earlier question was lost when a setting changed or the page was loaded again | open |
| W23 | medium | Deleting a file did not mention text in the open tab that was not saved | open |
| W22 | medium | Changing one line of a file with Windows line ends changed all of them | open |
| W1 | medium | Of two differences for one file in one answer, the first was silently lost | open |
| R1 | high | A milestone stayed "shown" after its change was taken back | open |
| V1 | high | A restriction of two halves counted as verified when only the first was looked at | open |
| T2, T3 | medium, low | Tasks did not show a proposal that a run left behind, nor waiting things behind 40 newer ones | open |
| G2 | high | "Commit the ticked files" with all ticked also committed files that were never shown | open |
| G1, G3 | medium, low | Names with blanks were cut, and names were read as patterns, so another file could be committed | open |
| C4 | medium | *Stop* before the first word did not end the request | open |
| C5 | medium | Deleting a conversation did not end its running answer | open |
| C3 | medium | While an answer arrives, choosing another conversation changed only the address | open |
| C6 | medium | Attachments outlive their conversation without a word | open |
| T1 | medium | A TAR with a file name that is not UTF-8 made the project unusable | open |
| D1 | medium | UTF-16 text was refused as binary, against the documents | open |
| W24, A2, W5, W7, W2, W4 | low | Conflict dialog about one's own save; "keep existing" refused the archive; odd names; moving a folder into itself; a difference that renames; `a.py` and `./a.py` | open |
| – | unconfirmed | Automatic title over a rename; search and umlauts; export without earlier versions; tree cut at 5,000; files left staged by a failed commit | open |

## 3. Memory, search, web research

| | Severity | What was wrong | State |
|---|---|---|---|
| R3-1 | high | A file given along was cut into pieces before secrets were blacked out: a private key across a cut was sent in part | open |
| R3-2 | medium | The approval of a web search could be used more than once | open |
| R3-3 | medium | Titles of web pages, written by strangers, stood in the text of the user and in notes of the application | open |
| R3-4 | medium | A summary counted an answer of a notebook that had not arrived yet, so it was never sent later | open |
| R3-5 | medium | A long entry of the project memory never went along, without a word | open |
| R3-6 | medium | The check of answers knows denials in English only, and called the opposite confirmed in other languages | open |
| R3-7 | medium | The title of a web page was markup in an exported conversation | open |
| R3-8 | low | A file given along that is not indexed was shown as deleted | open |
| R3-9 | low | The preview of a question asked the local reranking model, against its own words | open |
| R3-10 | low | A huge number in the answer of a reranking model broke the question off | open |
| R3-11 | low | An entry of the memory that was edited stayed out of date | open |
| R3-12 | low | Entries in other scripts than Latin were never chosen by shared words | open |
| R3-13 | low | The text of an attachment could close its own frame | open |
| R3-14 | low | Passages that did not fit were left out without a note | open |

## 6. Privacy and security

No access to the data of another user was found.

| | Severity | What was wrong | State |
|---|---|---|---|
| S1 | high | Deleting a folder with more than 5,000 folders in it kept no copy, against the promise | open |
| S2 | high | Blacking out private keys took quadratic time: one normal user could stop the server for everybody | open |
| S3 | high | A question with thousands of invented codes did the same through one search per code | open |
| S4 | medium | A workbook of 2 KB could become 250 MB of text | open |
| S5 | medium | A table within a table was read twice, at each level | open |
| S6 | medium | No limit for processes that read documents at the same time | open |
| S7 | medium | A picture with a small defect was sent with its place and time, against the promise | open |
| S8 | medium | Switching off a user did not end their running work | open |
| S9 | medium | Normal users saw budgets, prices and use of the installation in two lists | open |
| S10 | low | A key in the address of a provider was accepted and shown | open |
| S11 | low | A message with thousands of `>` could not be displayed | open |
| S12 | low | Wrong types gave an internal error instead of a refusal | open |
| S13 | low | A number with 309 digits ended the check of an answer | open |
| – | unconfirmed | Specifications are read again at each call; the daily limit of a search service is shared by all users; no limit of reviews per user | open |

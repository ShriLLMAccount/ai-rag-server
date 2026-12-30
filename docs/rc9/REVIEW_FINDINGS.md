# Findings of the internal reviews

Eight separate review contexts look at commit `587336d`, each with one subject. They are part of the same AI-assisted development, and no audit by an outside party. State of each finding: **open**, **corrected** (with a test), **rejected** (with the reason), **limit** (written down).

## 1. Costs and connections

| | Severity | What was wrong | State |
|---|---|---|---|
| F1 | high | An evaluation said "no request costs money" although a paid embedding model was used; its limit did not cover embeddings | open |
| F2 | high | "One request at a time" ended after four minutes, also while an answer was still arriving | open |
| F3 | medium | A token number that is missing counted as zero | open |
| F4 | medium | A cost of zero counted as free although the same answer named a cost at another company (own key at OpenRouter) | open |
| F5 | medium | After a free provider was deleted, its conversations used a paid replacement | open |
| F6 | medium | Creating another entry with the same key lifted the stop of the account | open |
| F7 | medium | A paused evaluation went on after the rule about costs had changed | open |
| F8 | medium | With a budget, an old price was used if the list could not be fetched | open |
| F9 | medium | What is held against a budget could be less than the request can cost | open |
| F10 | low | A cost that cannot be read counted as "said nothing"; a huge number broke the answer off | open |
| F11 | low | A provider test that waits for its turn was sent although the provider had been switched off | open |
| F12 | low | `airag try` did not notice offline mode or a switch-off while it works | open |
| F13 | low | `airag eval run` records its requests as those of the server | rejected: the command sets its own name (`cli._ctx`); the test of the reviewer did not go through it |
| F14 | low | Four sentences in the documents and the interface did not match | open |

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

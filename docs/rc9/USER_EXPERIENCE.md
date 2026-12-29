# RC9: the interface

What a user can do in the browser, what is stored where, and what was looked at in a real browser. The workspace for code has its own page,
[DEVELOPMENT_WORKSPACE.md](DEVELOPMENT_WORKSPACE.md); what a project remembers is in [PROJECT_MEMORY.md](PROJECT_MEMORY.md).

## Conversations

| Action | What happens |
|---|---|
| Find | The search looks in titles and in all current messages of your conversations and shows the place. It runs on the server; nothing leaves it. |
| Pin, rename, move to a project, export, delete | In the menu "…" of the conversation. A conversation that is moved never becomes less confidential than it was, and code sessions stay in their project. |
| Change a question | The question is changed in its place. It and everything after it are **set aside**, not deleted: an answer to the old question must not look like one to the new question. "Earlier versions" shows them. If the new question is refused, everything stays as it was and the text stays in the field. |
| Ask again | The same for the last question. A service that charges, or an answer of which nobody knows whether it was completed, is asked again only after a confirmation. |
| Continue from here | A new conversation with the messages up to that place. The old one stays unchanged. |
| Stop | Ends the answer. What had arrived is kept and marked as interrupted. |
| Delete a message | The answer to a question goes with it. |
| Preview | Shows word for word what a model would be given, and how the room of the model is used. Nothing is sent for it. |
| Summary | On request, a model summarizes the first part of a long conversation. The summary is sent instead of those messages. It can be read, corrected and removed; the messages stay. It is never made automatically, because it is a request to a model. |
| Files | Choose, drop or paste. Pictures and text files open in a preview. If the chosen model cannot see pictures, that is said before anything is sent. |

**Text that was not sent** is kept per conversation in the tab (`sessionStorage`), survives a reload, and is removed when you sign out.
**A lost connection** does not end an answer: it is written on the server. The page asks for its state again, with growing pauses, and never sends the question a second time.

### What an answer is based on

Below each answer: "Based on: 2 passages from documents, 1 entry of the project memory and the model's own knowledge". This is what the model **was shown**,
which the application knows. Whether it kept to that is a different question; the check of statements against sources ("Details") is for that.
Possible parts: documents, source code, attached files, excerpts from the web, project memory, a summary of earlier messages, the model's own knowledge.
Answers of the built-in simulation are marked "Simulated: no real model was asked", answers of the application itself "No model was asked".

### Markdown

Headings, lists, tables, quotes, links, code with colours and a copy button, and formulas (`$…$`, `$$…$$`, `\(…\)`, `\[…\]`). Formulas cover fractions, roots, powers and
indices, sums and integrals, Greek letters, common operators, matrices and cases. What is not known is shown as it was written. They are drawn by the
browser (MathML); large brackets and signs only grow with a font for formulas on the device of the reader.

## Looked at in a browser

`tests/e2e/chat_walk.cjs` goes through all of the above in Chromium, including a phone (390×844). See [ACCEPTANCE_TEST_REPORT.md](ACCEPTANCE_TEST_REPORT.md).

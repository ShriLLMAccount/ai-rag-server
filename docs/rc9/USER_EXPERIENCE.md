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

## Documents

A page of its own (**Documents**) for everything that a project can be asked about: files added there and files of the workspace.

| What | How |
|---|---|
| Add | Several files at once, chosen or dropped, each with its progress. One that is refused does not stop the others. The index is brought up to date afterwards; text only goes to an embedding model outside after your agreement, as before. |
| Same content | Is not stored a second time; the name of the one that is there is shown. The list can show all documents with the same content. |
| Same name, other content | You are asked: a new version, or both. A new version takes the place of the old one, never with less protection, and answers that used the old text say that it changed. |
| What was read | Read, read in part (with what is missing, for example pages of a PDF without text), not read (with the reason and what can be done), waiting. |
| Look inside | The file, and the passages as a search and a model see them: divided, with page, lines, sheet and rows, passwords and keys replaced. |
| While it runs | Number, present document, **Stop**. What is done stays, the next run goes on from there. |

**What can be read** is listed on the page with what is kept and what is lost. New in RC9: XLSX (sheets, row numbers, dates, results of formulas), PPTX (slides, notes), notebooks (cells),
headings, tables and footnotes of DOCX, and the names of the columns in every passage of a table. ZIP archives and Git repositories are imported in **Code**.

**Files are treated as hostile.** PDF and Office files are read in a process of their own that gets nothing of the server's environment, cannot write files, and has limits for time (60 s) and memory (1 GB).
Unpacked sizes are limited, declarations of XML entities are refused, macros and formulas are not run.

**Long questions.** A question that does not fit into the window of the model is refused before anything is sent, and stays in the input field.

**Pictures.** The application never says that it has seen a picture: only a model that accepts pictures gets it, and otherwise the message says that it was left out. Text in pictures is not read
(no text recognition is built in: it would need a large extra program that reads untrusted pictures; save a scan with a text layer instead). Place, time and device that a phone writes into a photo
are removed before the picture is sent to a model; the orientation stays. A picture that is damaged or built in an unusual way is not sent, because nothing could be removed from it for sure.

## With the keyboard, in small windows, without a connection

The internal review of the interface used it only with the keyboard, at 200 % zoom, and with a connection that breaks. What holds since then:

* **The place is kept.** Many parts of a page are drawn again when something changes. The control that had the focus gets it back in the new drawing (`focus.js`), but only if it is certainly the same one: a key pressed again
  must not hit "Delete" of the next row. If it is gone, the part around it gets the focus. After a dialog the focus is back at what opened it, and a link to another page leads to the heading of that page.
* **Arrow keys** move in the tree of files (left and right close and open folders) and in tabs; each is one stop for the Tab key.
* **A question before something is lost** begins at "Go back", and an Enter key that is still held down does not answer it.
* **Low windows** (a laptop at 200 %, a phone on its side) become one page that scrolls, like narrow ones, with the text field at the bottom.
* **An answer that is being written** moves the page only if its end is in sight. A screen reader hears the complete answer once, not every piece of it.
* **What could not be loaded** is said in its place, with *Try again*; without a connection it is tried again by itself. A page never says "No project yet" because the server did not answer.
* **Forms** say what is wrong beside the field. A review that was begun, and a remark beside a decision of the agent, are there again after a look at another page (until the page is loaded anew).
* **Contrast**: every pair of text and background has at least 4.5 to 1 in both themes, borders of fields 3 to 1. A test calculates it from the colours.
* **Copy** works over plain http too, where browsers forbid it to a page: the text is shown, chosen, for Ctrl+C.

Not tested: real screen readers, Firefox and Safari, touch screens. `tests/e2e/usability_walk.cjs` repeats all of the above in Chromium.

## Looked at in a browser

`tests/e2e/documents_walk.cjs` goes through the documents, `tests/e2e/chat_walk.cjs` goes through all of the above in Chromium, including a phone (390×844). See [ACCEPTANCE_TEST_REPORT.md](ACCEPTANCE_TEST_REPORT.md).

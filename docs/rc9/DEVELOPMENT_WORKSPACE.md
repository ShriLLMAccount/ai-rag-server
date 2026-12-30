# RC9: the workspace for code

## The decision about the editor

Three ways were compared:

| Way | For | Against |
|---|---|---|
| Monaco | The most functions | Several megabytes, web workers, poor on phones and with screen readers; the page forbids scripts from elsewhere and would have to be opened for workers |
| CodeMirror 6 (MIT) | Good quality, moderate size, works on phones | It is published as many modules that have to be bundled. This project has no build step and no third-party JavaScript: every file that a browser gets can be read in the repository. A bundle would be the first thing in it that nobody can review, and would need Node for every update |
| Improve the present editor | Keeps both properties; a plain text field works with every keyboard, screen reader and phone | No folding, no several cursors, no suggestions while typing |

**Chosen: the present editor, improved.** What was missing for daily work were functions around the text (find, replace, undo over buttons, comparing, asking about lines), not the ones that need a large editor.
If folding or several cursors turn out to be needed, `frontend/static/js/editor.js` is the only file that knows how text is edited (constructor, `text`, `select`, `onChange`), so that CodeMirror could take its place.

## What it can do

* **Files:** tree, find a file by name, create, rename, move, upload, import and export a ZIP archive, delete with a way back (a deletion is kept as an applied patch; what is too large for that is only deleted after an extra confirmation).
  *New file* and *Upload* never replace a file by themselves: the page asks, or the request ends with 409. An import is unpacked beside the project first. If it is damaged, or a file
  cannot be written, the project is as it was. "Keep existing files" imports the others and lists what was kept.
* **Editor:** several files in tabs, colours (up to 300,000 characters), line numbers, find and replace with patterns, go to a line, undo and redo for typing *and* buttons, indenting, comments. Windows line ends are kept.
* **Comparing:** with the saved file, with the last commit, between commits; below each other or side by side.
* **Git:** branch and number of changes in the bar; status, commit of exactly the ticked files (names, not patterns), branches, history of the project and of a file, what a commit changed.
* **Patches:** a proposal of a model can be accepted whole or for some of its files; the others wait as a proposal of their own. An applied patch can be reverted as long as nobody changed the files since.
* **Commands:** a command is shown with its image, network and limits, runs in the sandbox only after an approval of exactly this command on exactly this content, can be ended, and stays in the history. Paths with lines in its output open the file there.
* **Questions:** "Ask" gives the assistant the selected lines or the file. The answer shows them as a source.
* **Read only:** a switch per project. Nothing changes files then: not the editor, not a patch, not Git, not a command, not an agent's result.
* **Search** in the text (word for word or with a pattern) and in the index.

| Keys | |
|---|---|
| Ctrl+S | Save |
| Ctrl+F, Ctrl+H, F3, Shift+F3 | Find, replace, next, previous |
| Ctrl+G | Go to a line |
| Ctrl+Z, Ctrl+Y | Undo, redo |
| Ctrl+/ | Comment lines |
| Tab, Shift+Tab | Indent. **Escape, then Tab** leaves the field with the keyboard |
| Ctrl+P | Find a file by name |

On a Mac, Cmd takes the place of Ctrl.

## What protects your own work

* Text that was not saved is kept in the tab, survives a reload, and is removed when you sign out. Leaving the page asks first.
* Saving a file that was changed elsewhere in the meantime is refused. A dialog shows the difference; you choose.
* A patch only fits the content for which it was made. If a file changed since, it is refused.
* Nothing that a model writes is applied or run by itself, and there is no terminal of the host. That was so before and did not change.

## Limits

No folding, several cursors, suggestions or language servers. Colours come from a small highlighter that does not know every language. A text field gets slow with very large files (several megabytes); files above 5 MB cannot be edited here.
The history of undoing ends when the file is closed. Partial acceptance works for whole files, not for parts of a file.

## Evidence

`tests/integration/test_rc9_workspace.py` (rules on the server), `tests/e2e/code_walk.cjs` (Chromium: editing, find and replace, undo, going to a line, comparing, partial acceptance, conflict, questions about lines, reading only, 1440×900 to 390×844).

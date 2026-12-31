# Acceptance test report

What was tried from beginning to end, with what, and what that shows. The test is `tests/e2e/test_acceptance.py`; its steps are in `tests/e2e/acceptance_walk.cjs`.

```
docker build -t airag-sandbox:latest sandbox/
.venv/bin/python -m pytest -q tests/e2e/test_acceptance.py      # about 80 seconds; needs Docker, Node, Playwright and Chromium
```

## What is real in it, and what is played

| Part | In this test |
|---|---|
| Application | Real: the program itself (`airag serve`) as a process with its own data directory. It is killed (`SIGKILL`) and started again in the middle |
| Browser | Real: Chromium without a window, 1440x900, 1366x768, 1024x768 and 390x844. Every page is searched for text that belongs to a program (`null`, `undefined`), for a page that is too wide, for errors in the console and answers with status 5xx |
| Data of the older version | Real: written by the code of 0.1.0rc8 itself (`tests/fixtures/rc8_data/make.py`), once as a data directory and once as a backup |
| Sandbox | Real: containers of `airag-sandbox`, without network |
| Git, files, archives, documents | Real |
| **Models** | **Played.** Three small servers on this computer speak the protocol of OpenAI-compatible servers and give fixed answers. Nothing here says how good a model is |
| Provider outside | An address that does not exist (`inference.example.invalid`). The test shows that it gets no request, not that a provider outside works |
| People | One user. Several users and their separation are the subject of `tests/security` |

The evaluation shows the played servers as *Real model, your own machine*. It cannot know better: to the application they are servers of the owner. Its own simulated provider is labelled as simulated.

## Journeys

All 23 steps passed: development container (AMD64, Python 3.13) and GitHub Actions (`ubuntu-24.04`, AMD64). The commit is named in [RC9_READINESS_REPORT.md](RC9_READINESS_REPORT.md).

| | Journey | What the test checks | Level |
|---|---|---|---|
| A | General conversation | Asked twice, renamed, all of it there after a reload | browser |
| B | Documents and citations | Two files uploaded; strict answer; the citation opens the passage of the right file | browser, played model |
| C | Project from a ZIP file | An archive with `../` is refused as a whole and leaves nothing; the good one is imported, opened, indexed and searched | browser |
| D | Edit, difference, revert | Edited in the browser, difference in Git, a proposed change approved and applied, and reverted to the exact text of before | browser; the proposal itself is made with a request |
| E | Specification to plan | Text with milestones is imported; a milestone becomes a plan with numbered requirements; the project is unchanged | browser, played model |
| F | Changes and evidence | Plan, tests and change are decided one by one; tests run in the sandbox; "4 of 5 requirements are verified" names the one without a test; only the last approval writes into the project | browser, real sandbox, played model |
| G | Two reviewers | Two providers review, then judge each other; an invented quotation is marked; agreement is not called proof | browser, played models |
| H | Another provider | The second one gets the whole conversation; answers of the first one stay and keep its name | browser, played models |
| I | Interrupted run | Killed while the model works: the request is not repeated by itself; the run waits and goes on after *Continue* | browser, real process |
| J | Restart | Messages, state of a run and its open approval, embedding model, provider of the conversation and the session are the same | browser, real process |
| K | Backup of RC8 | `airag backup restore` into an empty directory, opened with this version: conversation and files are there | browser, command line |
| L | Upgrade from RC8 | First start on data of RC8; a run that waited for an approval in RC8 is finished here; a provider outside waits for a decision about costs | browser |
| M | Research by hand | An excerpt is entered; the answer names it as a source from the web, copied by the user; nothing is fetched | browser, played model |
| N | Separate embeddings | Vectors come from one server, answers from another; neither gets a request of the other kind | browser; requests counted at the servers |
| O | Evaluation twice | 29 scenarios with the same fingerprints; the comparison says "exactly the same" | browser |
| P | Two reports | Two sets of answers beside each other with intervals, what got worse and what got better | browser, played models |
| Q | Quota used up | Exactly one request, the time to wait is shown, the text stays, the other provider gets nothing | browser; requests counted |
| R | Not supported | A program as a document, a path outside the project, a command with another image: each is refused with its reason | browser and requests |
| S | Everything outside switched off | The provider outside is refused before a request, the local one goes on | browser |
| T | Permission taken away | In the middle of a run: the provider gets nothing more; the run stops and says why | browser; requests counted |

## What it found

Each of these was corrected and has a test:

* Reading a run in the moment in which it ends was an internal error, because its working copy is cleared away meanwhile. RC8 had this as well.
* A command with a setting that does not exist was accepted, and the setting ignored.
* What was typed into the search of the workspace was lost when an index was ready. The first correction repeated the search by itself and so sent the question again, also to a model outside; `provider_walk.cjs` found that in CI.
* At 1024 px the menu broke into two lines; on a phone the list of conversations took half of the screen.

## What it does not show

* How good any model is: see [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md) for two small real models.
* That a provider outside works. No account was used, and no request was sent to one: see [PROVIDER_COMPATIBILITY.md](PROVIDER_COMPATIBILITY.md).
* Browsers other than Chromium, a screen reader, a real phone, the computer of the owner, days of operation: see [OWNER_TEST_CHECKLIST.md](OWNER_TEST_CHECKLIST.md).

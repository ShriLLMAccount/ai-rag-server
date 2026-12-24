# Known limitations of RC5

Limits from earlier versions still apply: [../KNOWN_ISSUES.md](../KNOWN_ISSUES.md), [../rc4/KNOWN_LIMITATIONS.md](../rc4/KNOWN_LIMITATIONS.md) (its two examples
"students half of that" and "plot 12" are corrected).

## Coding agent

1. **The model decides how good the code is.** The application can refuse unusable answers, run tests and ask for corrections. It cannot turn a weak
   model into a good programmer. Measured with small local models only: [CODING_EVALUATION.md](CODING_EVALUATION.md).
2. **"Tests passed" means that these tests passed.** If the project's tests do not cover the mistake, a wrong change has passed tests all the same. The page says next to it what the tests show. The evaluation counts how often this happens.
3. **Python is understood best.** Symbols, imports and calls come from the syntax tree for Python and from patterns for JavaScript, TypeScript, Go, Rust, Java and others.
   Weakened tests are compared exactly in Python and by counting in JavaScript, Go, Rust and Java. Checks for removed definitions are exact only for Python; syntax checks for
   Python, JSON and TOML. Methods of TypeScript classes are listed as functions.
4. **Test results are read in detail for pytest and unittest.** For other tools the exit code decides, together with the numbers in their summary (node, jest, vitest, mocha, go, cargo,
   ctest, maven). A test that silently disappears may then go unnoticed. Output in a form that is not known counts as *not verified*.
5. **No dependencies are installed.** The sandbox has no network. What the tests need must be in the sandbox image (`sandbox/Dockerfile`).
6. **One run works at a time** by default. Two runs on the same project do not see each other's changes; the second to finish is told about files that changed.
7. **Changes are text.** Binary files are copied and can be deleted, not created or changed. Renaming is a deletion and a new file.
8. **Projects of more than 20,000 files or 300 MB are refused**, and every test run copies the project once.
9. **Instructions hidden in project files** are marked as data, but a model can still follow them. They can only lead to a proposal that you see. Read changes to build files, CI
   files and scripts with special care: accepting them means that somebody will run them later.
10. **Reviews by models** find some mistakes and invent others. The application only proves that a quoted line exists, not that the criticism is right.
11. **Token numbers are estimates** where a provider reports none, about 4 characters for one token. Code can need more.
12. **Notebook runs need a person for each request.**
13. **Several installations on one Docker engine disturb each other**: at its start each removes sandbox containers it does not know. Use one engine for one installation.

## Grounded answers

14. Two kinds of statement are still judged wrongly and are kept as expected failures in `tests/unit/test_grounding_rc5.py`: a word that is a name and a measure at once ("How long is
    the long course?"), and a relative amount written out with its object ("four times as much as black and white pages").
15. Strict mode is experimental and labelled so. It hides many right answers.

## Evidence

16. Benchmark tasks are small and invented, and were written by the same author as the agent. Real projects are larger and less tidy.
17. No external provider, notebook service, GPU or the target laptop was used. All times are from a cloud container with four virtual CPUs.

## Added after the engineering review

18. **A cancel in the moment in which a review starts** ends the review, but one request that had already begun is still sent.
19. **A long specification does not fit into a small context window.** The parts that share words with the task are chosen by simple rules, everything that is missing is named, and the model
    can ask for it. Whether it asks is up to the model.
20. **Recognition of secrets follows patterns.** A password in ordinary words ("the password is blue horse") is not recognised in a task or file.

## Designed, not built: documentation research

A model often needs to know how a library works. The design, if the owner wants it later:

* **Off by default**, switched on by an administrator, and then chosen for each project. Never for `sensitive` and `local_only` projects.
* A **list of allowed hosts** (for example the documentation sites of the used languages) kept by the administrator. No search engine, no crawler, no following of links to other hosts.
* The model can only **ask** for a page (`request_page(url, reason)`). A person sees the address and allows it once, as with commands. The address could otherwise carry
  project content to the outside.
* The application fetches it with the existing HTTP limits (size, time, no redirects to other hosts, no private addresses), stores text, source and time, and treats it like every other
  untrusted document.
* What was used is listed in the report of the run.

It was left out because the agent works without it, each part needs its own security tests, and a page that a person saves into the project (or its knowledge base) serves the same purpose today.

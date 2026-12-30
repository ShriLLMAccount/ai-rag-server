# Known limitations of RC9

What RC9 does not do, or does only partly, and what nobody has tried. Limits from before that still hold: providers, answers and notebooks in [../rc8/KNOWN_LIMITATIONS.md](../rc8/KNOWN_LIMITATIONS.md),
installation and backup in [../rc7/KNOWN_LIMITATIONS.md](../rc7/KNOWN_LIMITATIONS.md), search and the coding agent in [../KNOWN_ISSUES.md](../KNOWN_ISSUES.md).

## Never tried for real

1. **No provider outside was ever contacted**: Gemini, OpenRouter, Groq, Cloudflare, search services. Their adapters follow the documentation and were tested with servers that imitate it. For Groq and Cloudflare only excerpts of a search engine could be read, not
   the pages themselves ([PROVIDER_COMPATIBILITY.md](PROVIDER_COMPATIBILITY.md)).
2. **The computer of the owner.** Everything ran on rented machines. Speed, memory under load, heat and days of operation there are unknown.
3. **Real models above 2 billion parameters** in this version. Two small ones were measured ([EVALUATION_RESULTS.md](EVALUATION_RESULTS.md)). No graphics card and no TPU was used; the numbers of `airag_fit.py` are estimates.
4. **Screen readers, browsers other than Chromium, a real phone.**
5. **Files of real Office programs.** XLSX and PPTX were tested with files that were made for the tests.

## Money

6. **AIRAG cannot guarantee that nothing costs money.** It relies on lists and numbers of the provider, which can be wrong, late or missing. Only the settings of the account at the provider decide: no credit, no billing, or a spending limit there.
7. A cost that a provider reports later than with the answer is never seen. An answer without a cost counts as unknown, not as free, and stops a provider with *only free* after a few of them.
8. Prices of providers without a list have to be entered by hand and grow old.
9. Two installations with the same key do not know of each other.
10. The switch for connections controls AIRAG and nothing else: not the browser, not Docker when it builds an image, not other programs. In a sandbox container there is no network at all.

## Conversations, memory, research

11. Formulas: common notation only, no macros.
12. A summary of a long conversation is written by a model and can leave out what mattered. The complete conversation stays, and the page says that a summary was used.
13. Memory entries are chosen by words that they share with the question. An entry in other words can be missed.
14. Whoever types an excerpt from the web decides that it is right. AIRAG names the source; it does not open pages and cannot check them.
15. Text from documents or the web can contain instructions for the model. It is marked as data, which lowers the risk and does not remove it. A model can do nothing without an approval; a wrong answer is possible.
16. The check of statements against sources (*Strict*) compares words, names and numbers. It is experimental, withholds many right answers and does not prove that an answer is right. It does not notice
   exchanged roles ("A calls B" for "B calls A"), two cases of one sentence that are mixed up ("with a card 2 euros and without 9 euros"), a condition that is left out ("unless", "if"), MB for Mb, or 1.500 read as one and a half. Nor does it notice a thing from the question that is put in the place of what the source speaks of, if the
   rest of the sentence matches: a small real model answered "The restaurant at the quay stops when the wind is stronger than 17 metres per second". For questions that ask for a name this is refused now; in general it cannot be told from another word for
   the same thing. The usual words for "not" of German, French, Spanish, Italian, Portuguese, Dutch, Polish, Russian and the
   Scandinavian languages are known; other denials in these languages, and all other languages, are not. "sans", "sin" and "sem" are also names and abbreviations ("Open Sans", "SEM images"): if only the source or only the answer has such a word, the answer
   is withheld outside of plain English, even if it is right.

## Development

17. No folding of code, no several cursors, no language server, no terminal of the host (the last one on purpose).
18. A part of a file cannot be accepted, only whole files of a change.
19. A long specification is divided at its headings. That its milestones work together is only shown by the tests of the project.
20. "Verified" means: a named test that failed before the change passes after it. Tests can be wrong, and tests and change often come from the same model. The page says so.
21. Reviews: nothing is known about the quality of findings with real models. Agreement between models proves nothing.
22. An answer of a remote worker or notebook that arrives after the application ended is not collected later.
23. The search in conversations ignores upper and lower case only for the letters A to Z. The export of a conversation holds what is valid now, without earlier versions of a question.

## Search

24. Reranking is experimental and off. On the invented test set it brought little ([EMBEDDING_AND_RERANKING.md](EMBEDDING_AND_RERANKING.md)).
25. No text recognition in pictures and scanned pages; such a document is listed as *no text found*.

## Evaluation

26. 14 questions with documents and 29 scenarios are few. Intervals are wide, and the page shows them.
27. All sets that come with AIRAG have been looked at and used during development. None of them is unseen.
28. Grading works with rules and makes mistakes: a right answer in other words is called wrong, and a wrong one that names the right fact can pass. A person can overrule it; both grades are kept. The comparison of two runs says whether a difference can be chance; with 14 questions, only large ones cannot.
29. A server of your own that gives prepared answers is shown as a real model, because AIRAG cannot see the difference.

## Operation

30. One process, one computer, SQLite. Users are separated from each other, but there are no groups and no shared projects.
31. There is no way back to RC8 with data of RC9 except the backup from before the upgrade. `./airagctl upgrade` makes it.
32. Providers in the cloud that were set up with RC8 get no request until an administrator has decided about costs once. `airag upgrade --dry-run`, `airag preflight` and the page of the provider say so.
33. The daily limit for questions to a search service holds for the whole installation, not for each user. There is no limit on how many reviews a user can start; each has its own budget.
34. Two places are slow with very large input: the list of specifications reads every text again, and a single paragraph of about 80 KB takes the page noticeable time to draw.
35. A file whose name is not UTF-8 or has a control character is listed by *Git*, but cannot be committed there. Rename it, or use git on the server.

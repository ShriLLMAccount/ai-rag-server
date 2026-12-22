# Known limitations of RC4

> **Update 2026-12-22 (RC5):** the two examples in point 2 ("students half of that", "plot 12") are corrected for the general case; what is
> left of them, and the limits of the agent, is in [../rc5/KNOWN_LIMITATIONS.md](../rc5/KNOWN_LIMITATIONS.md).

Limits that existed before and still apply are in [../KNOWN_ISSUES.md](../KNOWN_ISSUES.md). How often the limits below
matter is measured in [EVALUATION_RESULTS.md](EVALUATION_RESULTS.md).

## Grounding

1. **"Confirmed" means consistent with a passage, not true.** The document can be wrong or out of date without saying so.
2. **The check compares facts and words; it does not understand them.** Of statements built to deceive (the right words, one
   wrong detail) about new documents, 14 of 85 passed when the third reviewer tried them and 17 of 121 when the fourth did, each on the first run; right ones
   were withheld in 21 of 110 cases. See [INDEPENDENT_REVIEW.md](INDEPENDENT_REVIEW.md). Known
   examples that still pass: "Students pay 60 euros" where the document says "members pay 60 euros, students half of that", and
   "plot 12 is free" next to "Plot 7 is free from March; plot 12 has been given away". An answer that is true but beside the point passes
   if it shares enough words with the question. A value can be confirmed for the wrong thing if the question names that thing and the passage
   does not ("a consultation costs 29.50 euros" from a table of monthly plan prices); a rule against it withheld more right answers than
   wrong ones.
   The check withholds correct answers that are worded very differently from the source or that need common knowledge ("midnight falls
   into the quiet hours"). The same goes for questions in other words than the documents ("pick up" / "lift", "put under" /
   "anaesthesia"): the answer says that it cannot be confirmed, and the passage the model used stands first in the details.
3. **Strict mode depends on the model more than on anything else.** The application can stop a wrong draft; it cannot turn
   it into a right one.
   **Strict mode hides many right answers.** On held-out questions that the documents do answer, it declined 88 of 122 with a model of 1.7B
   parameters and 26 of 43 with one of 3B. Of the right drafts of these models it showed 19 of 31 and 9 of 26. Larger models were not measured.
4. **English only.** Stop words, number words, units, wordings of refusal and most patterns are English. Other languages
   are answered in assisted mode; strict mode will withhold more there. Not measured.
5. **Conflicts** are found only between numbers for the same thing. Contradictions in words are not detected.
6. **Calculations** are confirmed only if they are written out in the answer and the inputs stand in the sources. Totals
   and averages the model states without the calculation are withheld.
7. **Images** are not checked. If the answer rests on an attached image, strict mode withholds it.
8. **Instructions hidden in documents** are recognised by wording ("note to AI assistants", "ignore previous …"). Such lines
   are no evidence, but the model still reads them. A cleverly worded one passes. Answers in assisted mode can follow it.
9. **Assisted mode does not remove anything.** It marks statements; whoever ignores the marks is no better off than before.

10. **Old answers keep their excerpts.** Deleting a document removes it from search, not from the answers that quote it. Delete
    the conversation as well if the content must go.

## Retrieval

11. The keyword ranking uses word statistics of the **whole database**, not of one project. A word that is common in one
    project is rated as common in all of them. This affects order, never access.
12. Vector search compares with every chunk. That is fast enough up to about 100,000 chunks
    ([PERFORMANCE_RESULTS.md](PERFORMANCE_RESULTS.md)) and needs memory in proportion.
13. The default hash vectors match characters, not meaning. Since RC4 they only fill up keyword results. A question in
    other words than the document needs an embedding model.
14. No OCR, and tables in PDF files lose their columns. An answer from such a table cannot be tied to its column.

## Models and providers

15. No external provider, notebook platform, GPU, TPU or physical target machine has been used. See
    [MODEL_COMPATIBILITY.md](MODEL_COMPATIBILITY.md).
16. The first word of an answer waits until the model has read the prompt. On four CPU cores this takes several seconds
    for a prompt with sources; in strict mode the text appears only when the draft is complete and checked.

## Evaluation

17. The questions are synthetic, in English, and written by agents of the same kind as the one that wrote the code. The
    automatic grading has known error types (EVALUATION_METHODOLOGY.md). Real documents are messier.
18. Only small models (1.7B and 3B, 4-bit) were measured. Nothing here says how a 30B model behaves.

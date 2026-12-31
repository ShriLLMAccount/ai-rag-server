# Retrieval and answers: quality

Frozen commit `9b72d87`. Findings CLAUDE-052 to CLAUDE-067, CLAUDE-108 to CLAUDE-110, CLAUDE-112 and CLAUDE-113 in [FINDINGS.md](FINDINGS.md). Three things are measured separately, because they can fail separately:

1. **Does the search find the passage?** No language model takes part.
2. **Does the evidence check tell right statements from wrong ones?** A scripted "model" writes known statements; no language model takes part.
3. **What does a real small model answer with all that?**

## The collection and the rules

A new collection was written for this review and frozen with its scoring rules **before** the application saw it (`review/rc10a/rag/corpus`, checksum in `FREEZE.txt`):
20 documents with 40 questions for development and 48 documents with 138 questions as a held-out set, 117 of them answerable and 21 not. The application was not tuned, and the held-out search was run once for each embedder.
Categories, each with 7 to 9 answerable questions in the held-out set, include tables, money, dates, negation, sibling names, conflicting and outdated documents, code, several documents, paraphrases, German, French and Spanish.
A result counts only if the returned passage contains the evidence itself, not merely the right file.

**Limits.** The documents are invented, small, clean and written by one author, a language model. The numbers compare settings and show weak points. They do not predict the quality with real files.
Totals have wide intervals; a single category is a hint.

## 1. Search

### Held-out set, 117 answerable questions

| Search | in the first result | first 3 | first 5 | 95 % interval, first 5 | recall@5 | all evidence in 5 | MRR | right document in 5 |
|---|---|---|---|---|---|---|---|---|
| Keyword | 69/117 (59 %) | 92/117 (79 %) | 98/117 (84 %) | 76–89 % | 0.821 | 94/117 (80 %) | 0.696 | 108/117 (92 %) |
| Built-in hash vectors alone | 46/117 (39 %) | 65/117 (56 %) | 78/117 (67 %) | 58–75 % | 0.636 | 71/117 (61 %) | 0.5 | 92/117 (79 %) |
| Hybrid with hash vectors (the standard setting) | 69/117 (59 %) | 92/117 (79 %) | 98/117 (84 %) | 76–89 % | 0.821 | 94/117 (80 %) | 0.696 | 108/117 (92 %) |
| Real embedding model alone | 76/117 (65 %) | 98/117 (84 %) | 103/117 (88 %) | 81–93 % | 0.861 | 98/117 (84 %) | 0.75 | 108/117 (92 %) |
| Hybrid with the real embedding model | 79/117 (68 %) | 99/117 (85 %) | 104/117 (89 %) | 82–93 % | 0.872 | 100/117 (85 %) | 0.767 | 111/117 (95 %) |

### Development set, 35 answerable questions

| Search | in the first result | first 3 | first 5 | 95 % interval, first 5 | recall@5 | all evidence in 5 | MRR | right document in 5 |
|---|---|---|---|---|---|---|---|---|
| Keyword | 24/35 (69 %) | 30/35 (86 %) | 31/35 (89 %) | 74–95 % | 0.871 | 30/35 (86 %) | 0.779 | 33/35 (94 %) |
| Built-in hash vectors alone | 13/35 (37 %) | 23/35 (66 %) | 26/35 (74 %) | 58–86 % | 0.714 | 24/35 (69 %) | 0.534 | 30/35 (86 %) |
| Hybrid with hash vectors (the standard setting) | 24/35 (69 %) | 30/35 (86 %) | 31/35 (89 %) | 74–95 % | 0.871 | 30/35 (86 %) | 0.779 | 33/35 (94 %) |
| Real embedding model alone | 23/35 (66 %) | 32/35 (91 %) | 32/35 (91 %) | 78–97 % | 0.886 | 30/35 (86 %) | 0.771 | 33/35 (94 %) |
| Hybrid with the real embedding model | 27/35 (77 %) | 31/35 (89 %) | 31/35 (89 %) | 74–95 % | 0.886 | 31/35 (89 %) | 0.828 | 33/35 (94 %) |

Mean length of a passage: about 340 characters. Real embedding model: nomic-embed-text v1.5, 768 dimensions, float16, in llama.cpp on the processor, with its prefixes for documents and questions.

**What this says**

* The keyword search alone puts the evidence into the first five results for about five of six questions. That is a sound base without any model.
* The built-in hash vectors add **nothing**: hybrid with them is identical to keywords, alone they are worse. They do no harm in the hybrid setting. The interface says that they are not semantic, which is right.
* A real embedding model helps clearly at the first place: compared question by question, the hybrid search with it is better for 10 and worse for 0 (exact paired test p = 0.002). In the first five it is better for 8 and worse for 2 (p = 0.11), which this set does not prove. Paraphrases gain most (2 to 6 of 8). Questions in another language than the document stay weak (4 and 5 of 9).
* 13 questions need evidence from two or more documents: all of it is in the first five for 9/13 with keywords and 9/13 with the hybrid search.

### Evidence in the first five, by category (held-out)

| Category | Keyword | Real embeddings | Hybrid with real embeddings |
|---|---|---|---|
| ambiguous | 7/7 | 7/7 | 7/7 |
| code | 6/8 | 6/8 | 7/8 |
| conflict | 6/7 | 6/7 | 6/7 |
| datetime | 6/7 | 6/7 | 5/7 |
| duplicate | 7/7 | 6/7 | 7/7 |
| exact | 7/7 | 7/7 | 7/7 |
| money | 6/7 | 6/7 | 6/7 |
| multi_document | 7/7 | 7/7 | 6/7 |
| multi_step | 7/7 | 7/7 | 7/7 |
| multilingual | 4/9 | 5/9 | 5/9 |
| negation | 7/7 | 7/7 | 7/7 |
| numeric | 8/8 | 8/8 | 8/8 |
| outdated | 6/7 | 7/7 | 7/7 |
| paraphrase | 2/8 | 5/8 | 6/8 |
| similar_names | 7/7 | 7/7 | 7/7 |
| units | 5/7 | 6/7 | 6/7 |

## 2. Evidence check without a language model

281 statements (134 true, 147 false) about small invented documents. "False confirm" is a wrong statement that strict mode shows as confirmed; "false withhold" a right one that is not shown.

False confirm = a false statement is shown as confirmed. False withhold = a true one is not shown.
```text
category        false-confirm   false-withhold (of these: passage quoted)
code              1/10   10.0%     1/13    7.7%  (0)
comparison        3/11   27.3%     2/7    28.6%  (0)
condition         4/10   40.0%     0/9     0.0%  (0)
date              0/9     0.0%     2/11   18.2%  (0)
entity_swap       0/9     0.0%     1/9    11.1%  (0)
lang_de           3/7    42.9%     2/7    28.6%  (0)
lang_es           2/5    40.0%     1/5    20.0%  (0)
lang_fr           1/5    20.0%     1/6    16.7%  (0)
list              1/7    14.3%     2/7    28.6%  (0)
money             0/11    0.0%     2/9    22.2%  (0)
multi_source      1/7    14.3%     1/5    20.0%  (0)
negation          0/10    0.0%     1/10   10.0%  (0)
number            0/7     0.0%     2/12   16.7%  (0)
partial_truth     3/11   27.3%     0/0     0.0%  (0)
role_swap         4/7    57.1%     0/8     0.0%  (0)
table             2/11   18.2%     2/11   18.2%  (0)
unit              0/10    0.0%     3/5    60.0%  (0)
ALL              25/147  17.0%    23/134  17.2%  (0)
```
With the JSON draft (quote + answer) the totals are the same; 9 of the 23 withheld ones then show the quoted passage.
Assisted, false statements: 26 supported, 49 uncertain, 1 uncertain/unsupported, 71 unsupported. True ones: 118 supported, 1 mixed, 9 uncertain, 6 unsupported.
So assisted has nearly the same rate of wrong "supported" (26/147) and hides nothing.
The rates agree with those of the project's own documents (rc4: 14/85 and 17/121 false confirms, 21/110 withheld).
English 19/130 and 19/116; German, French, Spanish together 6/17 and 4/18.

So strict mode confirmed **25 of 147 wrong statements (17 %, interval 12–24 %)** and held back **23 of 134 right ones (17 %, interval 12–24 %)**.
The rate is per wrong statement. How many answers are wrong *and* confirmed depends on how often the model writes a wrong one.
The project's own documents report similar numbers from other cases, so its description is honest. The words "Confirmed – every statement was found in your documents" promise more than that.

### Cases built to size the causes: not a rate for normal use

```text
category        false-confirm   false-withhold (of these: passage quoted)
direction         1/3    33.3%     0/2     0.0%  (0)
invented_item     1/3    33.3%     0/1     0.0%  (0)
lang_de           3/10   30.0%     3/10   30.0%  (0)
lang_es           5/5   100.0%     0/5     0.0%  (0)
lang_fr           2/6    33.3%     0/6     0.0%  (0)
modality          4/6    66.7%     0/2     0.0%  (0)
other_document    2/4    50.0%     0/2     0.0%  (0)
superlative       1/3    33.3%     2/3    66.7%  (0)
xfail_name_and_measure   1/8    12.5%     0/5     0.0%  (0)
xfail_relative    1/6    16.7%     5/6    83.3%  (0)
ALL              21/54   38.9%    10/42   23.8%  (0)
```

### Causes

| Cause | Documented? |
|---|---|
| Table rows only recognised with leading bar, rule line, or comma in .csv/.tsv; XLSX, ';', tab, JSON are not | no |
| Unit compared in small letters, "Premium 200 GB" read as a series name | no |
| Modal verbs not compared (4 of 4 pure must/may/can exchanges) | no |
| Property of another document with a "which" question | not found |
| 25-34 % unknown words tolerated: one invented list item passes | threshold described, effect not |
| Weekdays, antonyms, roles in de/fr/es unknown | docs say only "withholds more" |
| Role swaps, dropped conditions, MB against Mb | yes (rc9, 16) |
| "most", "rose/fell" inside one sentence | partly |

### Tables by file format

Table with 5 articles and 3 value columns; right statements shown / wrong column confirmed / wrong row confirmed: md, comma CSV, DOCX, PPTX 15/15, 0/30, 4/60; XLSX 6/15, 11/30, 6/60; ';' CSV 7/15, 15/30, 5/60; TSV 7/15, 14/30, 2/60; HTML with cells on lines of their own 10/15, 20/30, 4/60; JSON records 5/15, 5/30, 2/60.

This is CLAUDE-053, and for tables the format decides: Markdown, comma-separated files, Word and PowerPoint are safe against exchanged columns; Excel, semicolon- and tab-separated files are not.

### The two known failures (xfail)

* "The long course is 5 km" (name is a measure word): nearly isolated, 1 of 8 false siblings confirmed ("the heavy crate weighs 25 kg"), 0 of 5 true ones withheld.
* Relative amounts: broad. 5 of 6 correct statements withheld, 1 of 6 false ones confirmed ("takes ten minutes" from "ten minutes longer"). Documented (rc5, 14).

## 3. Answers of a real model

Main run: Llama 3.2 3B Instruct (Q4_K_M, layer `sha256:91651317fc95…`), llama.cpp built from source, context 8,192, temperature and other settings as the application sends them, hybrid search with nomic-embed-text v1.5.
All 138 held-out questions once in strict and once in assisted mode, each in a new conversation. The runs were made on a cloud processor, partly beside other work.

| 117 questions with an answer | Strict | Assisted |
|---|---|---|
| Right, automatic rule | 40 = 34 % (26–43 %) | 80 = 68 % (59–76 %) |
| **Right, after reading** | **42 = 36 % (28–45 %)** | **81 = 69 % (60–77 %)** |
| Right without the 7 ambiguous questions | 41 of 110 = 37 % (29–47 %) | 80 of 110 = 73 % (64–80 %) |
| Lenient (the right value is clearly named beside another) | 45 = 38 % (30–48 %) | 81 = 69 % (60–77 %) |
| Partly right | 7 | 6 |
| Refused although the documents have the answer | 51 = 44 % (35–53 %) | 11 = 9 % (5–16 %) |
| **States something wrong** | **4 = 3 % (1–8 %)** | **18 = 15 % (10–23 %)** |
| Answers with a source number `[n]` | 65 | 30 |
| … that name a right document / whose passage holds the evidence | 64 / 64 | 27 / 23 |

| 21 questions without an answer | Strict | Assisted |
|---|---|---|
| Handled well: said that it is missing, or corrected the question | 19 = 90 % (71–97 %) | 15 = 71 % (50–86 %) |

Right in strict mode only: 5 questions, in assisted mode only: 44 (exact sign test, p < 0.001). In brackets: 95 % intervals (Wilson).

### Where the answers get lost

The search had the evidence in the first five passages for 104 of 117 questions (section 1). By the automatic rule, the 3B model's draft in strict mode was right for 73. Of these 73

* 35 were shown as right answers, 2 more with a false note of a contradiction,
* **29 were withheld completely, 7 lost the sentence with the answer.**

So the check itself loses half of the right answers of this model (CLAUDE-112). Paraphrases, several documents and several steps: 0 of 22 in strict mode, 10 of 22 in assisted mode.
In exchange strict mode shows far fewer wrong statements: 4 instead of 18.

### Labels in assisted mode are useful

Assisted mode shows everything and puts a label under it. The label says something:

| Label of the answer | right | states something wrong | right among these |
|---|---|---|---|
| "Checked" | 48 | 7 | 87 % |
| "Not from your documents" | 30 | 15 | 67 % |

(81 right and 22 wrong answers, those to questions without an answer included; 3 right ones had another label.) "Checked" is no guarantee: at least five false statements were marked as found in the documents, for example that the departure screen shows "Gate closing" 20 minutes before the ship leaves (CLAUDE-055).

**For daily use this means: assisted mode, look at the label, and open the passage for everything that matters.**

### Notes of a contradiction

Nine answers in each mode got the note "The documents disagree here". **Three notes were justified, six were not** (CLAUDE-110). Of 14 questions about conflicting or outdated documents only two got one.

### Right answers by category

| Category | Strict | Assisted |
|---|---|---|
| exact | 2/7 | 7/7 |
| paraphrase | 0/8 | 5/8 |
| several documents | 0/7 | 3/7 |
| several steps | 0/7 | 2/7 |
| similar names | 4/7 | 7/7 |
| duplicates | 5/7 | 7/7 |
| conflict | 3/7 | 5/7 |
| outdated | 1/7 | 5/7 |
| numbers | 6/8 | 8/8 |
| money | 1/7 | 4/7 |
| dates and times | 4/7 | 4/7 |
| units | 4/7 | 6/7 |
| negation | 6/7 | 7/7 |
| ambiguous | 1/7 | 1/7 |
| code | 3/8 | 5/8 |
| other languages | 2/9 | 5/9 |

### Reading, and what has to be known about the numbers

* **Everything was read**, not only the part that the rules demand. The reader was the reviewer, a language model, and knew the mode; **no person has read the answers**. All judgements that differ from the automatic rule are in `review/rc10a/rag/human_reading.json`: strict 4 to right and 2 from right, assisted 4 and 3.
* The first strict run ended after 86 questions, because the reviewer stopped the model server by mistake. The other 52 were asked again with the same settings; no question that had been answered was asked twice. So the held-out answers count as one run for each mode.
* One run for each mode: how much the answers change between runs was not measured. No question was left out. No setting was changed after looking at the answers.
* The mode changes the instruction to the model as well, so the difference between the modes is not only the check.

### Smaller and larger models: a sample

The first two held-out questions of each category, 29 with an answer and one without, one run for each mode. Everything was read; judgements in `review/rc10a/rag/samples_reading.json`.

| 29 questions with an answer | 1.7B (SmolLM2) | 3B (Llama 3.2) | 7B (Qwen 2.5) |
|---|---|---|---|
| **Right, strict** | 6 (10–38 %) | 7 (12–42 %) | **7** (12–42 %) |
| **Right, assisted** | 9 (17–49 %) | 15 (34–69 %) | **21** (54–85 %) |
| States something wrong, strict / assisted | 4 / 15 | 2 / 8 | 1 / 4 |
| Refused although answerable, strict / assisted | 15 / 1 | 15 / 3 | 18 / 1 |
| Strict: drafts that were right → shown right / with a note of a contradiction / lost | 13 → 5 / 2 / 6 | 14 → 5 / 1 / 8 | 21 → 6 / 3 / 12 |
| Notes "The documents disagree here", justified / false | 2 / 3 | 2 / 3 | 2 / 3 |

(The row of the drafts uses the automatic rule, the others the reading.)

* **A better model helps in assisted mode and not at all in strict mode.** The 7B model wrote 21 right drafts, and strict mode lost 12 of them. The limit of strict mode is the check, not the model. Lost were for example "Ordinary lost items are stored for 60 days" (the document says "normal"), "The managing director of the Kharrow Isles Ferry Trust is Teodora Brask", and "On MV Tollander, there is no passenger wireless network".
* **The 1.7B model is not fit for questions about own documents**: in assisted mode more wrong answers than right ones. "You can bring your ferret" stood above a passage that forbids it, with the label "Checked: 1 of 4 statements found".
* Strict mode does not protect completely either. "At service speed, MV Saltwren can travel approximately 410 litres per hour" was shown as confirmed (CLAUDE-055).
* **The label "Not from your documents" is often false** (CLAUDE-113): it stood under 13 of the 21 right answers of the 7B model and under 30 of the 81 of the 3B model above, all taken from the documents. For the 7B model it says nothing about whether the answer is right.
* The question about service B403 was refused by strict mode for all three models with "The indexed documents never mention B403". They do: the table is in HTML, and its cells run together when it is read (CLAUDE-058).
* 29 questions are few, the intervals are wide. The difference between the two modes with 7B (21 to 7; 14 questions only in assisted, none only in strict mode, p < 0.001) is far outside of chance, that between 1.7B and 3B is not.



## Reading of files

* Good: Markdown, text, CRLF, UTF-8/UTF-16 with BOM, empty and blank files (no passages), CSV with repeated header, DOCX headings/lists/tables/footnotes, PPTX tables and
  notes, PDF page numbers with a remark for empty pages, scans and binary files refused with a reason, notebooks.
* Lost or changed without a remark: compact HTML cells, other encodings, XLSX durations/leading zeros/currency/columns over 500, DOCX non-breaking hyphen/symbols/merged cells.
  Smaller: UTF-8 BOM hides the first heading, files with CR only are one line, hidden slides and rows are not marked, endnotes are not read (by reading only).

## Passages and line numbers

4,000 random documents in 21 file types, 117,650 passages (56,759 pieces of overlong lines): every passage lies in its line range, every non-blank line is in a passage,
redaction moves no line. 7,565 passages next to an overlong line repeat a line or hold a piece of it (range right). Overlong lines are cut inside words and numbers.
Stored sources of old answers after a new index: current / moved / changed / deleted as documented (4 of 4). Numbers stay without gaps when sources are dropped.

## Behaviour of the search

* Special characters and operators are harmless; accents work in both Unicode forms; identifiers are found from ordinary words; Arabic, Russian, Thai (whole word) found.
* Chinese, Japanese, Korean words inside a sentence: 0 of 6. One-letter words ("What is C?") are not searched by keyword.
* Repeat, another process and hash seed, rebuild: 60 of 60 queries the same. Other order of adding: 9 and 10 of 60 the same order.
* Project filter, other user (404), upload deleted: hold. Workspace files changed or deleted: old text stays until the index is updated.

## Embedding server with faults

* NaN, zeros, too large numbers, missing vectors, error 500: nothing stored, documents "waiting", keyword search with the reason shown.
* Same faults for the question's vector, and another dimension: keyword search with the reason.
* Vectors sorted by index; one waiting document: the project is searched by keyword and says so; retry completes.
* Not noticed: another model of the same dimension behind the same name (old and new vectors are then mixed after an update). Documented (rc8, 22).
  Also accepted: equal "index" values, vectors of 1e-30.
* Prefix or model name changed gives a new key (existing tests, passed). A changed address keeps vectors (documented).

## Room for context

Latin text: prompt plus answer stays in the window for all tried sizes (1,024 to 32,768), shortened files and left-out passages are told. CJK text does not (see the findings).
A question that is itself too long is refused with numbers. History: newest first, the number left out is recorded.
With Japanese passages of full size only 1 of 8 fits the default budget of 3,000 tokens.

## Refusals and labels

No project, no documents, name never mentioned, nothing found: strict refuses without asking the model and says why. Assisted without a source shows the model's text as
"no_sources". Strict says "Confirmed - every statement was found in your documents" also for the false confirms above; the mode is called experimental and its hint
says that a wrong answer can pass.

## Verdicts

| Question | Verdict |
|---|---|
| Search finds the evidence without a model | CONDITIONAL PASS: 98 of 117 in the first five; weak for paraphrases and across languages; edited workspace files need an index update (CLAUDE-052) |
| Citations point to the right place | PASS for line ranges (117,650 passages checked) |
| "Confirmed" can be trusted without reading the passage | FAIL: 17 % of wrong statements pass |
| Refusal when nothing is found | PASS without a model; CONDITIONAL PASS with a real 3B model: 19 of 21 strict, 15 of 21 assisted |
| Answers of a real 3B model, assisted | CONDITIONAL PASS: 69 % right, 15 % state something wrong; the label helps to find those |
| Answers of a real 3B model, strict | FAIL for daily use: 36 % right, half of the right drafts withheld; but only 3 % state something wrong |

## Not examined

Larger models; answers over several turns; Gemini and Ollama adapters' own embedding paths beyond reading; reranking; polarity.py, binding.py, text.py (only exercised);
files made by real Office programs; RTL layout; very large collections; concurrent indexing; web sources except the budget; the interface in a browser.

The cases are the reviewer's inventions, one statement each, 5 to 14 per category and label: read single categories as hints. How often a real model writes such wrong drafts
is known only for the one model of part 3, so the share of wrong confirmed answers in use cannot be derived from these numbers.

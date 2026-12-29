# Plan of RC9

Order: what can cost money or leak first, then what every day needs, then what is nice to have. Each step ends with tests, a commit and an entry in [WORK_LOG.md](WORK_LOG.md).

| Step | Content | Priority |
|---|---|---|
| 1 | Records of costs, budgets, decision per provider; connections and offline mode; guard for the tests | P0 |
| 2 | Conversations: pin, search, change a question, keep old answers, where an answer comes from, drafts, previews, formulas, project | P0 |
| 3 | Project memory in conversations; what a model is shown can be looked at | P1 |
| 4 | Editor: find and replace, side by side, commits, questions about lines, sizes, branch | P1 |
| 5 | Files: more formats, progress, duplicates, honest words about images | P1 |
| 6 | Reviews: complete findings, duplicates, same model, budget, export | P1 |
| 7 | One page for everything that runs or waits; progress of a specification | P1 |
| 8 | Evaluation: deterministic scenarios, quality with metrics, reports, comparison, page | P0/P1 |
| 9 | Providers: Groq, Cloudflare by their documentation; usage and routing page | P1/P2 |
| 10 | Research with approval of every question; by hand as well | P1 |
| 11 | Reranking slot; estimates for hardware | P2 |
| 12 | First steps, demonstration, looks, small screens, accessibility | P1 |
| 13 | Journeys A to T in the real application, internal reviews, whole regression, comparison with RC8 | P0 |

Rules for all steps: no new mandatory dependency, no second copy of something that exists, numbered migrations that are never changed after a push, every new feature that is not complete is marked *experimental*.

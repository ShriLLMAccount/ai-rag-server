# What could be faster or smaller later

RC9 was not optimized as a whole; that comes after the reviews and the first use on the owner's computer. This is a list of what was noticed, with numbers where there are some ([PERFORMANCE_COMPARISON.md](PERFORMANCE_COMPARISON.md)).
Measure on the laptop first: this list comes from a server in the cloud.

| What | Now | Idea | Worth it? |
|---|---|---|---|
| Page code is sent as it is written | 247 KB for the first page, 436 KB for the workspace; 587 KB in all | compression by the server or by the proxy in front of it; one file for each page | only over a slow connection; on the same computer it is nothing |
| A question in a long conversation | 62 ms of the application after 200 questions (RC8: 39) | all earlier messages are read, with their sources and reports, to choose what fits; read only the text, and only as much as fits | when conversations of hundreds of questions are usual |
| Opening a long conversation | 1.85 MB and 0.29 s for 60 to 200 questions | load the last ones first; sources of an answer only when they are opened | the first thing to do, if one of these is felt |
| Growth of the database | 16 KB for each question with sources | the passages are stored with every answer, so that an answer can be explained later although the document has changed; store each passage once | after a year of use: 10,000 questions are 160 MB |
| The list of specifications | reads the text of every specification again | keep what was computed, with the hash of the text | with more than some dozens of long ones |
| A paragraph of 80 KB without a line break | drawing it takes noticeable time (the reader of the text looks at the rest again for each mark) | a reader that goes through once | rare |
| Vectors of a project | compared one by one with numpy | enough for some 10,000 passages (RC7); an index only beyond that | not for one person |
| Memory of the application | 82 MB idle, 115 MB in use | the model needs 20 to 50 times as much | no |
| Test suite | about 20 minutes on one core at GitHub, 8 with three processes here | `pytest-xdist` as a dependency for development | yes, for whoever works on it |
| Drills of upgrade and move in CI | about 20 minutes for each architecture, from four older versions | keep the two newest and one old one | when RC8 and RC9 are in use |

## Not to be optimized away

These cost time on purpose: the check of a provider's price list before a request (at most every 60 seconds), one request at a time for an account that must stay free, a process of its own for PDF and Office files, copies of files before they are replaced, the
backup before an upgrade, and the second look at permissions immediately before something is sent.

# RC9: what a project remembers

RC5 and RC6 gave the coding agent a memory per project. RC9 uses **the same store** for conversations, instead of a second one.

## Four kinds of context, never mixed up

| Kind | Where it comes from | Where you see it |
|---|---|---|
| Recorded facts and rules | Written or confirmed by a person, or checked by the application (for example a command that ran) | "Project memory" (Agent, and the menu of a conversation) |
| Summaries | Written by a model on request, marked as such; correctable | Menu of the conversation → Summary |
| Retrieved passages | Found in documents and code for this question | The sources of the answer |
| What a model assumes | Suggestions of a model | Listed as suggestions; **not used** until a person confirms them |

## Rules

* Nothing that a model says becomes knowledge by itself. A suggestion waits until it is confirmed.
* An entry goes along with a question if it matters for it (rules and requirements first), up to 500 tokens and at most a sixth of the free room of the model. An entry is never cut: one that is longer (about 1,800 characters) is marked in the list, and an answer says how many entries had no room.
* The answer records which entries went along (its "Details" list them), so a wrong entry can be found and corrected.
* Entries that belong to files become "possibly out of date" when these files change, and are not used until someone looks at them.
* The memory has the classification of its project. A provider that may not see the project does not get the memory either.
* A conversation outside a project has no memory. Moving it into a project makes it at least as confidential as the project.
* Strict answers do not use the memory: they may only say what the documents confirm.
* Each conversation can switch the memory off.
* Another model changes nothing: memory, summaries and conversations belong to the project, not to a provider.

A summary counts as at least as confidential as all messages it was made from, and it stops being used as soon as one of those messages is changed or deleted.
It is put in front of the conversation as text that a model wrote, not into the instructions, because it can contain text from documents.

## Tests

`tests/integration/test_rc9_conversations.py` (what is sent, limits, classification, moves, copies, summaries), `tests/integration/test_agent_api.py`,
`tests/integration/test_agent_repo.py` (the store itself). All with simulated providers.

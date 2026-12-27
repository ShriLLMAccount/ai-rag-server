# Coding tasks for the agent evaluation

42 small invented projects with a task each. `dev/` (18) is for development; `heldout/` (24) was frozen before any prompt or rule of the
agent was changed because of a benchmark result (`heldout.sha256`). Do not read held-out tasks to improve the agent.

One file per task: a TOML header between `+++` lines, then files after `=== <place>/<path>` lines.

| Place | Meaning |
|---|---|
| `project/` | what the agent gets |
| `hidden/` | acceptance tests. The agent never sees them, they are not in the project and are only copied next to the finished result |
| `solution/` | a correct solution; proves that the task can be solved and shows which files need a change |

Header: `id`, `category`, `kind` (kind of task in the application), `request`, optional `spec`, `criteria`, `test` (command; without it the runner accepts the
one that the application suggests), `scope` (files that may reasonably be changed; others count as unnecessary, except tests, which are counted on their own), `expect` (`change` or `ask`: the request
lacks something that only the person can say), `answer` (what the person then replies), `restart` (the application is stopped and started
again in the middle).

`python scripts/coding_tasks.py check --data rc5` proves for every task: the acceptance tests fail before and pass with the solution, and the
project's own tests pass with the solution.

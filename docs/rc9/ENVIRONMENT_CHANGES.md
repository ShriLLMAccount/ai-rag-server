# Changes to the development environment

Nothing here concerns an installation of AIRAG. No network rule, permission or account was changed, and nothing was bought or put into operation outside.

| Change | Why | Keep? |
|---|---|---|
| `dockerd` started in the development container, image `airag-sandbox:latest` built | the tests of the sandbox need Docker; without it they are skipped | no: stopped at the end |
| `.venv` in the repository, made from the lock file | tests and checks | no (ignored by git) |
| Copy of the RC8 commit as a git worktree outside the repository, with its own `.venv` | comparison, and to show that new tests fail there | no: removed at the end |
| `pytest-xdist` in both `.venv` | the whole suite spread over the cores. **Not a dependency of the project** | no |
| Public documentation pages read with `curl`, without a key | to write adapters by the documentation | – |

# Changes to the development environment

Nothing here concerns an installation of AIRAG. No account was changed, and nothing was bought or put into operation outside. One permission was added, with the owner's approval: see *Network*.

| Change | Why | Keep? |
|---|---|---|
| `dockerd` started in the development container, image `airag-sandbox:latest` built | the tests of the sandbox need Docker; without it they are skipped | no: stopped at the end |
| `.venv` in the repository, made from the lock file | tests and checks | no (ignored by git) |
| Four git worktrees outside the repository (RC8, two of this branch, one for the reviewers) | comparison, tests of a commit while work goes on, and to show that new tests fail on the code before | no: removed at the end |
| `pytest-xdist` in both `.venv` | the whole suite spread over the cores. **Not a dependency of the project** | no |
| Public documentation pages read with `curl`, without a key | to write adapters by the documentation | – |
| `llama.cpp` built and two open models fetched from Docker Hub with a checked digest, outside the repository | the measurement with real models | no: they stay behind in the container, which is thrown away. Nothing of them is in the repository |
| Images `airag:rc8` and `airag:ci` built here | drills of upgrade and move, size of the image, one defect that only shows after an installation | no |
| Time limit of two jobs in `.github/workflows/ci.yml` raised to 40 minutes (from 30 and 20); the job for the image also runs the evaluation inside the image | the suite for Python 3.11 was stopped at 20 minutes with 85 % done; finding L22 | **yes**, both |

## Network

| | |
|---|---|
| **What** | two hosts added to those that the cloud environment "Default" of the owner allows: `console.groq.com` and `developers.cloudflare.com`. Nothing was removed; access stays limited to a list of hosts |
| **When, by whom** | 2026-12-30, after the work was finished otherwise; proposed by the assistant, approved by the owner |
| **Why** | the presets for Groq and Cloudflare were written from excerpts of a search engine. The pages themselves could not be opened |
| **What for** | public documentation, read with `curl`, without an account or a key. The services themselves (`api.groq.com`, `api.cloudflare.com`) were not allowed and not asked |
| **What came of it** | three corrections and two warnings: [PROVIDER_COMPATIBILITY.md](PROVIDER_COMPATIBILITY.md) |
| **Keep?** | harmless, and useful when the presets are looked at again. Not needed by AIRAG: it can be removed in the settings of the environment. The environment is shared by all projects of the owner that use "Default" |

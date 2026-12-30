# Changes to the development environment

Nothing here concerns an installation of AIRAG. No permission or account was changed, and nothing was bought or put into operation outside.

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

The rules of the development environment were not changed. Two pages of vendors could not be read, because the environment allows only some hosts: `console.groq.com` and `developers.cloudflare.com`. What the presets for Groq and Cloudflare know comes from
excerpts of these pages that a search engine returned ([PROVIDER_COMPATIBILITY.md](PROVIDER_COMPATIBILITY.md)). To compare them with the vendors' own pages, these two hosts would have to be allowed; reading them needs no account and no key.

# Notebook jobs, carried by hand

Use this when a machine that AIRAG cannot reach (a Kaggle or Colab session, a borrowed computer) should run a model for you.
There is **no connection** between the two: you carry one file there and one file back.

| | |
|---|---|
| Implemented | yes, since 0.1.0rc3; review, cancel, model check and strict reading of answers since 0.1.0rc8 |
| Tested | real application, real HTTP, the real notebook cells: `tests/integration/test_rc3_batch_jobs.py`, `test_rc8_batch.py`, `test_agent_notebook.py`, `tests/unit/test_rc3_notebooks.py` |
| Executed for real | on an ordinary computer with a real model ([COLAB.md](COLAB.md), [INTEGRATION_TEST_REPORT.md](INTEGRATION_TEST_REPORT.md)) |
| **Never executed** | in a Kaggle or Colab session |

## Steps

1. **Admin → Providers → Add provider**: choose "Notebook (Kaggle, Colab), by hand". Approve it only for data that you accept leaving your server.
   Name the model as in the notebook's list, for example `qwen3-4b` or `qwen3-coder-30b-a3b`.
2. Ask your question with that provider selected. The answer is a notice: a job was prepared.
3. **Read what the file contains** ("Show what is sent"): every message, the sources, the size, the classification. Withdraw the job if it is
   not what you want to hand over.
4. Download the job file, upload it to a session that you start yourself, and run the notebook ([KAGGLE_GPU.md](KAGGLE_GPU.md),
   [COLAB.md](COLAB.md), [KAGGLE_TPU.md](KAGGLE_TPU.md)). On any other computer with an inference server:
   `python workers/common/airag_batch.py --job JOB --inference-url http://127.0.0.1:9931/v1 --out RESULT`
5. Import the result file. It replaces the notice.

## What the files contain

| File | Contents |
|---|---|
| `….job.json` (`airag-batch-job/1`) | the messages exactly as a provider would have received them (instructions, history, passages from your documents), the requested model and parameters, the classification, times of creation and expiry, `input_digest`, a one-time `result_nonce`. **No credential.** |
| `….result.json` (`airag-batch-result/1`) | job id, input digest, nonce, the text, why it ended, **the model that wrote it** (since rc8), usage, `result_digest` |
| `….partial.txt` | what had arrived of an answer that broke off. It cannot be imported. |

## What is checked

| Case | What happens |
|---|---|
| result of another job, for other input, with a wrong nonce | refused, nothing changes |
| edited or damaged result | refused (`result_digest`) |
| the same result twice, or two imports at once | exactly one is taken |
| expired job (24 h by default, 14 days at most) | download, run and import are refused |
| withdrawn job | download and import are refused |
| another user | 404 for the job, its content and its result |
| project became stricter after the export | the download is refused if the provider is not approved for the new classification |
| job edited or damaged on the way there | the notebook refuses it before a model is downloaded |
| answer that broke off, or contains something that cannot be read | **no result file** (until rc7 it was stored as if it were whole) |
| job asks for another model than the session runs | refused unless `ALLOW_OTHER_MODEL = True`; the result names the model, and AIRAG marks the answer |
| job needs more context than the server has | refused before it is sent |
| session interrupted | finished results stay; run the same step again and only what is missing is run |
| server restarted while a job is out | the job is in the database; the import works afterwards |
| output longer than 200 000 characters, file larger than 2 MB | cut and marked / refused |
| control characters, half characters, deeply nested JSON | cleaned / refused, never a server error |

**Not guaranteed: who wrote the result.** The digests show that a file is whole and belongs to the job. They are not a signature: a notebook
holds no secret, on purpose, so whoever has the job file can make a result for it. The text is therefore treated like any model output: it is
stored, never executed, and a patch in it goes through the usual approvals. The name of the model is what the file claims.

## Can the coding agent work this way?

**Yes, for small tasks, with patience.** Every request of the agent is one file there and one file back. A run with usable answers takes at
least **two trips** (plan, change); each answer that cannot be used and each repair after failed tests adds one. The whole run, including
an unusable answer and a restart of the server in between, is tested in `test_agent_notebook.py`. The session keeps the model loaded, so
later trips cost only the answer itself: run Step 7 of the notebook again. For anything that needs many repair rounds, use a model that the
server can reach.

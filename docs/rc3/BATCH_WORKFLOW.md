# Manually carried batch jobs

> A record of RC3. The present steps are in [../rc8/BATCH_WORKFLOW.md](../rc8/BATCH_WORKFLOW.md).

Use this when you want a notebook (or any machine) to run a model for you **without any connection between it and your
AIRAG server**. Status: **implemented and tested locally** (real application, real HTTP to a fake inference server and the
real notebook-side script); **never run in a Kaggle or Colab notebook**.

## The flow

```
1. Admin → Providers: add a provider of kind "batch_export" (approve it only for data you accept leaving the machine).
2. Chat with that provider selected. The message you send is answered with "Batch job bj_… was prepared".
3. Download the job file:  GET /api/batch/jobs/<id>/file   (a JSON file; no credentials inside).
4. Start a notebook yourself, upload the job file, run:  python airag_batch.py --job <id>.job.json --out <id>.result.json
   (or the notebook's batch cell). A bounded, single job; the notebook never contacts AIRAG.
5. Download the result file and import it:  POST /api/batch/jobs/<id>/result  (body = the file).
   The "prepared" message is replaced in place by the answer, marked as imported.
```

## What is in the files

| File | Contents |
|---|---|
| `…job.json` (`airag-batch-job/1`) | job id, created/expiry time, data classification, requested model and generation parameters, **the messages** (system prompt, history, retrieved context — exactly what the chat pipeline would have sent), `input_digest` (SHA-256 of messages+model+params), a one-time `result_nonce`, the output schema (`chat_completion_text`, ≤ 200 000 characters) |
| `…result.json` (`airag-batch-result/1`) | job id, input digest, the nonce, output text and finish reason, usage, small worker info, `result_digest` |

A job file is as sensitive as the prompt it contains. It is produced only through a provider approved for the data's
classification (routing refuses otherwise; `local_only` data is never exported), and the batch provider's locality is
fixed to `worker_pool` (hardware you do not control).

## Guarantees and non-guarantees

* **Association**: a result is accepted only for its own job id, input digest and nonce → no mix-ups between jobs.
* **Corruption/tampering in transit**: any edit to the output, usage or ids breaks `result_digest` → rejected.
* **Duplicates**: a job is imported at most once (atomic status change, tested under a simulated race); a second import is
  refused with 409; an expired job (default 24 h, max 14 days) is refused with 410 and cannot be downloaded.
* **Owner only**: other users get 404 for the job, its file and its result.
* **Bounds**: job ≤ 16 MB, result ≤ 2 MB, output ≤ 200 000 characters; control characters are stripped; usage numbers are
  clamped.
* **NOT guaranteed**: authenticity. The digests are not signatures (a notebook holds no secret, by design), so whoever
  holds the job file can forge a result for it. **The imported text is untrusted model output**: stored as text, never
  executed, never applied as a patch without the usual explicit approval, flagged `imported_batch` in the message's routing
  record. Treat a batch answer like any other unverified model answer.

## Operator steps for a first real run (not yet performed by the project)

1. Read the platform's current terms (see [PROVIDER_POLICY_REVIEW.md](PROVIDER_POLICY_REVIEW.md)).
2. Start with a `public` prompt and the smallest catalogue model (`qwen2.5-coder-1.5b-q4`) to check the plumbing.
3. In the notebook set `HF_REVISION` (40-hex commit you reviewed) and, if possible, `MODEL_SHA256`; leave `MODE = "batch"`.
4. Record the hardware the notebook printed, the memory estimate, the smoke-test timing and the outcome in
   `docs/TEST_RESULTS.md` under a "live" heading.

# Local inference

A model server on the same computer as AIRAG. Nothing leaves the machine, and it works without internet. A model server on another
computer of the private network works the same way; choose the locality `private_remote` for it.

## llama.cpp

Port 8080 belongs to AIRAG. Recent versions of `llama-server` use 9931 by default; the port is written out here so that it cannot change.

```bash
llama-server -m chat-model.gguf --alias my-chat --host 127.0.0.1 --port 9931 -c 8192 -np 1 --cache-ram 256
```

| Option | Why |
|---|---|
| `--cache-ram 256` | **Important with 16 GB.** The server keeps old prompts in memory, 8192 MiB by default. In the runs below it grew to 8.9 GB with a model of 1.1 GB; with this option it stayed at 3.6 GB. |
| `-c 8192` | The context. `context_length` in AIRAG must not be larger; the diagnosis compares the two. |
| `-np 1` | One request at a time has the whole context. |

A second server for embeddings, if documents are to be found by meaning as well:

```bash
llama-server -m nomic-embed-text-v1.5.f16.gguf --alias nomic-embed --host 127.0.0.1 --port 9932 --embedding -c 2048 -b 2048 -ub 2048 -np 1
```

`-ub` must be as large as the longest passage in tokens. Otherwise the server refuses it and AIRAG finds that document by keyword only.

If AIRAG runs in its container, `127.0.0.1` is the container itself. See [PROVIDER_SETUP_GUIDE.md](PROVIDER_SETUP_GUIDE.md).

## Ollama

Use the provider kind `ollama`, not Ollama's imitation of the OpenAI interface. What a real server (0.40.26) did with a prompt that was
longer than the context:

| Interface | Prompt too long | Text to embed too long |
|---|---|---|
| Kind `ollama` before RC8 | left out the first messages, answered anyway | refused |
| Kind `ollama` now | refused, with the reason | refused |
| OpenAI interface, chat | left out the first messages, answered anyway | – |
| OpenAI interface, embeddings, before RC8 | – | cut off, no hint |
| OpenAI interface, embeddings, now | – | refused (AIRAG uses Ollama's own interface for this) |

For chat over the OpenAI interface AIRAG cannot change that. The diagnosis therefore compares the context that Ollama has loaded with the
configured one, and fails if it is smaller.

Ollama can pass requests on to ollama.com, also under a name of your own. AIRAG refuses such a model at a provider that is declared
`local` or `private_remote`, and any model that the server does not list. `OLLAMA_NO_CLOUD=1` switches this off in Ollama itself.

Ollama's documentation was compared on 2026-12-29 ([errors](https://docs.ollama.com/api/errors), [context](https://docs.ollama.com/context-length),
[thinking](https://docs.ollama.com/capabilities/thinking)). It agrees with what the real server did. Without a setting the context is 4096 tokens on a computer
without a large GPU; AIRAG sends the size that you give (`num_ctx`). To let a model think or not, write `"generation": {"think": false}` into its settings.

## Models to start with

`scripts/fetch_oci_model.py` downloads from a public registry without an account and compares the digest.

```bash
python scripts/fetch_oci_model.py ai/smollm2:1.7b-q4_K_M --dest ~/models \
  --expect-digest sha256:61b6f90dd515fd3bffbd0f6ba716e87555dde77d9b0573a562c2c5e62afc4909
python scripts/fetch_oci_model.py ai/nomic-embed-text-v1.5:137M-F16 --dest ~/models \
  --expect-digest sha256:f7af6f66802f4df86eda10fe9bbcfc75c39562bed48ef6ace719a251cf1c2fdb
```

These two are for finding out whether everything works. For real questions take a larger model:
[HARDWARE_REQUIREMENTS.md](HARDWARE_REQUIREMENTS.md).

## Try it

```bash
airag try PROVIDER --embed-provider EMBED_PROVIDER --embed-model nomic-embed \
  --doc-prefix "search_document: " --query-prefix "search_query: " --agent --report report.md
```

In a container installation: `./airagctl try …`. The command starts a second, temporary AIRAG, indexes an invented project, asks ten
questions, cancels an answer and lets the coding agent write a plan. Your own data is not touched. It judges three things separately:
whether everything works together, whether the right file was among the sources, and whether the answer was right.

## Results with real models

2026-12-29, development container: 4 virtual cores (Xeon, 2.3 GHz), 16 GB, no GPU. llama.cpp built from the source in the package
`llama_cpp_python` 0.3.38; Ollama 0.40.26 (CPU build of conda-forge, digest checked). SmolLM2 1.7B Instruct Q4_K_M, context 8192.

| Run | Works | Right source | Right answer | Seconds per question |
|---|---|---|---|---|
| AIRAG in its container, llama.cpp on the host at `172.17.0.1`, nomic-embed-text v1.5, assisted, with agent | yes | 8 of 8 | 9 of 10 | 7–12, one 30 |
| Without a container, same servers, assisted, prompts cached, with agent | yes | 8 of 8 | 8 of 10 | 1–10 |
| The same on the final code, without agent, while other tests were running | yes | 8 of 8 | 9 of 10 | 9–22 |
| Ollama, nomic-embed-text v1.5, assisted | yes | 8 of 8 | 9 of 10 | 7–13 |
| llama.cpp, keyword search only, strict | yes | 8 of 8 | 4 of 10 | 7–13 |

The numbers of the other assisted runs are one lower than first recorded. Asked for the name of a captain that no document gives, the model wrote
that it is not stated "which implies that the captain is Falk", the duty manager. The check looked only for the admission and counted the answer
as right. It now counts such a guess as wrong, and the stored answers were judged again. An earlier run whose answers were not
stored is no longer listed.

Ten questions of one kind say little about a model. Two things can still be seen:

* *Assisted* lets a guess like this one through. Read the sources when it matters.
* The strict run shows what that mode is for: an answer that cannot be confirmed is withheld. Of the six missing answers, three were drafted
  and withheld, two were refused because the check took the passages to be about something else, and one was an answer to a different
  question. With a model this small, strict mode costs more right answers than it saves wrong ones.

The coding agent asked for approval of a plan in 21 and 26 s. The plan named the wrong file in the first run and the right one in the second.
That is not reliable; take a larger model for it.

Behaviour with a real server that was killed and started again (`tests/live/test_live_rc8_real_servers.py`):

| Event | Result |
|---|---|
| Server killed during an answer | message is `interrupted`, the text so far is kept, the reason is shown |
| Question while it is off | error after 0.01 s, says that nothing answers at the address |
| Question after the restart | answered, the earlier conversation is sent along |
| Embedding server off | search goes on by keyword, and says so |
| Passage longer than the embedding model accepts | that document is found by keyword only, the others by meaning too |
| Embedding model exchanged | meaning-based search pauses until the project is indexed again; vectors are never mixed |

What this does not show: speed on the target laptop, behaviour over days, and other models.

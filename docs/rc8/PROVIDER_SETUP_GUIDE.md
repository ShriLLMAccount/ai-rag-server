# Set up a provider

From a running installation to the first answer with sources. Installing AIRAG itself: [../rc7/DEPLOYMENT_GUIDE.md](../rc7/DEPLOYMENT_GUIDE.md).

## Which one

| You want | Take | Leaves your network | Costs |
|---|---|---|---|
| first see whether everything works | llama.cpp or Ollama with a small model on the same computer | nothing | nothing |
| better answers without hardware | Google AI Studio (Gemini) | everything that you ask, and the passages found for it | a free tier exists; a key can also belong to a paid project |
| several free models | OpenRouter, free models only | the same, to the company that runs the model | nothing: refused unless every listed price is zero. 50 requests a day, 1000 after buying credit once for 10 dollars |
| a larger open model now and then | a notebook, by hand | the job file that you carry | the quota of your account |
| your own faster machine later | "Another computer of mine" | nothing leaves your network | – |

Start with a local model even if you want something else in the end. It shows that the installation works before keys and quotas come into play.

## The five steps

1. **Key, if there is one.** Write it into `.env` of the installation, as `AIRAG_KEY_GEMINI=…`, and run `./airagctl restart`. Never type a key
   into the browser: the form asks for the *name* of the variable and refuses anything else.
2. **Admin → Providers → Add provider.** Choose what you want to use. The form fills in the address and starts with the safest approval:
   local servers may receive everything, services outside your network only `public` data.
3. **Test.** The dialog opens after saving. "Ask the model something small" sends one real request. Then press *Use MODEL* to make that model
   the one for conversations. A server that only makes embeddings is tested with the field for the embedding model alone.
4. **Code → Sample project.** An invented ferry company with documents, a small program and tests, marked as public.
5. **Chat:** choose the project, start a conversation, choose the provider, set *Answers* to *Assisted*, and ask one of the questions that
   the dialog showed.

Steps 4 and 5 in one command, with a report: `./airagctl try PROVIDER` ([below](#one-command-for-everything)).

## What the states mean

| Shown | Means | Does not mean |
|---|---|---|
| Configured | there is a complete entry | that anything answers there |
| Reachable | the server answered over HTTP | that the key or the model works |
| Authentication verified | the key was accepted | that the quota is enough |
| Model discovered | the model is in the server's list | that it can answer now |
| **Generation verified** | this model wrote an answer, with this configuration | that its answers are good |
| Embeddings verified | this model returned vectors | that they are useful for your language |
| Simulated | prepared text of AIRAG | that any model exists |
| Stopped: it reported a cost | a provider that may only be used for free has named a price for a request. Nothing more is sent to it. Look at your account, then save the provider again to let it go on (since RC9 only *I have looked at my account* under Admin → Costs and connections ends a stop, [../rc9/COST_CONTROLS.md](../rc9/COST_CONTROLS.md)) | that you were charged: that is what you have to look up |
| Settings cannot be used | something in the entry is wrong; the card says what | that other providers are affected |

A result belongs to a configuration. After you change the address, the key's name or the model's settings, it is no longer shown.

**Three different questions**, in this order: does the server answer (*Check connection*)? Does the model answer (*Test*)? Is the answer right and
from your documents (the sample project)? Each can fail while the ones before it succeed.

## A server on the same computer

[LOCAL_INFERENCE.md](LOCAL_INFERENCE.md) has the commands. Without Docker the address is `http://127.0.0.1:9931/v1`.

**With `./airagctl`, AIRAG runs in a container.** There, `127.0.0.1` is the container and not your computer. Therefore:

* the address in AIRAG is `http://host.docker.internal:9931/v1`; the form suggests it;
* the model server must listen where containers reach it, and nothing else: `--host 172.17.0.1` for llama.cpp, `OLLAMA_HOST=172.17.0.1` for
  Ollama. That is Docker's own bridge. `docker network inspect bridge` shows the address if yours differs.

Do not use `--host 0.0.0.0`: the server has no password and would answer everybody in your network.

## Another computer in your network

Choose "Another computer of mine". The model server has no encryption and no password of its own unless you give it one, so use it only in a
network that you trust, or through a VPN such as WireGuard. `local_only` data is never sent there. If the computer is off, conversations with
this provider say so within seconds, and everything else goes on.

## Gemini

1. Make a key in Google AI Studio. Whether requests are free depends on the *project* of the key: with billing switched on they cost money.
   AIRAG cannot see that. For tests, take a project without billing.
2. In the free tier Google uses what you send to improve its products, and people may read it. Leave the approval at `public`.
   Google's terms want users of 18 years or more and "professional or business purposes, not … consumer use": [what the pages say](GEMINI_VALIDATION.md#what-googles-pages-say).
3. Models come and go. Choose one from the list that the provider returns, not from a document. Give one with "flash" in its name a try first.
4. A limit that is reached is shown with the time to wait. If the provider asks for 30 seconds or less, AIRAG waits and tries that request once
   more (`max_retries` in the other settings; 0 switches it off). After that it is your turn. It does not switch to another provider.
5. A new key may need a minute until it works. "The provider refused access" with a reason in brackets is about the project, not about the key.
6. *Temperature* has no effect on models after `gemini-2`. Most of them think before they answer: AIRAG allows 8192 tokens for that on top of
   the length that you set.

More: [GEMINI_VALIDATION.md](GEMINI_VALIDATION.md).

## OpenRouter, free models only

Take the entry with exactly this name; it sets `free_only`. Every request, embeddings and tests included, is then refused unless OpenRouter's own
list, not older than ten minutes, shows a price of zero for the exact model and its name ends in `:free` (or is `openrouter/free`). If the list cannot be
read, nothing is sent. If an answer reports a cost all the same, the provider is stopped until you have looked. More: [OPENROUTER_VALIDATION.md](OPENROUTER_VALIDATION.md).

## Notebook, by hand

[BATCH_WORKFLOW.md](BATCH_WORKFLOW.md), then [KAGGLE_GPU.md](KAGGLE_GPU.md) or [COLAB.md](COLAB.md). Read the rules of the platform first.

## The embedding model

It finds passages and is independent of the model that answers. Without one, documents are found by keywords, which works well for names, codes
and exact terms. **Admin → Embeddings** tries a model with three invented sentences, shows what a change means, and changes it. For an embedding model
that is not on this computer, each project asks before its text is sent, with the number of documents and characters. Code → Search →
*Stop sending* takes that back; what was sent stays with the provider.
More: [EMBEDDING_COMPATIBILITY.md](EMBEDDING_COMPATIBILITY.md).

## Change the provider

In the conversation, under *Provider*. The conversation stays, and the new model gets it as its history. If the new provider is not approved for the
classification, it cannot be chosen. AIRAG never changes the provider on its own; under *Settings* of a conversation you can name others that may step
in, and only those do. The answer then says who wrote it and why the first one did not.

A second server of the same kind is simply added again: it gets an ID of its own. If you change the address of a provider that has a key, the
form asks whether the key is meant for the new address too.

## One command for everything

```bash
./airagctl try PROVIDER --report report.md          # without Docker: airag try PROVIDER --report report.md
```

It tests the provider, then asks ten questions about the sample project in a temporary installation, cancels an answer, and with `--agent` lets the
coding agent write a plan. For a provider outside this computer it only says how much would be sent, and does it when you add `--yes`. The report contains no names, keys or
addresses; it does contain the invented questions and the answers.

## When it does not work

| You see | Usual reason |
|---|---|
| nothing answers at the provider's address | the server is not running, another port, or `127.0.0.1` from inside the container (above) |
| authentication failed | the variable is not in `.env`, or AIRAG was not restarted after it was changed. Gemini answers to a wrong key with HTTP 400 |
| the model does not support it as it was started | llama.cpp without `--embedding`, or without the image part of the model |
| model is not available on this server | `ollama list` shows the exact names; AIRAG refuses a name that a local Ollama does not list, because it could be passed on to ollama.com |
| prompt does not fit | start the server with a larger context and set the same number in the form, or start a new conversation |
| rate limited, quota | wait; the card shows how long if the provider said so |
| cut off at the output limit | raise *Max output tokens* in the settings of the conversation |
| the request may have been processed | the connection broke after sending. AIRAG does not repeat it at a cloud provider, since that could cost twice. Decide yourself |
| documents are found by keywords only | Code → Search says why, and what to do. As long as a single document waits for its vectors, the whole project is searched by keywords |
| "Nothing was sent", with a reason | the message is stored; choose another provider or classification, then *Try again* |

`./airagctl logs` shows more. Keys are removed from logs; look through them anyway before you share them.

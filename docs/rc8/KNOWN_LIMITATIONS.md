# Known limitations of RC8

Limits of providers, models, notebooks and embeddings. Limits of installation and backup: [../rc7/KNOWN_LIMITATIONS.md](../rc7/KNOWN_LIMITATIONS.md).
Limits of search and the coding agent: [../KNOWN_ISSUES.md](../KNOWN_ISSUES.md).

## Never tried for real

1. **Gemini, OpenRouter, vLLM and LM Studio.** No request with a key was ever sent. The adapters were compared with the vendors' documentation
   (Gemini, OpenRouter) and tested against prepared servers that follow it. Real services differ in details, above all in their error messages.
2. **Kaggle and Colab.** The notebooks never ran there. The Colab notebook ran from top to bottom on a computer without a GPU.
3. **Any GPU or TPU.** Memory plans are calculations from file headers. Speed on a GPU is unknown.
4. **The laptop that this is for.** All numbers are from a rented machine with four virtual cores.
5. **A model above 2 billion parameters in this version.** The real runs used SmolLM2 1.7B. RC6 used larger ones for the coding agent.

## Answers

6. A small model on the processor gives short answers in 5 to 30 seconds and got 8 to 9 of 10 simple questions right. Take it as a proof that the
   parts work together, not as an assistant.
7. *Assisted* shows guesses of the model next to confirmed statements. *Strict* withholds many right answers: 4 of 10 were shown with the small
   model.
8. A plan of the coding agent with a model this small is not reliable. It named the wrong file in one of two runs.

## Providers

9. A provider's statement about itself (context, prices, abilities) is taken as given and marked as *stated by the server*. A test proves an ability
   for one small request, not for long ones.
10. **Free means: listed at a price of zero not more than ten minutes ago**, and at OpenRouter also named `:free`. AIRAG cannot see limits, credit or terms of an account.
11. Whether a Gemini key belongs to a paid project cannot be seen through the interface. AIRAG does not claim that it is free.
12. The daily limit of a provider counts what this installation sends, in days of UTC. Requests of other programs with the same key are not known.
13. After a break in the connection to a cloud provider the request is not repeated. You decide whether to ask again.
14. Through the OpenAI-compatible interface, Ollama leaves out the beginning of a prompt that is too long. The provider kind *Ollama* prevents that.
    A model that thinks can use up the whole length of the answer. At Gemini AIRAG adds room for that, up to 8192 tokens, which may be charged; elsewhere raise
    *Max output tokens*. No embedding model of OpenRouter can be used with "free models only".
15. LM Studio, vLLM and others take the general adapter. Peculiarities that are not in their published descriptions are unknown.
16. A name in the local network can be `private_remote` only. Whether that computer is really yours, AIRAG cannot check.

17. A provider that was saved as "on this computer" by an earlier version, at an address of another one, is used as another computer: conversations
    with `local_only` data are refused there from then on. Its card, `airag preflight` and the rehearsal of the upgrade say so.
18. If your approval ends while an answer is being written, what was sent before stays sent; the answer is finished.

## Embeddings

19. While one document of a project waits for its vectors, the whole project is searched by keywords only. This is on purpose, and the page says so.
20. A change of the model means that every project has to be embedded again. On a processor that is minutes for thousands of passages.
21. An agreement covers the project, not single documents. Whoever wants to keep one document at home gives it a classification for which the
    provider is not approved.
22. If a provider exchanges the model behind the same name and the number of dimensions stays the same, AIRAG does not notice. There is a field for the
    version of the model for such cases.

## Notebooks

23. One job is one question. There is no list of jobs that is filled and imported in one step; several job files can be run in one session.
24. The rules of Kaggle and Colab were read on 2026-12-29 ([KAGGLE_GPU.md](KAGGLE_GPU.md#what-kaggles-pages-say), [COLAB.md](COLAB.md#what-googles-page-says)). They can change, and nobody but you
    can say whether your use fits. The notebooks do nothing before you say that you have read them.
25. Models from the catalogue come from Docker Hub. If it is out of reach or limits downloads, a source of your own can be given.

## Interface

26. Keyboard use and contrast are tested; no screen reader was tried.
27. If two people change the same provider at the same time, the later one wins. Creating one with an ID that exists is refused.
28. The questions of the sample project have fixed right answers in English only.

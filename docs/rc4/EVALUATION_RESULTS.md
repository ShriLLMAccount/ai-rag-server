# Evaluation results (RC4 against RC3)

How it was measured and what the words mean: [EVALUATION_METHODOLOGY.md](EVALUATION_METHODOLOGY.md). Raw numbers:
[results/](results/). RC3 is commit `ca37008`; RC4 is the code of commit `6cce701`. All model results come from **real local
inference** (llama.cpp, 4-bit files, four CPU cores), none from simulation or an external service.

<!-- SUMMARY --> _Measurement running._

## Retrieval alone

162 held-out questions with 249 pieces of evidence; 57 development questions with 88. "All@8" is the share of questions
for which *everything* needed is among the eight passages. No language model is involved.

| | Recall@1 | Recall@3 | Recall@5 | Recall@8 | All@8 | MRR | Precision@5 |
|---|---|---|---|---|---|---|---|
| **Held-out**, built-in hash vectors, RC3 | .329 | .590 | .699 | .751 | .716 | .566 | .181 |
| **Held-out**, built-in hash vectors, RC4 | .454 | .691 | .791 | .851 | .815 | .707 | .209 |
| difference, 95 % interval | | +.034 … +.167 | | +.051 … +.156 | +.043 … +.160 | +.089 … +.194 | |
| **Held-out**, nomic-embed-text, RC3 | .470 | .735 | .811 | .851 | .846 | .717 | .217 |
| **Held-out**, nomic-embed-text, RC4 | .478 | .767 | .835 | .879 | .864 | .735 | .222 |
| difference, 95 % interval | | −.019 … +.080 | | +.008 … +.053 | −.006 … +.049 | −.012 … +.050 | |
| Development, hash, RC3 → RC4 | .307 → .330 | .545 → .659 | .636 → .705 | .705 → .807 | .684 → .772 | .541 → .577 | |
| Development, nomic, RC3 → RC4 | .398 → .420 | .693 → .739 | .739 → .795 | .898 → .909 | .860 → .877 | .686 → .708 | |

* With the default installation (hash vectors) RC4 finds clearly more, also on questions nobody tuned for. Two changes did
  this: question words are looked up in their regular forms, and hash vectors no longer compete with keyword hits but only
  fill up free places.
* With a real embedding model the gain is small: only recall@8 is distinguishable from zero. No measure got worse.
* An embedding model is still the larger step: RC4 with hash vectors roughly reaches RC3 with embeddings.
* No passage appeared twice in either version. Context size is about the same (1,235 to 1,332 tokens).

What was tried on the development split and **not** adopted, because differences were within noise: other fusion weights
(0.5 to 3), other path boosts (0.2 to 1.0), chunks of 900, 1,200 and 2,600 characters, no overlap. Text prefixes for the
embedding model were kept as its authors document them.

<!-- ANSWERS --> _Measurement running._

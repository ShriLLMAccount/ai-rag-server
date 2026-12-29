# Hardware

Every number here is an **estimate** by `workers/common/airag_runtime.py` unless it says *measured*. The formula for the KV cache was checked against
real llama.cpp runs; the allowance for the driver and for computing on GPUs and TPUs was never measured. File sizes are exact.

## Models of the notebooks

"Longest context" is the largest of 4k, 8k, 16k, 32k, 64k, 128k that the estimate accepts, on Tesla T4 cards (15 GiB usable each).

| Model | Parameters (active) | Download | KV cache at 8k | One T4 | Two T4 | 16 GB computer without a GPU |
|---|---|---|---|---|---|---|
| `smollm2-1.7b-q4` | 1.7B | 1.0 GiB | 1.5 GiB | 8k (its limit) | 8k | yes, 3 GiB |
| `qwen3-4b-q4` | 4B | 2.3 GiB | 1.1 GiB | 64k | 128k | yes, 4 GiB |
| `granite-4.2-8b-q4` | 8B | 5.0 GiB | 1.3 GiB | 32k | 128k | fits (7 GiB), slow |
| `gpt-oss-20b-q4` | 20.9B (3.6B) | 10.8 GiB | 0.4 GiB | 16k | 128k | no |
| `devstral-small-2-24b-q4` | 24B | 13.3 GiB | 1.3 GiB | no | 64k | no |
| `qwen3-coder-30b-a3b-q4` | 30.5B (3.3B) | 17.3 GiB | 0.8 GiB | no | 64k | no |
| `qwen2.5-coder-14b-q4` ¹ | 14.8B | 9.0 GiB | 1.5 GiB | 16k | 64k | no |
| `qwen2.5-coder-32b-q4` ¹ | 32.8B | 19.9 GiB | 2.0 GiB | no | 16k | no |

¹ from public model cards, from memory; needs a source of your own.

| Model for TPU | Download | Per chip of eight, at 8k |
|---|---|---|
| `qwen3-4b-bf16` | 7.5 GiB | 3.1 GiB |
| `qwen3-30b-a3b-bf16` | 56.9 GiB | 9.7 GiB |
| `qwen3-32b-bf16` | 61.0 GiB | 10.3 GiB |

A mixture-of-experts model needs memory for **all** of its parameters; the smaller "active" number only makes it faster.

## The server itself

| Use | Memory | Disk |
|---|---|---|
| AIRAG without a local model | under 1 GB in all tests; 2 GB is comfortable | 1 GB plus your documents |
| plus a small embedding model (`nomic-embed-text-v1.5`, 0.26 GiB) | +0.5 GB | +0.3 GB |
| plus a small answering model (`smollm2`, `qwen3-4b`) | +3 to 4 GB | +1 to 2.5 GB |
| building the container image | 2 GB while building | about 1.5 GB |

A laptop with 16 GB can hold all of this at once. On a processor, expect around 20 tokens per second for a 1.7B model (*measured: 22 on four cores of a
server processor*) and proportionally less for larger ones, so an 8B model is slow to use and a 20B model is not usable. An ARM64 server works the
same way; the application is tested on ARM64 in CI, a local model on ARM64 is not.

# Local and private-network inference

No GPU is required on the AIRAG application server. Local inference is optional.

## Option A — llama.cpp or Ollama on the application host

Run the inference server bound to loopback and add it as a `local` provider (see
`configuration/providers.toml.example`, entry `local-llamacpp`). A `local` provider may be
approved for `local_only` data.

```bash
# llama.cpp (build from a pinned release; CPU-only build shown)
llama-server -m /path/to/model-Q4_K_M.gguf --host 127.0.0.1 --port 9931 -c 8192 --parallel 1 --cache-ram 256
```

`--cache-ram` limits the memory for old prompts, which is 8 GB otherwise. If AIRAG runs in a container, the server has to listen on Docker's bridge
instead of `127.0.0.1`: [setup guide](../../docs/rc8/PROVIDER_SETUP_GUIDE.md#a-server-on-the-same-computer). All commands, Ollama too, with what was
measured: [LOCAL_INFERENCE.md](../../docs/rc8/LOCAL_INFERENCE.md).

On a 4-core, 16 GB machine without a supported GPU, expect small models (≈1–7B, 4-bit) to be
slow; throughput on the target MacBook has **not** been measured. Keep the core application's
memory budget (about 6 GB) in mind when choosing a model, or run inference on another machine.

## Option B — a second machine on the private network (configuration only)

A future laptop inference box (for example the Acer Aspire A14-52MT-701K mentioned in the
project brief) needs **no code changes**. When it is available:

1. Run llama.cpp's `llama-server` or Ollama on it, listening only on its private-network
   interface (or behind a host firewall that allows only the AIRAG server).
2. Add a provider with `locality = "private_remote"` and its private address or private DNS name
   (see the `lan-ollama` example). `private_remote` providers can never receive `local_only`
   data; approve `private`/`sensitive` only if you trust that machine and network.
3. Check the connection and test it from Admin → Providers, then select it per conversation or as an explicit
   fallback.

If the laptop cannot be reached from the server (NAT, roaming), run the worker client on the
laptop instead and add a `worker_pool` provider:

```bash
AIRAG_SERVER_URL=https://workers.example.invalid \
python workers/common/airag_worker.py --inference-url http://127.0.0.1:11434/v1 --name laptop
# The enrollment token is prompted for (or read from AIRAG_ENROLLMENT_TOKEN); it is never printed.
```

Hardware support (Intel GPU/NPU acceleration, memory, thermals) is unverified — see
`docs/HARDWARE_VALIDATION_REQUIRED.md`.

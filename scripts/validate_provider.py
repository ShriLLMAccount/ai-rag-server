#!/usr/bin/env python3
"""Operator-run, staged validation of one inference provider (no application server or database needed).

Use this to find out whether a provider *really works* before you register it, and to close the gaps the project
could not close itself (no live Gemini, OpenRouter, Kaggle or Colab request has ever been made by the project).

It reports separate verdicts for network reachability, authentication, model discovery, model availability, actual
generation, streaming, usage reporting, embeddings and, with ``--extended``, structured output, tool calls, image input and
cancellation. "The server answered" is never reported as "inference works".

Safe by default: without ``--generate`` and ``--embed-model`` only discovery-level GET requests are made. With ``--generate`` one tiny
synthetic prompt is sent (the answer may have up to 1000 tokens, because some models think first; Gemini models that think get 8192 more for it), with ``--embed-model`` two invented
sentences - on a cloud provider that may count against a quota. No user data, document or conversation is ever sent. The API key is read from an environment variable you name and is never
printed or put in a URL.

Examples::

    # local llama.cpp
    python scripts/validate_provider.py --kind openai_compatible --locality local \\
        --base-url http://127.0.0.1:9931/v1 --model my-alias --generate

    # Ollama (native API), checking embeddings too
    python scripts/validate_provider.py --kind ollama --locality local --base-url http://127.0.0.1:11434 \\
        --model llama3.2:3b --embed-model nomic-embed-text --generate

    # Gemini (native API). Key from your own environment; free-tier terms and quotas are yours to check.
    GEMINI_API_KEY=... python scripts/validate_provider.py --kind gemini --locality cloud \\
        --api-key-env GEMINI_API_KEY --model <a model id from your account> --generate

    # OpenRouter with the free-only guard (never sends a request for a model not known to be free)
    OPENROUTER_API_KEY=... python scripts/validate_provider.py --kind openai_compatible --locality cloud \\
        --base-url https://openrouter.ai/api/v1 --api-key-env OPENROUTER_API_KEY --free-only \\
        --model <a :free model id> --generate

Exit status: 0 = every stage of the connection passed and, with --generate, inference was verified; 1 = one failed; 2 = bad usage.
What ``--extended`` finds a model unable to do does not change it.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


async def _run(args: argparse.Namespace) -> int:
    from airag.providers.base import ProviderConfig
    from airag.providers.diagnostics import diagnose, format_report, summarize
    from airag.providers.registry import ProviderRegistry, validate_provider_config

    config: dict = {"timeout_s": args.timeout, "max_retries": 0}
    if args.api_key_env:
        if not os.environ.get(args.api_key_env):
            print(f"error: environment variable {args.api_key_env} is empty or unset", file=sys.stderr)
            return 2
        config["api_key_ref"] = f"env:{args.api_key_env}"
    if args.free_only:
        config["free_only"] = True
        if "openrouter.ai" in args.base_url:
            config["preset"] = "openrouter"
    if args.model:
        config["models"] = [{"id": args.model}]
    if args.vision:
        config["capabilities"] = {"vision": True}
    cfg = ProviderConfig(id="validate", kind=args.kind, display_name="validate", locality=args.locality,
                         base_url=args.base_url, approved_classifications=["public"], config=config)
    try:
        cfg = validate_provider_config(cfg)
    except ValueError as exc:
        print(f"error: invalid provider settings: {exc}", file=sys.stderr)
        return 2
    # Build through the registry's factory so the exact production adapter (and its URL/redirect/proxy rules) runs.
    registry = ProviderRegistry.__new__(ProviderRegistry)
    provider = ProviderRegistry._build(registry, cfg)
    try:
        steps = await diagnose(provider, model=args.model, generate=args.generate, extended=args.extended, embed_model=args.embed_model,
                               timeout_s=args.timeout)
    finally:
        await provider.aclose()
    sm = summarize(steps)
    if args.json:
        print(json.dumps({"kind": args.kind, "locality": args.locality, "steps": [s.to_dict() for s in steps],
                          "summary": sm}, indent=2))
    else:
        print(format_report(steps))
    return 1 if sm["failed"] or (args.generate and not sm["inference_verified"]) else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("--kind", required=True, choices=["openai_compatible", "gemini", "ollama"])
    ap.add_argument("--locality", required=True, choices=["local", "private_remote", "cloud"])
    ap.add_argument("--base-url", default="", help="default depends on --kind (Gemini and Ollama have defaults)")
    ap.add_argument("--api-key-env", default="", help="NAME of the environment variable holding the key")
    ap.add_argument("--model", default="", help="model id to test")
    ap.add_argument("--embed-model", default="", help="embedding model id: sends two invented sentences to it")
    ap.add_argument("--generate", action="store_true", help="send one tiny synthetic prompt (may use quota)")
    ap.add_argument("--extended", action="store_true", help="with --generate: also try structured output, tool calls, image input and"
                    " cancellation (four more small requests)")
    ap.add_argument("--free-only", action="store_true", help="refuse any model not known to be free (OpenRouter)")
    ap.add_argument("--vision", action="store_true", help="declare image input (only affects capability reporting)")
    ap.add_argument("--timeout", type=float, default=60.0)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.generate and not args.model and args.locality != "local":
        print("error: name the --model to ask. The script does not pick one of a provider's list, because it could cost money", file=sys.stderr)
        return 2
    if args.kind == "openai_compatible" and not args.base_url:
        print("error: --base-url is required for openai_compatible", file=sys.stderr)
        return 2
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())

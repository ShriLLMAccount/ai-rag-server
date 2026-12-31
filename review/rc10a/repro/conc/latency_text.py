"""Invented text for the latency checks."""
import random

R = random.Random(1)
WORDS = [("".join(R.choice("abcdefghijklmnoprstuvw") for _ in range(R.randint(3, 10)))) for _ in range(5000)]


def text(n: int) -> str:
    out, size = [], 0
    while size < n:
        line = " ".join(R.choice(WORDS) for _ in range(12)) + "."
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)

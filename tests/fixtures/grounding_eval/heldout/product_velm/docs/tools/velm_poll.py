"""Sample: read humidity and fault code from Velm controllers on one RS-485 line.

This is an example, not a product. It does what the installation guide describes in the chapter about the serial
connection and nothing more. The line must already be set to 19200 baud, 8N1, raw mode.

    python velm_poll.py /dev/ttyRS485 17 18 19
"""

import sys
import time

STX = b"\x02"
ETX = b"\x03"
CHECK_SEED = 0x5A
REPLY_LIMIT = 48        # longest frame a controller sends, in bytes
RETRIES = 4
PAUSE_BETWEEN_RETRIES_S = 1.7
POLL_EVERY_S = 240


class VelmError(Exception):
    """The controller answered with something we do not understand, or not at all."""


def check_byte(body: bytes) -> int:
    """Fold the frame body into one byte. The controller does the same and stays silent on a mismatch."""
    value = CHECK_SEED
    for b in body:
        value ^= b
    return value


def frame(address: int, request: str) -> bytes:
    body = f"{address:02d}{request}".encode("ascii")
    return STX + body + ETX + bytes([check_byte(body)])


def parse(raw: bytes, address: int) -> str:
    if len(raw) < 5 or raw[:1] != STX or raw[-2:-1] != ETX:
        raise VelmError(f"address {address}: incomplete frame {raw!r}")
    body = raw[1:-2]
    if check_byte(body) != raw[-1]:
        raise VelmError(f"address {address}: wrong check byte")
    if int(body[:2]) != address:
        raise VelmError(f"address {address}: answer came from {body[:2]!r}")
    return body[2:].decode("ascii")


def ask(line, address: int, request: str) -> str:
    last: Exception | None = None
    for _ in range(RETRIES):
        line.write(frame(address, request))
        try:
            return parse(line.read(REPLY_LIMIT) or b"", address)
        except VelmError as exc:
            last = exc
            time.sleep(PAUSE_BETWEEN_RETRIES_S)
    raise last or VelmError("no answer")


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    addresses = [int(a) for a in sys.argv[2:]]
    with open(sys.argv[1], "r+b", buffering=0) as line:
        while True:
            for address in addresses:
                try:
                    humidity = float(ask(line, address, "RH?"))
                    fault = ask(line, address, "FLT?")
                except VelmError as exc:
                    print(f"{time.strftime('%H:%M:%S')} {exc}", file=sys.stderr)
                    continue
                note = "" if fault == "0" else f"  FAULT {fault}"
                print(f"{time.strftime('%H:%M:%S')} {address:02d} {humidity:5.1f} %RH{note}")
            time.sleep(POLL_EVERY_S)


if __name__ == "__main__":
    raise SystemExit(main())

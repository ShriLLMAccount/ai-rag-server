"""Which ways to another computer does the guard of the tests (tests/netguard/sitecustomize.py) see? Nothing leaves this computer here: run it in
an empty network namespace, or anywhere: the only targets are 192.0.2.1 (reserved for documents, RFC 5737) and a TEST-NET name.

Purpose: shows gaps of the TEST guard, not of the application. Run: AIRAG_SRC=... python netguard_gaps.py
Prints for each way whether the guard refused it (its message names tests/netguard) or the operating system got the call.
"""
import os
import pathlib
import subprocess
import sys

SRC = pathlib.Path(os.environ.get("AIRAG_SRC") or pathlib.Path(__file__).resolve().parents[2]).resolve()
WAYS = {
    "TCP connect": "socket.create_connection(('192.0.2.1', 9), 0.2)",
    "UDP sendto": "socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b'', ('192.0.2.1', 9))",
    "UDP sendmsg": "socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendmsg([b''], [], 0, ('192.0.2.1', 9))",
    "low level _socket": "__import__('_socket').socket(2, 1).connect_ex(('127.0.0.1', 1)) and print('OS')",
    "getaddrinfo": "socket.getaddrinfo('host.invalid', 80)",
    "asyncio": "__import__('asyncio').run(__import__('asyncio').open_connection('192.0.2.1', 9))",
}
MODES = {"normal child": [], "child with -I (ignores PYTHONPATH)": ["-I"], "child with -S (no site)": ["-S"]}
for mode, flags in MODES.items():
    for name, code in WAYS.items():
        r = subprocess.run([sys.executable, *flags, "-c", f"import socket; socket.setdefaulttimeout(0.3)\n{code}"], capture_output=True, text=True,
                           env={"PATH": os.environ["PATH"], "PYTHONPATH": str(SRC / "tests" / "netguard")}, timeout=30)
        print(f"{'guarded' if 'tests/netguard' in r.stderr else 'NOT GUARDED':12} {mode:36} {name}")

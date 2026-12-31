"""No test reaches a real service. Imported by ``tests/conftest.py`` and, through PYTHONPATH, by every Python process that a test starts.

Connections to this computer are allowed, and so are Unix sockets (Docker). Everything else is refused before a name is looked up,
because that is already a question to somebody else. An attempt is written down as well, and the test in which it happens fails: a
refusal alone could look like the error that the test expects. Names and addresses that are reserved for examples (RFC 2606, RFC 5737)
and private addresses are refused without that: tests use them because nobody answers there.

``AIRAG_TEST_NETWORK=1`` switches it off for the live tests, which somebody starts on purpose (``tests/live``).
"""

from __future__ import annotations

import ipaddress
import os
import socket
from typing import Any

PROXIES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "FTP_PROXY")
_EXAMPLES = (".invalid", ".example", ".test", ".localhost", "example.com", "example.net", "example.org")
_real = {n: getattr(socket.socket, n) for n in ("connect", "connect_ex", "sendto", "send")} | {
    n: getattr(socket, n) for n in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr")}


def _address(host: str) -> Any:
    try:
        return ipaddress.ip_address(host.split("%")[0].strip("[]"))
    except ValueError:
        return None


def verdict(host: Any) -> str:
    """ok | quiet (refused) | loud (refused, and the test fails)"""
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    host = str(host or "").rstrip(".").lower()
    if host in ("", "localhost", socket.gethostname().lower()) or host.endswith(".localhost"):
        return "ok"
    ip = _address(host)
    if ip is not None:
        ip = getattr(ip, "ipv4_mapped", None) or ip
        return "ok" if ip.is_loopback or ip.is_unspecified else "quiet" if not ip.is_global else "loud"
    if "." not in host or any(host == e.lstrip(".") or host.endswith(e if e[0] == "." else "." + e) for e in _EXAMPLES):
        return "quiet"
    return "loud"


def _check(host: Any, how: str, exc: type[OSError] = ConnectionRefusedError) -> None:
    v = verdict(host)
    if v == "ok":
        return
    log = os.environ.get("AIRAG_TEST_NETGUARD_LOG")
    if v == "loud" and log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"{how} {host!r} by process {os.getpid()}\n")
    raise exc(111 if exc is ConnectionRefusedError else socket.EAI_NONAME, f"the tests may not reach {host!r} (tests/netguard)")


def _on_socket(name: str) -> Any:
    real = _real[name]

    def guarded(self: socket.socket, *args: Any) -> Any:
        if self.family in (socket.AF_INET, socket.AF_INET6):
            datagrams = self.type == socket.SOCK_DGRAM
            if name == "send":
                if datagrams:
                    _check(self.getpeername()[0], name)
            elif not (datagrams and name.startswith("connect")):  # that sends nothing: it only asks the system for a route
                _check(args[-1][0], name)  # sendto(data, address) and sendto(data, flags, address)
        return real(self, *args)

    return guarded


def _on_lookup(name: str) -> Any:
    real = _real[name]

    def guarded(host: Any, *args: Any, **kwargs: Any) -> Any:
        if _address(str(host)) is None:  # an address needs no question to anybody
            _check(host, name, socket.gaierror)
        return real(host, *args, **kwargs)

    return guarded


def install() -> None:
    if os.environ.get("AIRAG_TEST_NETWORK") == "1" or getattr(socket, "_airag_guard", False):
        return
    for k in PROXIES:  # a proxy on this computer would carry the request outside
        os.environ.pop(k, None)
        os.environ.pop(k.lower(), None)
    for n in ("connect", "connect_ex", "sendto", "send"):
        setattr(socket.socket, n, _on_socket(n))
    for n in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr"):
        setattr(socket, n, _on_lookup(n))
    socket._airag_guard = True  # type: ignore[attr-defined]


install()

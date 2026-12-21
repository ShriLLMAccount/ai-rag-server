"""Address policy shared by the git URL guard and provider endpoint validation.

``ipaddress``'s ``is_private`` is not enough: carrier-grade NAT space (``100.64.0.0/10``, used by Tailscale),
IPv4-mapped IPv6, NAT64 and 6to4 forms can all point at internal hosts while ``is_private`` says ``False``.
The functions here answer "is this a globally routable unicast address?" after unwrapping embedded IPv4.
"""

from __future__ import annotations

import ipaddress
import socket

#: Host names of well-known instance-metadata services (checked by name; addresses are checked separately).
METADATA_HOSTS = frozenset({"metadata", "metadata.google.internal", "metadata.goog", "instance-data",
                            "instance-data.ec2.internal"})

_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _embedded_ipv4(ip: ipaddress.IPv6Address) -> list[ipaddress.IPv4Address]:
    out: list[ipaddress.IPv4Address] = []
    if ip.ipv4_mapped is not None:
        out.append(ip.ipv4_mapped)
    if ip.sixtofour is not None:
        out.append(ip.sixtofour)
    if ip.teredo is not None:
        out += [ip.teredo[0], ip.teredo[1]]
    if ip in _NAT64:
        out.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    return out


def is_internal_address(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True unless ``ip`` is a globally routable unicast address (embedded IPv4 included)."""
    if isinstance(ip, ipaddress.IPv6Address):
        if any(is_internal_address(v4) for v4 in _embedded_ipv4(ip)):
            return True
    return (not ip.is_global) or ip.is_multicast or ip.is_unspecified or ip.is_loopback or ip.is_link_local


def is_link_local_or_unusable(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Addresses no inference server legitimately lives at: link-local (cloud metadata), unspecified, multicast."""
    if isinstance(ip, ipaddress.IPv6Address):
        if any(is_link_local_or_unusable(v4) for v4 in _embedded_ipv4(ip)):
            return True
    return ip.is_link_local or ip.is_unspecified or ip.is_multicast


def parse_host_literal(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Parse a host as an IP literal, including the legacy IPv4 spellings a resolver accepts.

    ``http://2130706433/``, ``http://0x7f.1/`` and ``http://127.1/`` all reach 127.0.0.1 although
    ``ipaddress`` rejects them; ``inet_aton`` is what the C resolver uses.
    """
    h = host.strip("[]")
    try:
        return ipaddress.ip_address(h)
    except ValueError:
        pass
    if h and all(c in "0123456789.xXabcdefABCDEF" for c in h) and (h[0].isdigit()):
        try:
            return ipaddress.IPv4Address(socket.inet_aton(h))
        except OSError:
            return None
    return None

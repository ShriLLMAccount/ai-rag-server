"""Address policy shared by the git URL guard and provider endpoint validation.

``ipaddress``'s ``is_private`` is not enough: carrier-grade NAT space (``100.64.0.0/10``, used by Tailscale),
IPv4-mapped IPv6, NAT64 and 6to4 forms can all point at internal hosts while ``is_private`` says ``False``.
The functions here answer "is this a globally routable unicast address?" after unwrapping embedded IPv4.
"""

from __future__ import annotations

import ipaddress
import socket
from pathlib import Path

from .resources import in_container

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


def is_this_computer(host: str) -> bool:
    """Does ``host`` mean the computer that this runs on? In a container that includes the computer that runs the container.

    Names are not looked up: what a name of another domain means can change. A name without a dot is another service of the same
    Compose project inside a container, and only its own name outside."""
    host = host.lower().strip("[]").rstrip(".")
    if host == "localhost" or host.endswith(".localhost") or host in ("host.docker.internal", "host.containers.internal", socket.gethostname().lower()):
        return True
    ip = parse_host_literal(host)
    if ip is None:
        return "." not in host and in_container()
    if ip.is_loopback or in_container() and str(ip) in ("172.17.0.1", _gateway()):
        return True
    if ip.is_unspecified or ip.is_multicast:
        return False
    family = socket.AF_INET6 if ip.version == 6 else socket.AF_INET
    try:  # Nothing is sent by this. The system chooses the sender for a destination, and an address of its own is its own sender.
        with socket.socket(family, socket.SOCK_DGRAM) as s:
            s.connect((str(ip), 9))
            if ipaddress.ip_address(s.getsockname()[0]) == ip:
                return True
        # A second address of the same card: the first one is the sender for it. Only an own address can be listened at, unless
        # the system is set to allow every address.
        if Path(f"/proc/sys/net/ipv{ip.version}/ip_nonlocal_bind").read_text().strip() != "0":
            return False
        with socket.socket(family, socket.SOCK_DGRAM) as s:
            s.bind((str(ip), 0))
            return True
    except (OSError, ValueError):
        return False


def _gateway() -> str:
    """The computer as seen from a container with a network of its own. Without one, the gateway is the router of the house."""
    try:
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            f = line.split()
            if f[1] == "00000000":
                return str(ipaddress.IPv4Address(int(f[2], 16).to_bytes(4, "little"))) if _is_pair(Path("/sys/class/net") / f[0]) else ""
    except (OSError, ValueError, IndexError):
        pass
    return ""


def _is_pair(interface: Path) -> bool:
    """Is it the inner end of a pair (veth), as container networks behind a bridge of the computer have it? A real card, a
    bridge, macvlan and the like lead to another network."""
    own, other = ((interface / name).read_text().strip() for name in ("ifindex", "iflink"))
    return own != other and "DEVTYPE=" not in (interface / "uevent").read_text()


#: Services that nobody runs at home. An entry that calls one of them "a computer of mine" would escape the rules for costs and offline mode.
SERVICES = ("openrouter.ai", "googleapis.com", "openai.com", "groq.com", "cloudflare.com", "anthropic.com", "mistral.ai", "cohere.com", "cohere.ai", "deepseek.com",
            "together.xyz", "together.ai", "fireworks.ai", "huggingface.co", "x.ai", "perplexity.ai", "nvidia.com", "ollama.com", "amazonaws.com", "azure.com",
            "cerebras.ai", "sambanova.ai", "replicate.com", "deepinfra.com")


def is_known_service(host: str) -> bool:
    host = host.rstrip(".").lower()
    return any(host == s or host.endswith("." + s) for s in SERVICES)


async def outside_own_network(host: str) -> str:
    """'' if every address of ``host`` is one that the Internet does not reach, else the reason. Used in offline mode."""
    import asyncio

    ip = parse_host_literal(host)
    try:
        found = [ip] if ip is not None else [ipaddress.ip_address(a[4][0].split("%")[0]) for a in await asyncio.get_running_loop().getaddrinfo(host, None)]
    except (OSError, ValueError):
        return f"the address of {host} is not known"
    public = [a for a in found if (getattr(a, "ipv4_mapped", None) or a).is_global]
    return f"{host} has a public address" if public else ""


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

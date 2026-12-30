"""The search services that the application can ask, one class for each kind of interface.

A class says exactly what would leave (``outgoing``), and reads the answer (``read``). It opens no connection itself: that is done in one place, ``service.py``,
with the same rules for all of them. Both are written after the documentation of the services; neither was tried with the real one (docs/rc9/WEB_RESEARCH.md)."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlsplit

MAX_RESULTS = 10
MAX_TEXT = 2000
MAX_TITLE = 300
MAX_URL = 2000


@dataclass(frozen=True)
class Outgoing:
    """All of a request but the key, as it is shown to the person who approves it."""

    method: str
    url: str
    params: dict[str, str] = field(default_factory=dict)
    body: dict[str, Any] | None = None

    @property
    def host(self) -> str:
        return urlsplit(self.url).hostname or ""

    def to_dict(self) -> dict[str, Any]:
        return {"method": self.method, "url": self.url, "host": self.host, "params": self.params, "body": self.body}


def plain(value: Any, limit: int, *, markup: bool = True) -> str:
    """Text of a stranger as plain text: no markup, no control characters or marks that turn its direction, not too long."""
    if not isinstance(value, str):
        return ""
    text = value[: limit * 6]
    if markup:
        text = html.unescape(re.sub(r"<[^<>]{0,300}>", "", text))
    text = "".join(c for c in text if c in "\n\t" or c.isprintable())
    text = re.sub(r"[ \t]*\n\s*", "\n", re.sub(r"[ \t]{2,}", " ", text)).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def web_address(value: Any) -> str:
    """An address that a person may click on, or ''. Only http and https, with a host and without a name and password in it."""
    if not isinstance(value, str) or not 0 < len(value) <= MAX_URL or not value.isprintable() or re.search(r"[\s\\<>\"]", value):
        return ""
    try:
        u = urlsplit(value)
        port = u.port
    except ValueError:
        return ""
    return value if u.scheme in ("http", "https") and u.hostname and "@" not in u.netloc and port != 0 else ""


class Engine:
    kind = ""
    label = ""
    needs_key = False
    default_url = ""
    about = ""

    def outgoing(self, base_url: str, query: str, n: int) -> Outgoing:
        raise NotImplementedError

    def read(self, base_url: str, data: Any) -> list[dict[str, str]]:
        """``[{title, url, text, published}]`` as far as they can be read. Raises ``ValueError`` if this is no answer of such a service."""
        raise NotImplementedError


class MediaWiki(Engine):
    """The search of a wiki, for example of Wikipedia. It searches this wiki and not the web."""

    kind = "mediawiki"
    label = "Wikipedia, or another wiki with MediaWiki"
    default_url = "https://en.wikipedia.org/w/api.php"
    about = ("Searches one wiki, not the whole web. It needs no account and no key. Wikimedia asks every program to say who runs it: you can enter a page or an"
             " address for that, which is then sent with every search.")

    def outgoing(self, base_url: str, query: str, n: int) -> Outgoing:
        return Outgoing("GET", base_url, {"action": "query", "list": "search", "srsearch": query, "srlimit": str(n), "srprop": "snippet|timestamp",
                                          "format": "json", "formatversion": "2"})

    def read(self, base_url: str, data: Any) -> list[dict[str, str]]:
        found = data.get("query", {}).get("search") if isinstance(data, dict) and isinstance(data.get("query"), dict) else None
        if not isinstance(found, list):
            info = data.get("error", {}).get("info") if isinstance(data, dict) and isinstance(data.get("error"), dict) else None
            raise ValueError(plain(info, 200) or "this is not the answer of a wiki")
        u = urlsplit(base_url)
        out = []
        for r in found[:MAX_RESULTS]:
            if not isinstance(r, dict) or not (title := plain(r.get("title"), MAX_TITLE)):
                continue
            # The interface gives no address. This one works in every wiki, also where the articles have shorter ones.
            page = f"{u.scheme}://{u.netloc}{u.path.rsplit('/', 1)[0]}/index.php?title={quote(title.replace(' ', '_'), safe='')}"
            out.append({"title": title, "url": page, "text": plain(r.get("snippet"), MAX_TEXT), "published": plain(r.get("timestamp"), 40)})
        return out


class Tavily(Engine):
    """A search of the web that returns excerpts."""

    kind = "tavily"
    label = "Tavily (search of the web)"
    needs_key = True
    default_url = "https://api.tavily.com/search"
    about = ("Searches the web, with an account and a key of yours. Its help pages say (2026-12-30): 1,000 credits a month are free without a credit card, a basic search takes one, and"
             " nothing is charged unless pay-as-you-go is switched on in the account.")

    def outgoing(self, base_url: str, query: str, n: int) -> Outgoing:
        # "basic" costs one credit, the least there is. No answer written by the service and no whole pages: only excerpts.
        return Outgoing("POST", base_url, body={"query": query, "max_results": n, "search_depth": "basic", "include_answer": False, "include_raw_content": False})

    def read(self, base_url: str, data: Any) -> list[dict[str, str]]:
        found = data.get("results") if isinstance(data, dict) else None
        if not isinstance(found, list):
            raise ValueError("this is not the answer of Tavily")
        return [{"title": plain(r.get("title"), MAX_TITLE), "url": str(r.get("url") or ""), "text": plain(r.get("content"), MAX_TEXT),
                 "published": plain(r.get("published_date"), 40)} for r in found[:MAX_RESULTS] if isinstance(r, dict)]


ENGINES: dict[str, Engine] = {e.kind: e for e in (MediaWiki(), Tavily())}

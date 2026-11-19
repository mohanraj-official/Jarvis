"""Search-result parsers (FR-WEB-003): key-less web search by reading a search engine's
ordinary HTML results page in the JARVIS browser window.

Isolated and versioned because result pages change: when a parser finds nothing on a page
that clearly has results, JARVIS reports that search is unavailable rather than guessing
(docs/18). Standard-library HTML parsing only; ads are skipped; DuckDuckGo's redirect links are
unwrapped to the real address.
"""

from __future__ import annotations

import base64
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote_plus, urlsplit

from pydantic import BaseModel

PARSER_VERSION = 1
CAPTCHA_HINTS = (
    "captcha",
    "unusual traffic",
    "are you a robot",
    "anomaly-modal",
    "verify you are human",
    "bots use duckduckgo",
)


class SearchResult(BaseModel):
    title: str
    url: str
    snippet: str = ""


def search_url(engine: str, query: str) -> str:
    if engine == "bing":
        return f"https://www.bing.com/search?q={quote_plus(query)}"
    return f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"


def unwrap_ddg(href: str) -> str:
    """``//duckduckgo.com/l/?uddg=<real url>&rut=…`` → the real url."""
    if href.startswith("//"):
        href = "https:" + href
    parts = urlsplit(href)
    if parts.netloc.endswith("duckduckgo.com") and parts.path.startswith("/l/"):
        target = parse_qs(parts.query).get("uddg", [""])[0]
        return target or href
    return href


def looks_like_captcha(html: str) -> bool:
    low = html[:60000].lower()
    return any(h in low for h in CAPTCHA_HINTS)


class _DDG(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[SearchResult] = []
        self._depth = 0
        self._ad_depth: int | None = None
        self._mode: str | None = None
        self._buf: list[str] = []
        self._href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        classes = set(a.get("class", "").split())
        self._depth += 1
        if "result--ad" in classes and self._ad_depth is None:
            self._ad_depth = self._depth
        if self._ad_depth is not None:
            return
        if tag == "a" and "result__a" in classes:
            self._mode, self._buf, self._href = "title", [], a.get("href", "")
        elif "result__snippet" in classes and self.results:
            self._mode, self._buf = "snippet", []

    def handle_endtag(self, tag: str) -> None:
        if self._ad_depth is not None and self._depth <= self._ad_depth:
            self._ad_depth = None
        self._depth -= 1
        if self._mode == "title" and tag == "a":
            title = " ".join("".join(self._buf).split())
            url = unwrap_ddg(self._href)
            if title and url.startswith("http"):
                self.results.append(SearchResult(title=title, url=url))
            self._mode = None
        elif self._mode == "snippet" and tag in ("a", "div", "td"):
            self.results[-1].snippet = " ".join("".join(self._buf).split())[:400]
            self._mode = None

    def handle_data(self, data: str) -> None:
        if self._mode:
            self._buf.append(data)


def unwrap_bing(href: str) -> str:
    """``https://www.bing.com/ck/a?…&u=a1<base64url of the real url>&…`` → the real url."""
    parts = urlsplit(href)
    if parts.netloc.endswith("bing.com") and parts.path.startswith("/ck/"):
        u = parse_qs(parts.query).get("u", [""])[0]
        if u.startswith("a1"):
            raw = u[2:]
            try:
                decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                return href
            if decoded.startswith("http"):
                return decoded
    return href


class _Bing(HTMLParser):
    """Results are ``li.b_algo``; the title link is the ``a`` inside its ``h2``."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[SearchResult] = []
        self._in_algo = False
        self._in_h2 = False
        self._mode: str | None = None
        self._buf: list[str] = []
        self._href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "li" and "b_algo" in a.get("class", "").split():
            self._in_algo, self._href = True, ""
        elif self._in_algo and tag == "h2":
            self._in_h2 = True
        elif self._in_algo and self._in_h2 and tag == "a" and self._mode is None:
            self._mode, self._buf, self._href = "title", [], a.get("href", "")
        elif self._in_algo and tag == "p" and self.results and not self.results[-1].snippet:
            self._mode, self._buf = "snippet", []

    def handle_endtag(self, tag: str) -> None:
        if self._mode == "title" and tag == "a":
            title = " ".join("".join(self._buf).split())
            url = unwrap_bing(self._href)
            if title and url.startswith("http"):
                self.results.append(SearchResult(title=title, url=url))
            self._mode = None
        elif tag == "h2":
            self._in_h2 = False
        elif self._mode == "snippet" and tag == "p":
            self.results[-1].snippet = " ".join("".join(self._buf).split())[:400]
            self._mode = None
        elif tag == "li" and self._in_algo and self._mode is None:
            self._in_algo = False

    def handle_data(self, data: str) -> None:
        if self._mode:
            self._buf.append(data)


def parse_results(engine: str, html: str, limit: int = 10) -> list[SearchResult]:
    parser = _Bing() if engine == "bing" else _DDG()
    parser.feed(html)
    seen: set[str] = set()
    out = []
    for r in parser.results:
        if r.url not in seen:
            seen.add(r.url)
            out.append(r)
    return out[:limit]

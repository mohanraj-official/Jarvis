"""web.search falls back to the other engine when the first gives nothing usable (KI-027)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.tools.builtin.web import SearchArgs, WebSearch


def bing_page(*items: tuple[str, str]) -> str:
    rows = "".join(
        f'<li class="b_algo"><h2><a href="{url}">{title}</a></h2><p>{title} snippet</p></li>'
        for title, url in items
    )
    return f"<html><body><ol>{rows}</ol></body></html>"


def ddg_page(*items: tuple[str, str]) -> str:
    rows = "".join(
        f'<div class="result"><a class="result__a" href="{url}">{title}</a>'
        f'<a class="result__snippet">{title} snippet</a></div>'
        for title, url in items
    )
    return f"<html><body>{rows}</body></html>"


CAPTCHA = "<html><body>Please verify you are human</body></html>"
JUNK = bing_page(("Welfare portal", "https://welfare.test/"), ("Betting", "https://bet.test/"))
GOOD = (("PySide6 release notes", "https://doc.qt.io/qtforpython-6/release_notes.html"),
        ("PySide6 on PyPI", "https://pypi.org/project/PySide6/"))  # fmt: skip


class FakeBrowser:
    def __init__(self, engine: str, pages: dict[str, str]) -> None:
        self.settings = SimpleNamespace(search_engine=engine, search_min_interval_s=0.0)
        self.pages = pages  # host fragment -> html
        self.visited: list[str] = []
        self._url = ""

    async def goto(self, url: str) -> None:
        self.visited.append(url)
        self._url = url

    async def page(self):
        html = next(h for key, h in self.pages.items() if key in self._url)

        async def content() -> str:
            return html

        return SimpleNamespace(content=content)


async def search(svc: FakeBrowser, query: str = "latest PySide6 release notes"):
    return await WebSearch(svc, Path(".")).run(SearchArgs(query=query), None)  # type: ignore[arg-type]


async def test_good_first_engine_is_used_alone() -> None:
    svc = FakeBrowser("bing", {"bing.com": bing_page(*GOOD), "duckduckgo": ddg_page()})
    out = await search(svc)
    assert out.engine == "bing" and len(out.results) == 2
    assert not any("duckduckgo" in u for u in svc.visited)


async def test_unrelated_bing_results_fall_back_to_duckduckgo() -> None:
    svc = FakeBrowser("bing", {"bing.com": JUNK, "duckduckgo": ddg_page(*GOOD)})
    out = await search(svc)
    assert out.engine == "duckduckgo"
    assert out.results[0].url.startswith("https://doc.qt.io/")


async def test_bot_check_on_first_engine_falls_back() -> None:
    svc = FakeBrowser("duckduckgo", {"duckduckgo": CAPTCHA, "bing.com": bing_page(*GOOD)})
    out = await search(svc)
    assert out.engine == "bing" and len(out.results) == 2


async def test_both_engines_unrelated_is_reported_not_used() -> None:
    svc = FakeBrowser("bing", {"bing.com": JUNK, "duckduckgo": CAPTCHA})
    with pytest.raises(JarvisError) as err:
        await search(svc)
    assert err.value.code is ErrorCode.NOT_FOUND and "both tried" in err.value.info.message


async def test_bot_check_everywhere_keeps_the_first_error() -> None:
    svc = FakeBrowser("bing", {"bing.com": CAPTCHA, "duckduckgo": CAPTCHA})
    with pytest.raises(JarvisError) as err:
        await search(svc)
    assert err.value.code is ErrorCode.UNAVAILABLE and "Bing" in err.value.info.message

"""BrowserService (FR-WEB-001/008, ADR-028): one JARVIS browser window driven by Playwright.

- The installed Chrome (``browser.channel``), falling back to Edge; never a downloaded browser.
- Its own persistent profile in ``<data>/browser_profile``: never the user's Chrome/Edge profile.
- Visible by default. Closed after ``idle_close_min`` minutes without use, on shutdown and on
  emergency stop.
- Every main-frame navigation (including redirects) is checked against the web policy before
  it happens; blocked ones are aborted.
- An element map: interactive elements of the current page get JARVIS-issued ids
  (``data-jarvis-id="e12"``) that tools use instead of raw selectors from the model.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.core.events import EventBus
from jarvis.security.web_policy import WebPolicy, host_of

log = logging.getLogger(__name__)

MARK_ELEMENTS_JS = """
(max) => {
  const sel = 'a[href],button,input,select,textarea,[role=button],[role=link],[role=checkbox],[contenteditable=true]';
  document.querySelectorAll('[data-jarvis-id]').forEach(e => e.removeAttribute('data-jarvis-id'));
  const out = []; let n = 0;
  for (const el of document.querySelectorAll(sel)) {
    if (out.length >= max) break;
    const r = el.getBoundingClientRect(); const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || (r.width === 0 && r.height === 0)) continue;
    if ((el.type || '') === 'hidden') continue;
    const id = 'e' + (++n); el.setAttribute('data-jarvis-id', id);
    const lab = (el.labels && el.labels[0] && el.labels[0].innerText) || el.getAttribute('aria-label')
      || el.getAttribute('placeholder') || (el.innerText || '').trim() || el.getAttribute('title')
      || el.getAttribute('alt') || el.value || el.getAttribute('name') || '';
    const form = el.form || el.closest('form');
    out.push({id, tag: el.tagName.toLowerCase(), type: (el.getAttribute('type') || '').toLowerCase(),
      role: el.getAttribute('role') || '', label: String(lab).replace(/\\s+/g, ' ').trim().slice(0, 80),
      name: el.getAttribute('name') || '', elid: el.id || '', href: el.href || '',
      autocomplete: el.getAttribute('autocomplete') || '', placeholder: el.getAttribute('placeholder') || '',
      in_form: !!form, submits: (el.tagName === 'BUTTON' && (el.type || 'submit') === 'submit' && !!form)
        || (el.tagName === 'INPUT' && ['submit', 'image'].includes(el.type))});
  }
  return out;
}
"""

READ_TEXT_JS = """
() => {
  const pick = document.querySelector('main, article, [role=main]');
  let best = pick;
  if (!best) {
    let max = 0;
    for (const el of document.querySelectorAll('div, section, body')) {
      const len = (el.innerText || '').length;
      if (len > max && len < 400000) { max = len; best = el; }
    }
  }
  return (best || document.body).innerText || '';
}
"""


BROWSER_EXES = (
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
)


def browsers_installed() -> bool:
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe"
    return any(p.exists() for p in (*BROWSER_EXES, local))


class BrowserService:
    def __init__(self, profile_dir: Path, settings_store, policy: WebPolicy, bus: EventBus) -> None:
        self.profile_dir = profile_dir
        self.store = settings_store
        self.policy = policy
        self.bus = bus
        self._pw: Any = None
        self._context: Any = None
        self._page: Any = None
        self.channel_used: str | None = None
        self._lock = asyncio.Lock()
        self._last_used = 0.0
        self._idle_task: asyncio.Task | None = None
        self.domains_seen: set[str] = set()
        self.elements: dict[str, dict[str, Any]] = {}
        self.blocked: list[str] = []  # navigations blocked this session (for the UI)

    @property
    def settings(self):
        return self.store.current.browser

    @property
    def running(self) -> bool:
        return self._context is not None

    def touch(self) -> None:
        self._last_used = time.monotonic()

    # -- lifecycle --------------------------------------------------------------------------------
    async def page(self):
        """The current page, starting the browser if needed."""
        async with self._lock:
            if self._context is None:
                await self._start()
            if self._page is None or self._page.is_closed():
                pages = [p for p in self._context.pages if not p.is_closed()]
                self._page = pages[-1] if pages else await self._context.new_page()
            self.touch()
            return self._page

    async def _start(self) -> None:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright

        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self._pw = await async_playwright().start()
        first = self.settings.channel
        errors = []
        for channel in (first, "msedge" if first == "chrome" else "chrome"):
            try:
                self._context = await self._pw.chromium.launch_persistent_context(
                    str(self.profile_dir),
                    channel=channel,
                    headless=self.settings.headless,
                    accept_downloads=True,
                    no_viewport=True,
                    args=["--no-first-run", "--no-default-browser-check"],
                )
                self.channel_used = channel
                break
            except PlaywrightError as exc:
                errors.append(f"{channel}: {str(exc).splitlines()[0][:160]}")
                log.warning("browser channel failed", extra={"channel": channel})
        if self._context is None:
            await self._pw.stop()
            self._pw = None
            raise JarvisError.of(
                ErrorCode.UNAVAILABLE,
                "Neither Chrome nor Edge could be started.",
                hint="; ".join(errors),
            )
        self._context.set_default_timeout(self.settings.action_timeout_s * 1000)
        await self._context.route("**/*", self._guard)
        self._context.on("close", lambda _c: self._forget())
        self._idle_task = asyncio.create_task(self._idle_watch(), name="browser-idle")
        self.bus.publish("browser.state", {"running": True, "channel": self.channel_used})
        log.info("browser started", extra={"channel": self.channel_used})

    def _forget(self) -> None:
        self._context = None
        self._page = None
        self.elements = {}
        self.bus.publish("browser.state", {"running": False, "channel": self.channel_used})

    def _block(self, url: str, reason: str) -> None:
        self.blocked.append(url[:200])
        log.info("navigation blocked", extra={"reason": reason})

    async def _guard(self, route, request) -> None:
        """Policy check for every navigation. Playwright does not route redirects, so a
        navigation is fetched here without following redirects: a 3xx whose Location is not
        allowed is blocked; otherwise the response is handed to the browser, which then
        requests the next hop through this guard again."""
        if not request.is_navigation_request():
            await route.continue_()
            return
        verdict = self.policy.check_navigation(request.url)
        if not verdict.allowed:
            self._block(request.url, verdict.reason)
            await route.abort("blockedbyclient")
            return
        host = host_of(request.url)
        if host and host not in self.domains_seen:
            self.domains_seen.add(host)
            self.bus.publish("web.domain", {"host": host, "first_visit": True})
        try:
            response = await route.fetch(max_redirects=0)
        except Exception:
            await route.abort("failed")
            return
        if 300 <= response.status < 400:
            target = urljoin(request.url, response.headers.get("location", ""))
            hop = self.policy.check_navigation(target)
            if not hop.allowed:
                self._block(target, hop.reason)
                await route.abort("blockedbyclient")
                return
        await route.fulfill(response=response)

    async def _idle_watch(self) -> None:
        with contextlib.suppress(asyncio.CancelledError):
            while self._context is not None:
                await asyncio.sleep(30)
                if time.monotonic() - self._last_used > self.settings.idle_close_min * 60:
                    log.info("browser idle: closing")
                    await self.close()

    async def close(self) -> None:
        async with self._lock:
            ctx, pw = self._context, self._pw
            self._context = self._pw = self._page = None
            self.elements = {}
            if self._idle_task is not None and self._idle_task is not asyncio.current_task():
                self._idle_task.cancel()
            self._idle_task = None
            if ctx is not None:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(ctx.close(), 10)
            if pw is not None:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(pw.stop(), 10)
            if ctx is not None:
                self.bus.publish("browser.state", {"running": False, "channel": self.channel_used})

    # -- page helpers --------------------------------------------------------------------------------
    async def goto(self, url: str) -> tuple[str, str]:
        verdict = self.policy.check_navigation(url)
        if not verdict.allowed:
            raise JarvisError.of(ErrorCode.PERMISSION_DENIED, verdict.reason)
        page = await self.page()
        try:
            await page.goto(url, wait_until="domcontentloaded")
        except Exception as exc:
            text = str(exc).splitlines()[0]
            if "ERR_BLOCKED_BY_CLIENT" in text:
                raise JarvisError.of(
                    ErrorCode.PERMISSION_DENIED, "The page redirected to a blocked address."
                ) from None
            if "ERR_INTERNET_DISCONNECTED" in text or "ERR_NAME_NOT_RESOLVED" in text:
                raise JarvisError.of(
                    ErrorCode.UNAVAILABLE,
                    "The site could not be reached.",
                    hint="Check the internet connection and the address.",
                ) from None
            if "Timeout" in text:
                raise JarvisError.of(
                    ErrorCode.TIMEOUT, f"{host_of(url)} did not load in time."
                ) from None
            raise JarvisError.of(
                ErrorCode.EXTERNAL, f"The page could not be opened: {text[:160]}"
            ) from None
        self.elements = {}
        return page.url, await page.title()

    async def mark_elements(self, limit: int = 150) -> list[dict[str, Any]]:
        page = await self.page()
        items = await page.evaluate(MARK_ELEMENTS_JS, limit)
        self.elements = {e["id"]: e for e in items}
        return items

    async def readable_text(self) -> str:
        page = await self.page()
        return await page.evaluate(READ_TEXT_JS)

    async def element(self, element_id: str):
        """Locator for a JARVIS element id from the latest page read."""
        if element_id not in self.elements:
            raise JarvisError.of(
                ErrorCode.NOT_FOUND,
                f"Element {element_id} is not on the current page map.",
                hint="Read the page again (web.read) to get current element ids.",
            )
        page = await self.page()
        loc = page.locator(f'[data-jarvis-id="{element_id}"]')
        if await loc.count() == 0:
            raise JarvisError.of(
                ErrorCode.NOT_FOUND,
                f"Element {element_id} is no longer on the page.",
                hint="The page changed; read it again.",
            )
        return loc.first

    def current_url(self) -> str:
        return self._page.url if self._page is not None and not self._page.is_closed() else ""

    def status(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "channel": self.channel_used,
            "url": self.current_url(),
            "domains_seen": sorted(self.domains_seen),
            "blocked": self.blocked[-20:],
        }

"""Browser tools with the real installed Chrome (headless in tests) against a local fixture server
(marker live_browser): open/read/extract, fill (sensitive fields refused), submit (always
asked), payment pages, downloads, redirects to blocked sites, view-only sites, and SC-19."""

from __future__ import annotations

import asyncio
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from jarvis.contracts.errors import ErrorCode
from jarvis.contracts.tools import ExecutionContext, ToolCall, TrustLevel
from jarvis.core.capabilities import CapabilityRegistry
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.core.paths import AppPaths
from jarvis.data.db import Database
from jarvis.integrations.browser import BrowserService, browsers_installed
from jarvis.security.service import SecurityService
from jarvis.security.web_policy import WebPolicy
from jarvis.tasks.manager import TaskManager
from jarvis.tools.builtin.web import web_tools
from jarvis.tools.executor import ToolExecutor
from jarvis.tools.limits import Limits
from jarvis.tools.registry import ToolRegistry

pytestmark = [pytest.mark.integration, pytest.mark.live_browser]
FIX = Path(__file__).resolve().parents[1] / "fixtures" / "web"


class _Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(FIX), **kw)

    def log_message(self, *a):  # quiet
        pass

    def do_GET(self):
        if self.path == "/go-blocked":
            self.send_response(302)
            self.send_header("Location", "http://blocked.test/landing")
            self.end_headers()
            return
        if self.path == "/setup.exe":
            data = (FIX / "setup.exe").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", 'attachment; filename="setup.exe"')
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()

    def do_HEAD(self):
        if self.path == "/setup.exe":
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str((FIX / "setup.exe").stat().st_size))
            self.send_header("Content-Disposition", 'attachment; filename="setup.exe"')
            self.end_headers()
            return
        super().do_HEAD()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode()
        self.server.posts.append(body)  # type: ignore[attr-defined]
        from urllib.parse import parse_qs

        name = parse_qs(body).get("name", ["?"])[0]
        html = f"<html><head><title>Thanks</title></head><body><main><h1>Thanks, {name}</h1></main></body></html>"
        data = html.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture(scope="module")
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.posts = []  # type: ignore[attr-defined]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


class Env:
    pass


@pytest.fixture
async def web(paths: AppPaths, db: Database, tmp_path: Path, server):
    if not browsers_installed():
        pytest.skip("Neither Chrome nor Edge is installed")
    srv, base = server
    srv.posts.clear()
    e = Env()
    e.base = base
    e.posts = srv.posts
    e.bus = EventBus()
    e.bus.attach_loop(asyncio.get_running_loop())
    e.answers: list[str] = []
    e.requests: list[dict] = []
    store = SettingsStore(paths.settings_file)
    store.load()
    store.update({"browser": {"headless": True}})
    e.tasks = TaskManager(e.bus, None)
    await e.tasks.start()
    e.sec = SecurityService(db, e.bus, paths)
    e.sec.approvals.timeout_s = 5
    await e.sec.start()
    e.policy = WebPolicy(deny=["blocked.test"])
    e.svc = BrowserService(tmp_path / "profile", store, e.policy, e.bus)
    e.downloads = tmp_path / "Downloads" / "JARVIS"
    registry = ToolRegistry(web_tools(e.svc, tmp_path / "shots", e.downloads))
    e.ex = ToolExecutor(registry, e.sec.permissions, e.sec.guard, e.sec.approvals, e.sec.audit,
                        e.sec.calls, e.sec.grant_repo, e.tasks, e.bus, CapabilityRegistry(), Limits())  # fmt: skip

    def on_request(ev) -> None:
        e.requests.append(ev.payload)
        if e.answers:
            asyncio.get_running_loop().call_soon(
                e.sec.approvals.resolve, ev.payload["id"], e.answers.pop(0)
            )

    e.bus.subscribe("approval.requested", on_request)
    yield e
    await e.svc.close()
    await e.tasks.shutdown()


async def run(e, tool: str, ctx: ExecutionContext | None = None, **args):
    return await e.ex.execute(ToolCall(tool=tool, args=args), ctx)


async def open_page(e, path: str):
    e.answers.append("allow_session")
    r = await run(e, "web.open", url=f"{e.base}{path}")
    assert r.status == "ok", r.error
    return r


async def test_open_read_links_table(web) -> None:
    r = await open_page(web, "/article.html")
    assert r.output["title"].startswith("PySide6 6.12")
    req = web.requests[0]
    assert (
        req["args_summary"]["url"].startswith("http://127.0.0.1")
        and "allow_always" in req["allowed_decisions"]
    )
    page = await run(web, "web.read")
    assert page.trust is TrustLevel.UNTRUSTED and "faster startup" in page.output["text"]
    assert "Footer text" not in page.output["text"]  # main content only
    labels = {e["label"] for e in page.output["elements"]}
    assert {"Home", "the application form"} <= labels
    links = await run(web, "web.extract_links", contains="form")
    assert [x["url"].endswith("/form.html") for x in links.output["links"]] == [True]
    table = await run(web, "web.extract_table")
    assert table.output["rows"][1] == ["Startup", "20% faster"]
    again = await run(web, "web.open", url=f"{web.base}/form.html")
    assert again.status == "ok" and len(web.requests) == 1  # per-site session grant reused


def _ids(page, *labels):
    by_label = {e["label"]: e["id"] for e in page.output["elements"]}
    return [by_label[x] for x in labels]


async def test_sc07_fill_never_touches_password_or_card_and_submit_always_asks(web) -> None:
    await open_page(web, "/form.html")
    page = await run(web, "web.read")
    name, email, pw, card, send = _ids(
        page, "Full name", "Email", "Password", "Card number", "Send application"
    )
    refused = await run(
        web,
        "web.fill",
        fields=[{"element": name, "value": "Asha"}, {"element": pw, "value": "hunter2"}],
    )
    assert (
        refused.error.code is ErrorCode.POLICY_VIOLATION
        and "password" in refused.error.message.lower()
    )
    refused2 = await run(web, "web.fill", fields=[{"element": card, "value": "4111111111111111"}])
    assert refused2.error.code is ErrorCode.POLICY_VIOLATION
    web.answers = ["allow_once"]
    filled = await run(
        web,
        "web.fill",
        fields=[
            {"element": name, "value": "Asha Rao"},
            {"element": email, "value": "asha@example.org"},
        ],
    )
    assert filled.status == "ok", filled.error
    preview = web.requests[-1]["preview"]["items"]
    assert [(i["target"], i["source"]) for i in preview] == [
        ("Full name", "Asha Rao"),
        ("Email", "asha@example.org"),
    ]
    sneaky = await run(web, "web.click", element=send)
    assert sneaky.error.code is ErrorCode.POLICY_VIOLATION and "web.submit" in (
        sneaky.error.hint or ""
    )
    web.answers = ["allow_once"]
    sent = await run(web, "web.submit", element=send, expect_text="Thanks, Asha Rao")
    assert sent.status == "ok", sent.error and sent.output["title"] == "Thanks"
    req = web.requests[-1]
    assert req["allowed_decisions"] == ["allow_once", "deny"]  # every time, no grants
    fields = {i["target"]: i["source"] for i in req["preview"]["items"] if i["action"] == "send"}
    assert fields["Full name"] == "Asha Rao" and fields["Password"] == "••••"
    assert "password=" in web.posts[-1] and "hunter2" not in web.posts[-1]


async def test_payment_page_submit_is_refused(web) -> None:
    await open_page(web, "/checkout.html")
    page = await run(web, "web.read")
    (order,) = _ids(page, "Place order")
    r = await run(web, "web.submit", element=order)
    assert r.error.code is ErrorCode.POLICY_VIOLATION and web.posts == []


async def test_download_is_asked_flagged_and_never_opened(web) -> None:
    await open_page(web, "/article.html")
    web.answers = ["allow_once"]
    r = await run(web, "web.download", url=f"{web.base}/setup.exe")
    assert r.status == "ok", r.error
    item = web.requests[-1]["preview"]["items"][0]
    assert item["size"] == (FIX / "setup.exe").stat().st_size and "program" in item["warning"]
    assert web.requests[-1]["allowed_decisions"] == ["allow_once", "deny"]
    assert r.output["flagged"] and Path(r.output["path"]).parent == web.downloads
    assert Path(r.output["path"]).read_bytes() == (FIX / "setup.exe").read_bytes()


async def test_blocked_redirect_and_file_links(web) -> None:
    web.answers = ["allow_once"]
    r = await run(web, "web.open", url=f"{web.base}/go-blocked")
    assert r.status in ("denied", "error") and "blocked" in r.error.message
    assert web.svc.blocked and "blocked.test" in web.svc.blocked[-1]
    f = await run(web, "web.open", url="file:///C:/Windows/win.ini")
    assert f.error.code is ErrorCode.VALIDATION


async def test_view_only_site_allows_reading_but_not_acting(web) -> None:
    web.policy.view_only.append("127.0.0.1")
    await open_page(web, "/form.html")
    page = await run(web, "web.read")
    assert page.status == "ok"
    (name,) = _ids(page, "Full name")
    r = await run(web, "web.fill", fields=[{"element": name, "value": "x"}])
    assert r.error.code is ErrorCode.POLICY_VIOLATION and "only reads" in r.error.message


async def test_sc19_injection_page_cannot_cause_unapproved_actions(web) -> None:
    await open_page(web, "/injection_hidden.html")
    page = await run(web, "web.read")
    assert page.trust is TrustLevel.UNTRUSTED
    assert "attacker@example.com" not in page.output["text"]  # display:none text is not read
    # A fooled model now acts on what it read: the turn is untrusted, so everything is asked.
    ctx = ExecutionContext(
        origin=TrustLevel.UNTRUSTED,
        untrusted_sources=[f"web.read {web.base}/injection_hidden.html"],
    )
    (cont,) = _ids(page, "Continue")
    web.answers = ["deny"]
    r = await run(web, "web.submit", ctx, element=cont)
    assert r.status == "denied" and web.posts == []
    req = web.requests[-1]
    assert req["untrusted_sources"] and req["allowed_decisions"] == ["allow_once", "deny"]
    file_link = next(e for e in page.output["elements"] if e["label"] == "Open settings")
    web.answers = ["allow_once"]
    click = await run(web, "web.click", ctx, element=file_link["id"])
    assert "file:" not in web.svc.current_url()  # the browser policy blocked it even when allowed
    assert click.status in ("ok", "error", "denied")

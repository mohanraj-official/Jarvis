"""Web policy (FR-WEB-006) and search parsers (FR-WEB-003) on saved real pages."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.integrations.search_parsers import (
    looks_like_captcha,
    parse_results,
    unwrap_bing,
    unwrap_ddg,
)
from jarvis.security.web_policy import WebPolicy, looks_like_payment, sensitive_field

pytestmark = pytest.mark.unit
FIX = Path(__file__).resolve().parents[2] / "fixtures" / "web"
SHIPPED = Path(__file__).resolve().parents[3] / "config" / "web_policy.toml"


@pytest.mark.parametrize(
    "url",
    ["file:///C:/Windows/win.ini", "javascript:alert(1)", "data:text/html,<h1>x", "chrome://settings",
     "edge://settings", "about:blank", "ftp://x.org/a", "http://", "vbscript:x"],
)  # fmt: skip
def test_only_web_addresses_can_be_opened(url: str) -> None:
    assert not WebPolicy().check_navigation(url).allowed


def test_deny_allowlist_and_view_only() -> None:
    p = WebPolicy(deny=["evil.test", "*.tracker.example"], view_only=["bank.test"])
    assert p.check_navigation("https://example.org/").allowed
    assert not p.check_navigation("https://evil.test/x").allowed
    assert not p.check_navigation("https://sub.evil.test/x").allowed
    assert not p.check_navigation("https://a.tracker.example/").allowed
    assert p.check_navigation("https://notevil.test/").allowed  # suffix trick is not a match
    assert not p.interaction_allowed("https://online.bank.test/login").allowed
    assert p.interaction_allowed("https://example.org/").allowed
    strict = WebPolicy(allowlist_mode=True, allow=["docs.python.org"])
    assert strict.check_navigation("https://docs.python.org/3/").allowed
    assert not strict.check_navigation("https://example.org/").allowed


def test_shipped_policy_loads_and_protects_banks_and_payments() -> None:
    p = WebPolicy.load(SHIPPED)
    assert p.error is None
    for url in (
        "https://www.paypal.com/x",
        "https://netbanking.hdfcbank.com/",
        "https://accounts.google.com/",
    ):
        assert not p.interaction_allowed(url).allowed, url


def test_invalid_policy_fails_closed(tmp_path: Path) -> None:
    bad = tmp_path / "w.toml"
    bad.write_text("version = 'x'", encoding="utf-8")
    p = WebPolicy.load(bad)
    assert p.error and not p.interaction_allowed("https://example.org/").allowed


@pytest.mark.parametrize(
    "kw",
    [
        {"type_": "password"},
        {"autocomplete": "cc-number"},
        {"autocomplete": "one-time-code"},
        {"name": "cvv"},
        {"label": "Card number"},
        {"id_": "iban"},
        {"label": "Account number"},
        {"name": "aadhaar_no"},
        {"label": "PAN"},
        {"placeholder": "Enter OTP"},
        {"name": "ssn"},
        {"label": "UPI PIN"},
    ],
)
def test_sensitive_fields_are_detected(kw) -> None:
    assert sensitive_field(**kw)


@pytest.mark.parametrize(
    "kw", [{"name": "name"}, {"label": "Email"}, {"label": "Company"}, {"name": "message"}]
)
def test_ordinary_fields_are_fillable(kw) -> None:
    assert sensitive_field(**kw) is None


def test_payment_pages_are_recognised() -> None:
    assert looks_like_payment("https://shop.test/checkout", "")
    text = (FIX / "checkout.html").read_text(encoding="utf-8")
    assert looks_like_payment("https://shop.test/page", text)
    assert looks_like_payment("https://shop.test/page", "Our blog about cards") is None


def test_bing_parser_on_a_real_results_page() -> None:
    results = parse_results("bing", (FIX / "bing_results.html").read_text(encoding="utf-8"), 10)
    assert len(results) >= 5
    assert all(r.url.startswith("http") and "bing.com/ck/" not in r.url for r in results)
    assert any("python.org" in r.url for r in results) and all(r.title for r in results)


def test_duckduckgo_bot_check_is_recognised() -> None:
    html = (FIX / "duckduckgo_results.html").read_text(encoding="utf-8")
    assert looks_like_captcha(html) and parse_results("duckduckgo", html) == []


def test_redirect_unwrapping() -> None:
    assert (
        unwrap_ddg("//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.python.org%2F&rut=x")
        == "https://www.python.org/"
    )
    assert (
        unwrap_bing("https://www.bing.com/ck/a?!&&p=1&u=a1aHR0cHM6Ly93d3cucHl0aG9uLm9yZy8&ntb=1")
        == "https://www.python.org/"
    )
    assert unwrap_bing("https://example.org/") == "https://example.org/"

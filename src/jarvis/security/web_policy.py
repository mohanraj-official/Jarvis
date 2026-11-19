"""Web policy (FR-WEB-006, docs/12 §1, §3, §6): where the browser may go, where it may act,
and which form fields and pages are never touched by AI input.

Pure functions plus a small loaded-config holder, so the rules are easy to test:
- navigation: http/https only (no file:, javascript:, data:, browser-internal pages); deny list;
  optional allowlist mode. Checked for every main-frame navigation, including redirects.
- interaction: banking/payment/account-security domains are view-only.
- sensitive fields: passwords, card data, bank/ID numbers, one-time codes are never filled.
- payment/checkout pages: submitting there is refused.
"""

from __future__ import annotations

import fnmatch
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, ValidationError

SENSITIVE_NAME = re.compile(
    r"pass(word|wd|code)?|pwd|pin\b|otp|one.?time|verification.?code|security.?code|"
    r"cvv|cvc|csc|card.?(num|no|number)|cc.?(num|number|exp)|credit.?card|debit.?card|expir|"
    r"iban|swift|ifsc|routing|account.?(num|no|number)|acct|sort.?code|"
    r"ssn|social.?security|aadha?ar|\bpan\b|pan.?(no|number|card)|passport|tax.?id|"
    r"upi.?pin|mpin|secret|token",
    re.I,
)
SENSITIVE_AUTOCOMPLETE = re.compile(r"^(cc-|one-time-code|current-password|new-password)", re.I)
PAYMENT_WORDS = re.compile(
    r"\b(checkout|place (your )?order|pay now|payment (details|method)|card number|billing address|"
    r"cvv|upi id|net ?banking|complete (your )?purchase|buy now|confirm (and )?pay)\b",
    re.I,
)
PAYMENT_URL = re.compile(r"/(checkout|payment|pay|billing|cart/confirm|purchase)(/|\?|$)", re.I)
BLOCKED_SCHEMES = {
    "file",
    "javascript",
    "data",
    "vbscript",
    "chrome",
    "edge",
    "about",
    "blob",
    "ftp",
}


class WebPolicyFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    allowlist_mode: bool = False
    allow_domains: list[str] = []
    deny_domains: list[str] = []
    view_only_domains: list[str] = []


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    reason: str = ""


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().rstrip(".")


def domain_matches(host: str, pattern: str) -> bool:
    pattern = pattern.lower().strip()
    if "*" in pattern:
        return fnmatch.fnmatchcase(host, pattern)
    return host == pattern or host.endswith("." + pattern)


@dataclass
class WebPolicy:
    allowlist_mode: bool = False
    allow: list[str] = field(default_factory=list)
    deny: list[str] = field(default_factory=list)
    view_only: list[str] = field(default_factory=list)
    error: str | None = None

    @classmethod
    def load(cls, path: Path) -> WebPolicy:
        try:
            data = WebPolicyFile.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
        except (OSError, tomllib.TOMLDecodeError, ValidationError) as exc:
            # Fail closed: an unreadable policy blocks all interaction (reading still works).
            return cls(view_only=["*"], error=str(exc).splitlines()[0][:200])
        return cls(
            data.allowlist_mode, data.allow_domains, data.deny_domains, data.view_only_domains
        )

    def check_navigation(self, url: str) -> Verdict:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme in BLOCKED_SCHEMES or scheme not in ("http", "https"):
            return Verdict(
                False, f"{scheme or 'this'}: addresses cannot be opened by JARVIS (web pages only)."
            )
        host = host_of(url)
        if not host:
            return Verdict(False, "That address has no site name.")
        if any(domain_matches(host, d) for d in self.deny):
            return Verdict(False, f"{host} is on the blocked list.")
        if self.allowlist_mode and not any(domain_matches(host, d) for d in self.allow):
            return Verdict(False, f"{host} is not on the allowed list (allowlist mode).")
        return Verdict(True)

    def interaction_allowed(self, url: str) -> Verdict:
        host = host_of(url)
        if any(domain_matches(host, d) for d in self.view_only):
            return Verdict(
                False,
                f"{host} is a banking, payment or account-security site: "
                "JARVIS only reads there; you act yourself.",
            )
        return Verdict(True)


def sensitive_field(
    *,
    type_: str = "",
    name: str = "",
    id_: str = "",
    autocomplete: str = "",
    label: str = "",
    placeholder: str = "",
) -> str | None:
    """Why a form field must never be filled by AI input, or None if it is ordinary."""
    if type_.lower() == "password":
        return "it is a password field"
    if SENSITIVE_AUTOCOMPLETE.match(autocomplete or ""):
        return f"it asks for {autocomplete} (payment or security data)"
    for text in (name, id_, label, placeholder):
        if text and SENSITIVE_NAME.search(text):
            return f"it looks like a sensitive field (“{text[:40]}”)"
    return None


def looks_like_payment(url: str, page_text: str) -> str | None:
    if PAYMENT_URL.search(urlsplit(url).path or ""):
        return "the address looks like a checkout or payment page"
    hits = set(m.group(0).lower() for m in PAYMENT_WORDS.finditer(page_text[:20000]))
    if len(hits) >= 2:
        return (
            "the page asks for payment or order confirmation (" + ", ".join(sorted(hits)[:3]) + ")"
        )
    return None

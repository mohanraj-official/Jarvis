"""PermissionManager.decide(): table-driven (levels × risks × scope × grants × origin)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import BaseModel

from jarvis.contracts.policy import Effect, Grant, PolicyFile, ToolRule, Workspace
from jarvis.contracts.tools import (
    ExecutionContext,
    PermissionLevel,
    RiskFlag,
    StrictModel,
    ToolSpec,
    TrustLevel,
)
from jarvis.security.paths_guard import PathCheck
from jarvis.security.permissions import PermissionManager, decide
from jarvis.security.policy import LoadedPolicy, load_policy

pytestmark = pytest.mark.unit
R = RiskFlag
L = PermissionLevel
NOW = datetime(2026, 11, 19, tzinfo=UTC)


class A(StrictModel):
    path: str = "C:\\x"


class Out(BaseModel):
    ok: bool = True


def spec(name: str, level: L = L.NORMAL, risks: set[R] = frozenset(), **kw) -> ToolSpec:  # type: ignore[assignment]
    return ToolSpec(name=name, title=name, description="t", input_model=A, output_model=Out, level=level,
                    risks=frozenset(risks), supports_preview=True, **kw)  # fmt: skip


def policy(**rules: ToolRule) -> LoadedPolicy:
    tools = {k.replace("__", "."): v for k, v in rules.items()}
    return LoadedPolicy(
        PolicyFile(version=1, tools=tools, sensitive_paths=[], sensitive_names=[]),
        Path("p"),
        "x",
        False,
    )


ASK = ToolRule(default="ask", always_grant=True)
P = policy(
    fs__read_text=ToolRule(default="allow"), fs__write_text=ASK, fs__delete=ToolRule(default="ask"),
    web__submit=ToolRule(default="ask", session_grant=False), elevated__install=ToolRule(default="ask", session_grant=False),
    shop__pay=ToolRule(default="ask"), blocked__thing=ToolRule(default="deny"), sys__change=ToolRule(default="ask"),
)  # fmt: skip
USER = ExecutionContext(origin=TrustLevel.TRUSTED)
WEB = ExecutionContext(origin=TrustLevel.UNTRUSTED, untrusted_sources=["https://evil.example"])
WS = Workspace(id="w", path="C:\\Docs", label="Docs", access="read_write", created_at=NOW)


def chk(verdict: str, access: str = "read") -> PathCheck:
    return PathCheck("C:\\Docs\\a", Path("C:\\Docs\\a") if verdict != "rejected" else None, verdict, f"reason:{verdict}",  # type: ignore[arg-type]
                     WS if verdict == "inside" else None, access)  # type: ignore[arg-type]  # fmt: skip


def grant(
    pattern: str, *, persistent: bool, effect: str = "allow", expires=None, scope=None
) -> Grant:
    return Grant(id=f"g-{pattern}-{persistent}", tool_pattern=pattern, effect=effect, scope=scope or {},  # type: ignore[arg-type]
                 persistent=persistent, created_at=NOW, expires_at=expires)  # fmt: skip


@pytest.mark.parametrize(
    "name,level,risks,ctx,checks,grants,effect,allowed",
    [
        # L1 read inside scope: allow; outside: ask (no grants offered); sensitive/rejected: deny
        ("fs.read_text", L.READ, set(), USER, [chk("inside")], [], Effect.ALLOW, []),
        ("fs.read_text", L.READ, set(), USER, [chk("outside")], [], Effect.ASK, ["allow_once", "deny"]),
        ("fs.read_text", L.READ, set(), USER, [chk("sensitive")], [], Effect.DENY, []),
        ("fs.read_text", L.READ, set(), USER, [chk("rejected")], [], Effect.DENY, []),
        # untrusted origin may still read inside scope (L1, no risk)
        ("fs.read_text", L.READ, set(), WEB, [chk("inside")], [], Effect.ALLOW, []),
        # L2 write: ask with all three; writes outside scope / to read-only: deny
        ("fs.write_text", L.NORMAL, set(), USER, [chk("inside", "write")], [], Effect.ASK,
         ["allow_once", "allow_session", "allow_always", "deny"]),
        ("fs.write_text", L.NORMAL, set(), USER, [chk("outside", "write")], [], Effect.DENY, []),
        ("fs.write_text", L.NORMAL, set(), USER, [chk("read_only", "write")], [], Effect.DENY, []),
        # session and persistent allow grants turn ask into allow
        ("fs.write_text", L.NORMAL, set(), USER, [chk("inside", "write")], [grant("fs.write_text", persistent=True)], Effect.ALLOW, []),
        ("fs.write_text", L.NORMAL, set(), USER, [chk("inside", "write")], [grant("fs.*", persistent=False)], Effect.ALLOW, []),
        # expired grant ignored; deny grant wins
        ("fs.write_text", L.NORMAL, set(), USER, [chk("inside", "write")],
         [grant("fs.write_text", persistent=True, expires=NOW - timedelta(seconds=1))], Effect.ASK,
         ["allow_once", "allow_session", "allow_always", "deny"]),
        ("fs.write_text", L.NORMAL, set(), USER, [chk("inside", "write")],
         [grant("fs.write_text", persistent=True), grant("fs.*", persistent=True, effect="deny")], Effect.DENY, []),
        # untrusted origin: forced ask, grants ignored, no session/always buttons
        ("fs.write_text", L.NORMAL, set(), WEB, [chk("inside", "write")], [grant("fs.write_text", persistent=True)],
         Effect.ASK, ["allow_once", "deny"]),
        # destructive: session grant may allow, persistent may not; "always" never offered
        ("fs.delete", L.NORMAL, {R.DESTRUCTIVE}, USER, [chk("inside", "delete")], [], Effect.ASK,
         ["allow_once", "allow_session", "deny"]),
        ("fs.delete", L.NORMAL, {R.DESTRUCTIVE}, USER, [chk("inside", "delete")], [grant("fs.delete", persistent=False)], Effect.ALLOW, []),
        ("fs.delete", L.NORMAL, {R.DESTRUCTIVE}, USER, [chk("inside", "delete")], [grant("fs.delete", persistent=True)], Effect.ASK,
         ["allow_once", "allow_session", "deny"]),
        # irreversible / external communication: ask every time, grants ignored
        ("web.submit", L.NORMAL, {R.EXTERNAL_COMMUNICATION, R.IRREVERSIBLE, R.NETWORK}, USER, [], [grant("web.*", persistent=False)],
         Effect.ASK, ["allow_once", "deny"]),
        # L3: always ask, never remembered
        ("elevated.install", L.ELEVATED, {R.SYSTEM_CHANGE}, USER, [], [grant("elevated.*", persistent=False)], Effect.ASK,
         ["allow_once", "deny"]),
        # L3 from untrusted content: over the untrusted cap → deny
        ("elevated.install", L.ELEVATED, {R.SYSTEM_CHANGE}, WEB, [], [], Effect.DENY, []),
        # financial: always denied
        ("shop.pay", L.NORMAL, {R.FINANCIAL}, USER, [], [], Effect.DENY, []),
        # system change below L3: policy violation
        ("sys.change", L.NORMAL, {R.SYSTEM_CHANGE}, USER, [], [], Effect.DENY, []),
        # unknown tool / deny rule
        ("nothing.here", L.READ, set(), USER, [], [], Effect.DENY, []),
        ("blocked.thing", L.READ, set(), USER, [], [], Effect.DENY, []),
    ],
)  # fmt: skip
def test_decision_table(name, level, risks, ctx, checks, grants, effect, allowed) -> None:
    d = decide(spec(name, level, risks), ctx, P, checks, grants, NOW)
    assert d.effect is effect, d.reasons
    if effect is Effect.ASK:
        assert d.allowed_decisions == allowed
    assert d.reasons


def test_deny_codes() -> None:
    assert (
        decide(spec("shop.pay", risks={R.FINANCIAL}), USER, P, [], [], NOW).deny_code
        == "E_POLICY_VIOLATION"
    )
    assert decide(spec("nothing.here"), USER, P, [], [], NOW).deny_code == "E_PERMISSION_DENIED"


def test_untrusted_reason_names_the_source() -> None:
    d = decide(spec("fs.write_text"), WEB, P, [chk("inside", "write")], [], NOW)
    assert any("evil.example" in r for r in d.reasons)


def test_scoped_grant_only_covers_its_folder() -> None:
    g = grant("fs.write_text", persistent=True, scope={"path_prefix": "C:\\Docs"})
    inside = decide(spec("fs.write_text"), USER, P, [chk("inside", "write")], [g], NOW)
    assert inside.effect is Effect.ALLOW
    other = PathCheck("D:\\Other\\a", Path("D:\\Other\\a"), "inside", "", WS, "write")
    assert decide(spec("fs.write_text"), USER, P, [other], [g], NOW).effect is Effect.ASK


def test_manager_session_grants_are_memory_only_and_clearable() -> None:
    pm = PermissionManager(P)
    s = spec("fs.write_text")
    g = pm.make_grant(s, [chk("inside", "write")], persistent=False)
    assert g.scope == {"path_prefix": "C:\\Docs"}
    pm.add_grant(g)
    assert pm.decide(s, USER, [chk("inside", "write")]).effect is Effect.ALLOW
    assert pm.clear_session() == 1
    assert pm.decide(s, USER, [chk("inside", "write")]).effect is Effect.ASK


def test_shipped_policy_file_is_valid_and_covers_phase5_tools() -> None:
    lp = load_policy(Path(__file__).resolve().parents[3] / "config" / "permission_policy.toml")
    assert not lp.safe_mode, lp.error
    for tool in ("fs.list", "fs.stat", "fs.read_text", "sys.info"):
        rule = lp.rule_for(tool)
        assert rule and rule[1].default == "allow"
    assert lp.rule_for("web.submit")[1].session_grant is False  # type: ignore[index]
    assert lp.rule_for("totally.unknown") is None


def test_invalid_policy_starts_safe_mode(tmp_path: Path) -> None:
    bad = tmp_path / "p.toml"
    bad.write_text('version = 1\n[tools."fs.list"]\ndefault = "maybe"\n', encoding="utf-8")
    lp = load_policy(bad)
    assert lp.safe_mode and "invalid" in (lp.error or "")
    assert lp.policy.max_level_trusted == 1
    missing = load_policy(tmp_path / "nope.toml")
    assert missing.safe_mode and missing.checksum == ""

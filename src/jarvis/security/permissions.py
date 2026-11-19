"""PermissionManager (docs/12 §1–4).

``decide()`` is a pure function: ``(spec, ctx, policy, path checks, grants) → PolicyDecision``.
Rules, in order (the first that applies wins):

1. FINANCIAL risk → deny (E_POLICY_VIOLATION). JARVIS never pays or fills payment fields.
2. Level above the origin's maximum (trusted vs untrusted content) → deny.
3. No policy rule matches the tool, or the rule says deny → deny.
4. A path argument that was rejected, is sensitive, or needs write access to a read-only or
   unauthorised location → deny, with the reason.
5. A persistent or session *deny* grant → deny.
6. Base effect = the rule's default. Then forced **ask** for: level 3, DESTRUCTIVE /
   IRREVERSIBLE / EXTERNAL_COMMUNICATION / SYSTEM_CHANGE risks, untrusted origin (level ≥ 2 or
   any risk), and reading outside authorised locations.
7. An *allow* grant turns ask into allow, unless the call is level 3, untrusted, IRREVERSIBLE or
   EXTERNAL_COMMUNICATION (those ask every time), or DESTRUCTIVE without a session grant.

Which approval buttons are offered (docs/11 §6): *Allow once* and *Deny* always; *For this
session* unless the rule forbids it or the call is L3 / untrusted / irreversible / external /
outside authorised locations; *Always* only for L1/L2 rules with ``always_grant`` and none of
DESTRUCTIVE, IRREVERSIBLE, EXTERNAL_COMMUNICATION, FINANCIAL, SYSTEM_CHANGE.
"""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Iterable
from datetime import datetime

from jarvis.contracts.policy import Effect, Grant, PolicyDecision
from jarvis.contracts.tools import ExecutionContext, PermissionLevel, RiskFlag, ToolSpec, TrustLevel
from jarvis.core.clock import utc_now
from jarvis.core.ids import new_id
from jarvis.security.paths_guard import PathCheck
from jarvis.security.policy import LoadedPolicy

R = RiskFlag
NEVER_ALWAYS = {
    R.DESTRUCTIVE,
    R.IRREVERSIBLE,
    R.EXTERNAL_COMMUNICATION,
    R.FINANCIAL,
    R.SYSTEM_CHANGE,
}
ASK_EVERY_TIME = {R.IRREVERSIBLE, R.EXTERNAL_COMMUNICATION}


def _deny(reason: str, code: str = "E_PERMISSION_DENIED") -> PolicyDecision:
    return PolicyDecision(effect=Effect.DENY, reasons=[reason], deny_code=code)  # type: ignore[arg-type]


def grant_matches(
    grant: Grant, tool: str, checks: list[PathCheck], now: datetime, target: str | None = None
) -> bool:
    if grant.expires_at is not None and grant.expires_at <= now:
        return False
    if not fnmatch.fnmatchcase(tool, grant.tool_pattern):
        return False
    scoped_target = grant.scope.get("target")
    if scoped_target is not None and (target or "").casefold() != scoped_target.casefold():
        return False
    root = grant.scope.get("path_prefix")
    if root:
        root_key = os.path.normcase(os.path.normpath(root))
        for c in checks:
            if c.path is None:
                return False
            key = os.path.normcase(os.path.normpath(str(c.path)))
            if not (key == root_key or key.startswith(root_key.rstrip(os.sep) + os.sep)):
                return False
    return True


def decide(
    spec: ToolSpec,
    ctx: ExecutionContext,
    loaded: LoadedPolicy,
    checks: list[PathCheck],
    grants: Iterable[Grant],
    now: datetime | None = None,
    target: str | None = None,
) -> PolicyDecision:
    now = now or utc_now()
    policy = loaded.policy
    risks = set(spec.risks)
    untrusted = ctx.origin is TrustLevel.UNTRUSTED
    reasons: list[str] = []

    if R.FINANCIAL in risks:
        return _deny(
            "JARVIS never makes payments or fills in payment details.", "E_POLICY_VIOLATION"
        )
    cap = policy.max_level_untrusted if untrusted else policy.max_level_trusted
    if spec.level > cap:
        why = "content from a web page or file" if untrusted else "the policy"
        return _deny(
            f"Level {int(spec.level)} actions are not allowed for requests influenced by {why}."
        )
    if R.SYSTEM_CHANGE in risks and spec.level < PermissionLevel.ELEVATED:
        return _deny(
            "System changes must go through the elevated (level 3) path.", "E_POLICY_VIOLATION"
        )
    match = loaded.rule_for(spec.name)
    if match is None:
        return _deny(f"{spec.name} is not listed in the permission policy.")
    pattern, rule = match
    if rule.default == "deny":
        return _deny(f"The permission policy blocks {spec.name}.")

    outside = False
    for c in checks:
        if c.verdict in ("rejected", "sensitive"):
            return _deny(c.reason)
        if c.verdict == "read_only":
            return _deny(c.reason + " Change it to read and write on the Permissions page first.")
        if c.verdict == "outside":
            if c.access != "read":
                return _deny(c.reason + " Add it on the Permissions page to allow changes there.")
            outside = True
            reasons.append(c.reason)

    active = [g for g in grants if grant_matches(g, spec.name, checks, now, target)]
    deny_grant = next((g for g in active if g.effect == "deny"), None)
    if deny_grant is not None:
        return PolicyDecision(
            effect=Effect.DENY,
            reasons=["You chose to block this action."],
            deny_code="E_PERMISSION_DENIED",
            grant_id=deny_grant.id,
        )

    effect = Effect.ALLOW if rule.default == "allow" else Effect.ASK
    if rule.default == "ask":
        reasons.append(f"Policy “{pattern}” asks before this action.")
    forced: list[str] = []
    if spec.level >= PermissionLevel.ELEVATED:
        forced.append("Administrator actions always need your approval.")
    if risks & {R.DESTRUCTIVE, R.IRREVERSIBLE, R.EXTERNAL_COMMUNICATION, R.SYSTEM_CHANGE}:
        names = ", ".join(sorted(r.value.replace("_", " ") for r in risks & NEVER_ALWAYS))
        forced.append(f"Risky action ({names}).")
    if untrusted and (spec.level >= PermissionLevel.NORMAL or risks):
        src = ", ".join(ctx.untrusted_sources[:3]) or "a web page or file"
        forced.append(f"Requested after reading content from {src}.")
    if outside and not forced:
        effect = Effect.ASK  # the path reason above already explains it
    if forced:
        effect = Effect.ASK
        reasons.extend(forced)

    no_session = (
        not rule.session_grant
        or spec.level >= PermissionLevel.ELEVATED
        or untrusted
        or outside
        or bool(risks & ASK_EVERY_TIME)
    )
    may_always = (
        rule.always_grant
        and not no_session
        and spec.level <= PermissionLevel.NORMAL
        and not (risks & NEVER_ALWAYS)
    )
    allowed: list = ["allow_once"]
    if not no_session:
        allowed.append("allow_session")
    if may_always:
        allowed.append("allow_always")
    allowed.append("deny")

    if effect is Effect.ASK and not no_session:
        allow_grant = next((g for g in active if g.effect == "allow"), None)
        if allow_grant is not None and (R.DESTRUCTIVE not in risks or not allow_grant.persistent):
            return PolicyDecision(
                effect=Effect.ALLOW, reasons=["You allowed this earlier."], grant_id=allow_grant.id
            )
    return PolicyDecision(
        effect=effect, reasons=reasons or ["Allowed by policy."], allowed_decisions=allowed
    )


class PermissionManager:
    """Holds the loaded policy, the session grants (memory only) and persistent grants."""

    def __init__(self, loaded: LoadedPolicy, persistent: Iterable[Grant] = ()) -> None:
        self.loaded = loaded
        self.session_id = new_id()
        self._session: dict[str, Grant] = {}
        self._persistent: dict[str, Grant] = {g.id: g for g in persistent}

    def grants(self) -> list[Grant]:
        return [*self._persistent.values(), *self._session.values()]

    def decide(
        self,
        spec: ToolSpec,
        ctx: ExecutionContext,
        checks: list[PathCheck],
        target: str | None = None,
    ) -> PolicyDecision:
        return decide(spec, ctx, self.loaded, checks, self.grants(), target=target)

    def make_grant(
        self,
        spec: ToolSpec,
        checks: list[PathCheck],
        *,
        persistent: bool,
        target: str | None = None,
    ) -> Grant:
        scope: dict[str, str] = {}
        if spec.scope_arg is not None and target:
            scope["target"] = target
        roots = {str(c.workspace.path) for c in checks if c.workspace is not None}
        if len(roots) == 1:
            scope["path_prefix"] = roots.pop()
        return Grant(
            id=new_id(),
            tool_pattern=spec.name,
            effect="allow",
            scope=scope,
            persistent=persistent,
            created_at=utc_now(),
            note=f"Allowed {'always' if persistent else 'for this session'} from an approval",
        )

    def add_grant(self, grant: Grant) -> None:
        (self._persistent if grant.persistent else self._session)[grant.id] = grant

    def remove_grant(self, grant_id: str) -> Grant | None:
        return self._persistent.pop(grant_id, None) or self._session.pop(grant_id, None)

    def clear_session(self) -> int:
        n = len(self._session)
        self._session.clear()
        return n

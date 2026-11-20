"""ToolExecutor: the single path through which any tool runs (FR-SEC-002, NFR-SEC-002).

Pipeline (docs/11 §3.1, normative order):
 1. look up the tool                         → E_VALIDATION if unknown
 2. capability check                         → E_UNAVAILABLE
 3. strict argument validation               → E_VALIDATION
 4. path arguments: canonicalise + scope     (PathGuard; the tool receives canonical paths)
 5. PermissionManager.decide()               → deny: E_PERMISSION_DENIED / E_POLICY_VIOLATION
 6. ask → preview (if supported) → ApprovalService → reject/timeout: E_USER_REJECTED
 7. run under a TaskManager slot of the tool's resource class with the spec's timeout
                                             → E_TIMEOUT / E_CANCELLED / tool errors
 8. validate output against output_model, truncate to the output limit, redact, store the
    ``tool_calls`` row and an audit entry, publish ``tool.completed``.

Every outcome (including validation errors and denials) is recorded and audited.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from pydantic import BaseModel, ValidationError

from jarvis.contracts.approvals import ApprovalRequest
from jarvis.contracts.errors import ErrorCode, ErrorInfo, JarvisError
from jarvis.contracts.policy import Effect
from jarvis.contracts.tasks import TaskSpec
from jarvis.contracts.tools import (
    CallDecision,
    ExecutionContext,
    PermissionLevel,
    ToolCall,
    ToolCallSummary,
    ToolResult,
    ToolSpec,
    TrustLevel,
)
from jarvis.core.capabilities import CapabilityRegistry, CapabilityStatus
from jarvis.core.clock import utc_now
from jarvis.core.events import EventBus
from jarvis.core.ids import new_id, new_trace_id
from jarvis.core.redact import redact, redact_text
from jarvis.data.repos.security import GrantRepository, ToolCallRepository
from jarvis.security.approvals import ApprovalService
from jarvis.security.audit import AuditLog
from jarvis.security.paths_guard import PathCheck, PathGuard
from jarvis.security.permissions import PermissionManager
from jarvis.tasks.manager import TaskManager
from jarvis.tools import paths as tool_paths
from jarvis.tools.base import Tool
from jarvis.tools.limits import Limits, truncate_output
from jarvis.tools.registry import ToolRegistry

log = logging.getLogger(__name__)
# Tools whose interrupted task can be resumed after a restart: they keep their own checkpoint
# (media transcription resumes at the last finished 30 s window).
RESUMABLE_TOOLS = frozenset({"media.transcribe", "media.subtitles", "media.summarize"})
SUMMARY_CHARS = 300


def _error(code: ErrorCode, message: str, hint: str | None = None) -> ErrorInfo:
    return ErrorInfo(code=code, message=message, hint=hint)


class ToolExecutor:
    def __init__(
        self,
        registry: ToolRegistry,
        permissions: PermissionManager,
        guard: PathGuard,
        approvals: ApprovalService,
        audit: AuditLog,
        calls: ToolCallRepository,
        grants: GrantRepository,
        tasks: TaskManager,
        bus: EventBus,
        capabilities: CapabilityRegistry,
        limits: Limits,
        *,
        running_elevated: bool = False,
    ) -> None:
        self.registry = registry
        self.permissions = permissions
        self.guard = guard
        self.approvals = approvals
        self.audit = audit
        self.calls = calls
        self.grants = grants
        self.tasks = tasks
        self.bus = bus
        self.capabilities = capabilities
        self.limits = limits
        self.running_elevated = running_elevated
        self.stop = None  # security.emergency_stop.EmergencyStop (set by services)

    # ------------------------------------------------------------------------------------
    async def execute(self, call: ToolCall, ctx: ExecutionContext | None = None) -> ToolResult:
        ctx = ctx or ExecutionContext(session_id=self.permissions.session_id)
        ctx.call_id = call.call_id = call.call_id or new_id()
        if not ctx.session_id:
            ctx.session_id = self.permissions.session_id
        started = time.perf_counter()
        tool = self.registry.get(call.tool)
        spec = tool.spec if tool else None
        safe_args = redact(call.args)
        await self.calls.start(
            call_id=call.call_id,
            tool=call.tool,
            agent_id=ctx.agent_id,
            args=safe_args,
            level=int(spec.level) if spec else 1,
            risks=sorted(spec.risks) if spec else [],
            origin=ctx.origin.value,
            task_id=ctx.task_id,
            conversation_id=ctx.conversation_id,
        )
        self._publish("tool.started", call, ctx, spec, "running")
        decision: CallDecision | None = None
        try:
            if self.stop is not None and self.stop.active:  # emergency stop (Phase 16)
                decision = "denied_policy"
                self.stop.check()
            if tool is None or spec is None:
                raise JarvisError(
                    _error(ErrorCode.VALIDATION, f"There is no tool called “{call.tool}”.")
                )
            if spec.capability:
                cap = self.capabilities.get(spec.capability)
                if cap is None or cap.status not in (
                    CapabilityStatus.AVAILABLE,
                    CapabilityStatus.EXPERIMENTAL,
                ):
                    detail = cap.detail if cap else "not set up"
                    raise JarvisError(
                        _error(ErrorCode.UNAVAILABLE, f"{spec.title} is unavailable: {detail}")
                    )
            if ctx.allowed_tools is not None and spec.name not in ctx.allowed_tools:
                decision = "denied_policy"
                raise JarvisError(_error(
                    ErrorCode.POLICY_VIOLATION,
                    f"The {ctx.agent_id} agent may not use {spec.name}.",
                    "Only the tools in its allowlist (config/agents.toml) are available to it.",
                ))  # fmt: skip
            if ctx.max_level is not None and spec.level > ctx.max_level:
                decision = "denied_policy"
                raise JarvisError(_error(
                    ErrorCode.POLICY_VIOLATION,
                    f"{spec.title} needs level {int(spec.level)}; the {ctx.agent_id} agent "
                    f"is limited to level {int(ctx.max_level)}.",
                ))  # fmt: skip
            if self.running_elevated and spec.level >= PermissionLevel.NORMAL:
                raise JarvisError(_error(
                    ErrorCode.POLICY_VIOLATION,
                    "JARVIS is running as administrator, so it refuses to change anything.",
                    "Close JARVIS and start it normally (not with “Run as administrator”).",
                ))  # fmt: skip
            args = self._validate(spec, call.args)
            located = tool_paths.locate(spec, args)
            checks = [self.guard.check(loc.raw, loc.access) for loc in located]
            await tool.precheck(args, ctx)
            extra = tool.extra_risks(args)
            if extra:
                spec = spec.model_copy(update={"risks": spec.risks | extra})
            target = tool.scope_target(args)
            policy = self.permissions.decide(spec, ctx, checks, target)
            if policy.effect is Effect.DENY:
                decision = "denied_policy"
                code = ErrorCode(policy.deny_code or ErrorCode.PERMISSION_DENIED)
                raise JarvisError(_error(code, " ".join(policy.reasons), self._deny_hint(checks)))
            if policy.effect is Effect.ASK:
                decision = await self._ask(
                    tool, spec, call, ctx, args, checks, policy.allowed_decisions, policy.reasons,
                    target,
                )  # fmt: skip
            else:
                decision = "auto_allowed"
            args = self._with_canonical_paths(spec, args, checks)
            output = await self._run(tool, spec, args, ctx)
            payload, truncated = truncate_output(
                output.model_dump(mode="json"), self.limits.max_output_bytes
            )
            result = ToolResult(
                call_id=call.call_id,
                tool=spec.name,
                status="ok",
                output=payload,
                trust=spec.output_trust,
                decision=decision,
                truncated=truncated,
            )
        except JarvisError as exc:
            result = self._failed(call, spec, exc.info, decision)
        except asyncio.CancelledError:
            result = self._failed(call, spec, _error(ErrorCode.CANCELLED, "Cancelled."), decision)
            await asyncio.shield(self._finish(call, ctx, spec, result, started))
            raise
        except Exception as exc:  # a bug in a tool: never leak details to the model
            trace = new_trace_id()
            log.exception("tool crashed", extra={"tool": call.tool, "trace_id": trace})
            info = ErrorInfo(
                code=ErrorCode.INTERNAL,
                message=f"{call.tool} failed unexpectedly ({type(exc).__name__}).",
                hint="Details are in the log file.",
                trace_id=trace,
            )
            result = self._failed(call, spec, info, decision)
        await self._finish(call, ctx, spec, result, started)
        return result

    # -- steps ----------------------------------------------------------------------------
    def _validate(self, spec: ToolSpec, raw: dict[str, Any]) -> BaseModel:
        try:
            return spec.input_model.model_validate(raw)
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"
                for e in exc.errors()[:5]
            )
            raise JarvisError(
                _error(ErrorCode.VALIDATION, f"Invalid arguments for {spec.name}: {problems}")
            ) from None

    @staticmethod
    def _with_canonical_paths(
        spec: ToolSpec, args: BaseModel, checks: list[PathCheck]
    ) -> BaseModel:
        if not spec.path_args:
            return args
        located = tool_paths.locate(spec, args)
        return tool_paths.replace(args, located, [str(c.path) if c.path else None for c in checks])

    @staticmethod
    def _deny_hint(checks: list[PathCheck]) -> str | None:
        if any(c.verdict in ("outside", "read_only") for c in checks):
            return "Authorised locations are managed on the Permissions page."
        return None

    async def _ask(
        self,
        tool: Tool,
        spec: ToolSpec,
        call: ToolCall,
        ctx: ExecutionContext,
        args: BaseModel,
        checks: list[PathCheck],
        allowed: list,
        reasons: list[str],
        target: str | None = None,
    ) -> CallDecision:
        preview = None
        if spec.supports_preview:
            preview = await asyncio.wait_for(
                tool.preview(self._with_canonical_paths(spec, args, checks), ctx), 30
            )
        destructive = bool({"destructive", "irreversible"} & {r.value for r in spec.risks})
        req = ApprovalRequest(
            id=new_id(),
            call_id=call.call_id,
            tool=spec.name,
            title=spec.title,
            level=spec.level,
            risks=sorted(spec.risks),
            user_intent=ctx.user_intent,
            rationale=call.rationale,
            args_summary={
                k: redact_text(str(v))[:200]
                for k, v in redact(args.model_dump(mode="json")).items()
            },
            preview=preview,
            untrusted_sources=list(ctx.untrusted_sources),
            conversation_id=ctx.conversation_id,
            allowed_decisions=allowed,
            default_decision="deny",
            requested_at=utc_now(),
            expires_at=self.approvals.new_expiry(),
        )
        if reasons:
            req.args_summary = {"why": " ".join(reasons)[:300], **req.args_summary}
        _ = destructive  # the UI never maps Enter to an allow button (default_decision="deny")
        d = await self.approvals.request(req)
        if d.decision in ("allow_session", "allow_always"):
            grant = self.permissions.make_grant(
                spec, checks, persistent=d.decision == "allow_always", target=target
            )
            if grant.persistent:
                await self.grants.add(grant)
            self.permissions.add_grant(grant)
            await self.audit.append(
                actor="user",
                action="grant.added",
                target=spec.name,
                level=int(spec.level),
                outcome=d.decision,
                details={"grant_id": grant.id, "scope": grant.scope},
            )
        if d.decision == "timeout":
            raise JarvisError(
                _error(
                    ErrorCode.USER_REJECTED,
                    "No answer within the time limit, so the action was not run.",
                    "Ask again when you are at the computer.",
                )
            )
        if d.decision == "deny":
            raise JarvisError(_error(ErrorCode.USER_REJECTED, "You declined this action."))
        return "approved"

    async def _run(
        self, tool: Tool, spec: ToolSpec, args: BaseModel, ctx: ExecutionContext
    ) -> BaseModel:
        timeout = spec.timeout_s

        async def body(task_ctx: Any = None) -> BaseModel:
            if task_ctx is not None:
                ctx.cancel = task_ctx.cancel
                ctx.progress = task_ctx.progress
                ctx.pause_point = task_ctx.wait_if_paused
            ctx.progress = self._progress_relay(ctx, ctx.progress)
            try:
                async with asyncio.timeout(timeout):
                    out = await tool.run(args, ctx)  # the only call site of Tool.run (NFR-SEC-002)
            except TimeoutError:
                raise JarvisError(
                    _error(
                        ErrorCode.TIMEOUT,
                        f"{spec.title} took longer than {timeout:g} s and was stopped.",
                    )
                ) from None
            return self._check_output(spec, out)

        if ctx.task_id is not None:  # already inside a task (an agent turn): reuse its slot
            return await body()

        async def as_task(task_ctx: Any) -> dict[str, Any]:
            return {"output": (await body(task_ctx)).model_dump(mode="json")}

        resumable = spec.name in RESUMABLE_TOOLS
        handle = await self.tasks.submit(
            TaskSpec(
                pausable=spec.batch,
                kind=f"tool.{spec.name}",
                title=spec.title,
                resource_class=spec.resource_class,
                priority=60,
                notify="on_failure",
                timeout_s=timeout + 5,
                requested_by=ctx.agent_id,
                resumable=resumable,
                input={"tool": spec.name, "args": args.model_dump(mode="json")}
                if resumable
                else {},
            ),
            as_task,
        )
        try:
            snap = await handle.wait()
        except asyncio.CancelledError:
            await asyncio.shield(self.tasks.cancel(handle.id))
            raise
        if snap.status.value == "succeeded" and snap.result is not None:
            return spec.output_model.model_validate(snap.result["output"])
        if snap.error is not None:
            raise JarvisError(snap.error)
        raise JarvisError(_error(ErrorCode.CANCELLED, "The action was cancelled."))

    async def resumer(self, snap: Any, checkpoint: Any) -> Any:
        """Rebuild an interrupted tool task (Phase 15) for tools that keep their own checkpoint.
        The call goes through the whole pipeline again as UNTRUSTED, so permissions are checked
        anew and anything that changes files is asked again (docs/12, prompt 15 §10)."""
        tool, args = (snap.input or {}).get("tool"), (snap.input or {}).get("args")
        if (
            tool not in RESUMABLE_TOOLS
            or not isinstance(args, dict)
            or self.registry.get(tool) is None
        ):
            return None

        async def run(task_ctx: Any) -> dict[str, Any]:
            ctx = ExecutionContext(
                agent_id="assistant", origin=TrustLevel.UNTRUSTED, task_id=task_ctx.task_id,
                untrusted_sources=["resumed after JARVIS restarted"], cancel=task_ctx.cancel,
                progress=task_ctx.progress, pause_point=task_ctx.wait_if_paused,
            )  # fmt: skip
            result = await self.execute(ToolCall(tool=tool, args=args), ctx)
            if result.status != "ok":
                raise JarvisError(
                    result.error or _error(ErrorCode.EXTERNAL, f"{tool} {result.status}")
                )
            return {"output": result.output}

        return run

    @staticmethod
    def _check_output(spec: ToolSpec, out: Any) -> BaseModel:
        if isinstance(out, spec.output_model):
            return out
        try:
            return spec.output_model.model_validate(
                out.model_dump() if isinstance(out, BaseModel) else out
            )
        except ValidationError:
            raise JarvisError(
                _error(ErrorCode.INTERNAL, f"{spec.name} returned an unexpected result.")
            ) from None

    # -- recording ------------------------------------------------------------------------
    def _failed(
        self, call: ToolCall, spec: ToolSpec | None, info: ErrorInfo, decision: CallDecision | None
    ) -> ToolResult:
        status = {
            ErrorCode.PERMISSION_DENIED: "denied",
            ErrorCode.POLICY_VIOLATION: "denied",
            ErrorCode.USER_REJECTED: "denied",
            ErrorCode.CANCELLED: "cancelled",
            ErrorCode.TIMEOUT: "timeout",
        }.get(info.code, "error")
        if info.code is ErrorCode.USER_REJECTED and decision is None:
            decision = "timed_out_approval" if "time limit" in info.message else "rejected_user"
        return ToolResult(
            call_id=call.call_id,
            tool=spec.name if spec else call.tool,
            status=status,
            error=info,  # type: ignore[arg-type]
            trust=TrustLevel.TRUSTED,
            decision=decision,
        )

    async def _finish(
        self,
        call: ToolCall,
        ctx: ExecutionContext,
        spec: ToolSpec | None,
        result: ToolResult,
        started: float,
    ) -> None:
        result.duration_ms = int((time.perf_counter() - started) * 1000)
        summary = None
        if result.output is not None:
            summary = redact_text(json.dumps(result.output, ensure_ascii=False, default=str))[
                :SUMMARY_CHARS
            ]
        elif result.error is not None:
            summary = redact_text(result.error.message)[:SUMMARY_CHARS]
        await self.calls.finish(
            call.call_id,
            status=result.status,
            decision=result.decision,
            error_code=result.error.code.value if result.error else None,
            result_summary=summary,
            duration_ms=result.duration_ms,
        )
        result.audit_seq = await self.audit.append(
            actor=ctx.agent_id,
            action="tool.call",
            target=result.tool,
            level=int(spec.level) if spec else None,
            outcome=result.status,
            details={
                "call_id": call.call_id,
                "decision": result.decision,
                "origin": ctx.origin.value,
                "args": redact(call.args),
                "error_code": result.error.code.value if result.error else None,
                "duration_ms": result.duration_ms,
                "truncated": result.truncated,
            },
        )
        self._publish("tool.completed", call, ctx, spec, result.status, result)

    def _publish(
        self,
        topic: str,
        call: ToolCall,
        ctx: ExecutionContext,
        spec: ToolSpec | None,
        status: str,
        result: ToolResult | None = None,
    ) -> None:
        self.bus.publish(
            topic,
            ToolCallSummary(
                call_id=call.call_id,
                tool=call.tool,
                title=spec.title if spec else call.tool,
                agent_id=ctx.agent_id,
                level=spec.level if spec else 1,
                status=status,  # type: ignore[arg-type]
                decision=result.decision if result else None,
                error_code=result.error.code.value if result and result.error else None,
                error=result.error.message if result and result.error else None,
                duration_ms=result.duration_ms if result else None,
                conversation_id=ctx.conversation_id,
                undo_id=(result.output or {}).get("undo_id") if result else None,
                inputs=_files(call.args.get("paths") or [call.args.get("path")]),
                outputs=_files((result.output or {}).get("outputs")) if result else [],
                meta=_files((result.output or {}).get("meta")) if result else [],
            ),
        )

    def _progress_relay(self, ctx: ExecutionContext, inner):
        """Also publish ``tool.progress`` (at most ~4 per second) so the chat's action card
        can show progress for a call that runs inside an assistant turn."""
        last = [0.0]

        def relay(fraction: float | None, message: str | None) -> None:
            inner(fraction, message)
            now = time.monotonic()
            if now - last[0] < 0.25 and fraction not in (0.0, 1.0):
                return
            last[0] = now
            self.bus.publish(
                "tool.progress",
                {"call_id": ctx.call_id, "conversation_id": ctx.conversation_id,
                 "fraction": fraction, "message": message},
            )  # fmt: skip

        return relay


def _files(value) -> list[str]:
    """Up to 8 file paths from a tool's arguments or output (for result previews)."""
    if isinstance(value, list):
        return [str(v) for v in value[:8] if isinstance(v, str)]
    return []

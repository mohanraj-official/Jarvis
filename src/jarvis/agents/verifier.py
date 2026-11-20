"""Step verification (FR-ORC-005, prompt 14 §8.4): deterministic checks where possible (file
exists, URL visited, tests passed, tool succeeded), an LLM yes/no only as the last resort."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path

from jarvis.contracts.agents import AgentResult, SuccessCheck, Verification

Ask = Callable[[str, str, int], Awaitable[str]]  # (system, user, max tokens) → text

LLM_CHECK = (
    "You check whether one step of a task was completed. Answer with exactly YES or NO on the "
    "first line, then one short reason. Judge only from the step result shown."
)


def _ok_results(result: AgentResult, tool: str = "") -> list:
    return [r for s in result.steps for c, r in zip(s.tool_calls, s.results, strict=False)
            if r.status == "ok" and (not tool or c.tool == tool)]  # fmt: skip


def _all_text(result: AgentResult) -> str:
    parts = [result.answer or ""]
    for s in result.steps:
        for c, r in zip(s.tool_calls, s.results, strict=False):
            parts.append(json.dumps(c.args, ensure_ascii=False, default=str))
            if r.status == "ok":
                parts.append(json.dumps(r.output, ensure_ascii=False, default=str)[:20000])
    parts += [a.value for a in result.artifacts]
    return "\n".join(parts)


async def verify(check: SuccessCheck, result: AgentResult, ask: Ask | None = None) -> Verification:
    if result.status != "succeeded":
        return Verification(ok=False, method="none", detail=f"the agent ended with {result.status}")
    kind, value = check.kind, check.value.strip()
    if kind == "tool_ok":
        ok = bool(_ok_results(result, value))
        what = value or "a tool"
        if not ok and not value and not any(s.tool_calls for s in result.steps):
            return Verification(ok=bool((result.answer or "").strip()), method="answer_nonempty",
                                detail="no tool was needed; an answer was given")  # fmt: skip
        return Verification(
            ok=ok, method="tool_ok", detail=f"{what} {'succeeded' if ok else 'did not succeed'}"
        )
    if kind == "file_exists":
        if not value:
            return Verification(ok=False, method="file_exists", detail="no path to check")
        exists = await asyncio.to_thread(Path(value).exists)
        return Verification(
            ok=exists,
            method="file_exists",
            detail=f"{value} {'exists' if exists else 'is missing'}",
        )
    if kind == "url_contains":
        ok = bool(value) and value.lower() in _all_text(result).lower()
        return Verification(
            ok=ok, method="url_contains", detail=f"{'visited' if ok else 'no visit to'} {value}"
        )
    if kind == "tests_passed":
        for r in _ok_results(result, "dev.run") + _ok_results(result, "dev.fix_tests"):
            out = r.output or {}
            if out.get("exit_code") == 0 or str(out.get("result", "")).lower() in (
                "passed",
                "fixed",
                "already passing",
            ):
                return Verification(
                    ok=True, method="tests_passed", detail=out.get("tests") or "tests passed"
                )
        return Verification(ok=False, method="tests_passed", detail="no passing test run")
    if kind == "answer_nonempty":
        ok = bool((result.answer or "").strip())
        return Verification(
            ok=ok, method="answer_nonempty", detail="answer given" if ok else "empty answer"
        )
    # llm: last resort
    if ask is None:
        return Verification(ok=bool((result.answer or "").strip()), method="answer_nonempty",
                            detail="no model available for the check; answer present")  # fmt: skip
    reply = await ask(
        LLM_CHECK, f"Step goal: {value}\n\nStep result:\n{_all_text(result)[:4000]}", 40
    )
    first = reply.strip().splitlines()[0].strip().upper() if reply.strip() else ""
    return Verification(ok=first.startswith("YES"), method="llm", detail=reply.strip()[:200])

# Phase 14 — Multi-Agent Orchestration

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Replace the interim single-agent loop (Phase 6) with a tested orchestrator: agent definitions in `config/agents.toml`, a Main Assistant router (answer / tool calls / delegate / plan / ask user), a planner producing explicit, user-visible plans for multi-step work, specialist agents for **completed** modules only, strict permission intersection, step verification, bounded retries, loop detection, run traces, and an Agents page.

## 2. Documentation to read
`docs/11` §4 (all), `09` M14, `12` §6, `14` (parent/child tasks), `19` ADR-007, `02` (all scenarios), checklist ORC.

## 3. Preconditions
- [ ] Phases 1–13 *Completed* or explicitly deferred; tests pass. Agents are defined only for capabilities whose phases are complete.
- [ ] Routing evaluation baseline from Phase 3 `scripts/eval_routing.py` available.

## 4. Dependencies
None (custom orchestrator, ADR-007).

## 5. Files
```
config/agents.toml                         (main, research, system, browser, coding, files, memory, voice, vision, creative — enabled per capability)
src/jarvis/agents/{base,registry,orchestrator,router,planner,verifier,limits,trace}.py
src/jarvis/agents/prompts/{main,research,system,browser,coding,files,memory,vision,creative,planner}.md
src/jarvis/agents/single_loop.py           (removed or reduced to a thin wrapper — update all references)
src/jarvis/ui/pages/agents.py, ui/components/{plan_card,trace_view}.py
scripts/eval_routing.py (extended prompt set ≥ 60 cases with expected route/tool)
tests/unit/agents/*, tests/integration/test_orchestrator.py (FakeProvider scripts), tests/security/test_agent_permissions.py
```

## 6. Depends on
Everything before; especially Phase 5 executor and Phase 6 loop behaviour (keep chat UX identical or better).

## 7. Interfaces
`AgentSpec`, `AgentRequest`, `AgentResult`, `Decision`, `Plan` exactly per `docs/11` §4; `Orchestrator.handle()` per `docs/09` M14.

## 8. Implementation requirements
1. Registry loads/validates `agents.toml` (unknown tools in allowlist → startup error; disabled if capability missing, with reason).
2. Router: Fast or Balanced profile with structured `Decision`; few-shot examples; fallback to Main agent answer when confidence/parse fails.
3. Planner: for requests needing > 2 tool steps or multiple agents, produce `Plan`; show plan card (steps, agents, expected tools, approvals needed); user can Run / Edit (remove steps) / Cancel. Simple single-step tool requests skip planning.
4. Execution: each step = child task; agent loop with limits (`docs/12` §9); verifier checks `success_check` (deterministic where possible: file exists, URL matches, test passed; LLM check only as last resort).
5. Delegation: context passed is minimal (goal + needed artifacts), trust labels preserved; effective permissions = intersection (`docs/11` §4.2); delegation depth ≤ 2.
6. Loop detection: identical tool+args repeated 3× or no progress across 3 steps → stop with `limit_reached`.
7. Retries: only retryable errors, max 2 per step.
8. Traces: every decision, plan, step, tool call recorded as task events; trace view in Agents page and from chat.
9. Agents page: list with status (enabled/disabled + reason), allowed tools, model profile, recent runs.
10. Re-run routing eval; record accuracy; if below 85 % on the fixed set, adjust prompts/examples or default router to Balanced; record result.

## 9. UI/UX
Plan card in chat; step progress; ability to cancel whole run or single step; trace viewer with collapsible steps; no hidden autonomous runs.

## 10. Security
Tests: agent tries tool outside allowlist → denied; delegated agent cannot exceed caller level; untrusted content in research results cannot add new steps without user approval; max-limit enforcement.

## 11. Error handling
Model returns invalid decision (repair once, then ask user); step failure → report with options (retry/skip/cancel); missing capability mid-run.

## 12. Async
Runs are parent tasks with child tasks; cancellation cascades; UI responsive with multiple concurrent runs (io-bound) but only one `llm` at a time.

## 13. Unit tests
agents.toml validation; permission intersection; loop detector; verifier checks; plan editing.

## 14. Integration tests
Scripted-LLM runs for SC-03, SC-06, SC-10, SC-13 multi-step; injection scenario SC-19 through orchestrator; live routing eval recorded.

## 15. Acceptance criteria
FR-ORC-001…007 with evidence; routing accuracy recorded; no regression in Phase 6/7 scenario tests.

## 16. Documentation
`docs/11` (if contracts refined — bump CONTRACT_VERSION + ADR), `docs/09`, status files, checklist, `NEXT_STEP.md` → Phase 15.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.

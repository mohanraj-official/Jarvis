# Next Step

## Phase 14: Multi-agent orchestration
Prompt: [prompts/14_AGENT_ORCHESTRATION.md](prompts/14_AGENT_ORCHESTRATION.md)

### Goal
Replace the interim single-agent tool loop with a tested orchestrator:
- agent definitions (`config/agents.toml`), only for completed modules;
- a main assistant that answers, calls tools, delegates, plans or asks you;
- visible plans for multi-step work, step verification, bounded retries and loop detection;
- strict permission intersection (an agent never gets more rights than you gave);
- run traces and an Agents page.

### Prerequisites
- [x] Phases 1–13 completed; `scripts\check.ps1` passes.
- [ ] Routing baseline (`scripts/eval_routing.py`) extended to at least 60 cases during the phase.
- No downloads expected (custom orchestrator, ADR-007). Any model change would be asked first.

### How to start
Say **START NEXT MODULE**.

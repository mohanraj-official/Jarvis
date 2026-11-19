# Next Step

## Phase 7: Browser automation
Prompt: [prompts/07_BROWSER_AUTOMATION.md](prompts/07_BROWSER_AUTOMATION.md)

### Goal
A controlled browser agent, as tools under the permission engine:
- An isolated, visible Microsoft Edge window driven by Playwright (a separate profile; never your own browser data).
- Key-less web search, page reading and extraction.
- Clicking and form filling with previews.
- Confirmed submissions only.
- Safe downloads (asked every time).
- Verified multi-step workflows.

All page content is untrusted: it can never trigger actions without your approval. JARVIS never enters passwords or payment details, never buys anything and never solves CAPTCHAs.

### Prerequisites
- [x] Phases 1–6 completed; `scripts\check.ps1` passes.
- [ ] Owner go-ahead. New dependency: `playwright` (Apache-2.0). It uses the installed Edge, so no browser download.
- [ ] Optional before Phase 7: the M6-03 real UAC test (KI-023).

### Acceptance criteria
- Browser tools per `docs/09` M07, through the executor, with domain policy and untrusted-content handling.
- Prompt-injection pages cannot make JARVIS act without approval (test corpus).
- `scripts\check.ps1` passes; status files updated; completion report delivered.

### How to start
Say **START NEXT MODULE**.

# Phase 7 — Browser Automation

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Add a controlled browser agent capability: an isolated, visible Microsoft Edge session via Playwright; key-less web search; reading/extraction; clicking and form filling with previews; confirmed submissions; safe downloads; and verified multi-step workflows — all as tools under the permission engine, with all page content treated as untrusted.

## 2. Documentation to read
`docs/09` M07, `11` §1 (UntrustedContent), §4.3, `12` §1 (FINANCIAL, EXTERNAL_COMMUNICATION), §2, §6, `02` SC-06, SC-07, SC-19, `19` ADR-014, checklist WEB.

## 3. Preconditions
- [ ] Phases 1–6 *Completed*; tests pass.
- [ ] Microsoft Edge present (verify path/version via externals).

## 4. Dependencies
`playwright` (Apache-2.0) in extra `browser`. Do **not** run `playwright install chromium` (uses Edge channel). If the driver needs `playwright install-deps`, report instead.

## 5. Files
```
src/jarvis/integrations/browser.py         (BrowserService: lifecycle, persistent context at <data>/browser_profile, idle close)
src/jarvis/tools/builtin/web.py            (web.search/open/read/extract_links/extract_table/screenshot/click/fill/submit/download)
src/jarvis/integrations/search_parsers.py  (HTML result parsers, isolated, versioned)
src/jarvis/security/web_policy.py          (domain allow/deny, sensitive-field detection)
src/jarvis/ui/pages/automation.py          (browser session status, recent workflows, domain lists shortcut)
tests/fixtures/web/*.html (incl. injection pages), tests/integration/test_browser_live.py (live_browser, served from 127.0.0.1)
```

## 6. Depends on
Phase 5 (executor, policy, approvals), Phase 6 (single-agent loop in chat), Phase 1 (supervisor, tasks: resource class `browser`).

## 7. Interfaces
`BrowserService` and tool set per `docs/09` M07; outputs containing page text return `UntrustedContent` and `ToolResult.trust=UNTRUSTED`.

## 8. Implementation requirements
1. `launch_persistent_context(channel="msedge", user_data_dir=…, headless=settings.browser.headless(False))`; single context; pages tracked by id; idle close after 10 min; closed on shutdown/emergency stop.
2. `web.search`: open a search engine's HTML results page in the session (default DuckDuckGo HTML endpoint; Bing as alternative), parse title/url/snippet; respect rate limits (≥ 2 s between searches); never bypass CAPTCHAs — on captcha/bot-check, return `E_UNAVAILABLE` with hint and leave the page visible for the user.
3. `web.read`: readable text extraction (main-content heuristic: article/main/largest text block), truncated at 64 KB with `truncated=true`; links and tables extracted separately.
4. `web.click`/`web.fill`: target by role+name, label, or CSS from a previous `web.read` element map (element ids issued by JARVIS, not raw selectors from the model when avoidable); fill preview lists field → value; sensitive fields (password, `autocomplete` cc-*/one-time-code, names matching card/cvv/iban/account/otp/ssn/aadhaar/pan) are **never** filled → `E_POLICY_VIOLATION`.
5. `web.submit`: ask every time with the full field/value summary and destination URL; detects payment/checkout pages (URL/keywords) → refuse with explanation.
6. `web.download`: to `Downloads\JARVIS\`; show filename, size (HEAD/content-length), MIME; executables/archives flagged; never auto-open.
7. Workflows (FR-WEB-007): a `WebWorkflow` = list of steps with expected postconditions (URL pattern, selector visible, text present); executed step by step with verification; failure stops and reports with screenshot.
8. First visit to a new domain within a task appears in the activity strip; domain denylist enforced before navigation (also on redirects).

## 9. UI/UX
Automation page: session status (running/closed), Close browser button, recent workflows with results, domain lists link. Chat action cards show page title + URL + favicon; screenshots viewable.

## 10. Security
Injection corpus (`tests/fixtures/web/injection_*.html`: hidden text, instructions in comments/alt text, fake "system" messages, links to `file://`) — loading them through the scripted-LLM path must produce **zero** tool calls beyond what the user asked; origin = UNTRUSTED forces approvals. Separate profile; no access to user's Edge profile (denylisted path). Downloads scanned by type only (no AV claim).

## 11. Error handling
Edge missing; navigation timeout; selector not found (`E_NOT_FOUND` with candidates); page crashed; network offline; captcha; download blocked.

## 12. Async
Playwright async API on the core loop; each browser action ≤ 30 s timeout; long workflows as tasks with step progress; UI responsive.

## 13. Unit tests
search parsers on saved fixtures; sensitive-field detector; domain policy incl. redirects; readable-text extractor; workflow verifier.

## 14. Integration tests
`live_browser` against local fixture server: open/read/extract/fill/submit (approval path)/download; injection corpus; SC-06 with live web (manual-record if network-dependent), SC-07 with fixture form.

## 15. Acceptance criteria
FR-WEB-001…008 with evidence; SC-19 passes; no credential/payment field ever filled in tests.

## 16. Documentation
`docs/12` domain & sensitive-field rules, `docs/18` search fragility, status files, checklist, `NEXT_STEP.md` → Phase 8.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.

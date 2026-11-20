# 12 — Permission and Security

Security is enforced in code by one path: **LLM/agent proposes → `ToolExecutor` validates → `PermissionManager` decides → `ApprovalService` asks the user when required → tool runs with limits → `AuditLog` records.** Nothing else may execute actions.

## 1. Permission levels

| Level | Name | Examples | Default decision |
|---|---|---|---|
| L1 | Read-only | List/read files in authorised locations, process list, system info, screenshot + OCR (visible indicator), read web page, search memory | **Allow** inside scope; **ask** outside authorised locations; **deny** sensitive paths |
| L2 | Normal user operations | Create/edit/move files, launch/close apps, run command templates, browse/click/fill, git commit, add memory | **Ask** (offer *allow for this session*); user may grant *always* for non-risky tools |
| L3 | Elevated | Install/uninstall software via winget, start/stop allowlisted services, change protected settings | **Always ask** + Windows UAC through the elevated helper; never remembered |

### Risk overrides (apply at any level)

| Risk flag | Rule |
|---|---|
| DESTRUCTIVE | Preview mandatory; ask every time unless grant explicitly allows for the session; Recycle Bin preferred |
| IRREVERSIBLE | Ask every time; cannot be granted "always" or "session" |
| EXTERNAL_COMMUNICATION | Ask every time (form submit, git push, sending anything) with exact content shown |
| FINANCIAL | **Deny** for AI-originated input: JARVIS never fills payment/card/bank fields or confirms purchases; the user does those manually |
| SYSTEM_CHANGE | L3 path only |
| NETWORK | Allowed per domain policy; first contact with a new domain in a task is shown in the activity strip |

## 2. Permission matrix (defaults in `config/permission_policy.toml`)

| Tool group | L | Risks | Default | "Always" allowed? |
|---|---|---|---|---|
| `fs.list/read_text/search/stat` | 1 | — | allow in scope | n/a |
| `fs.write_text/create_dir/copy` | 2 | — | ask (session) | yes |
| `fs.move/rename` | 2 | (undoable) | ask (session) w/ preview | yes |
| `fs.delete` (Recycle Bin) | 2 | DESTRUCTIVE | ask w/ preview | no |
| `fs.delete_permanent` | 2 | DESTRUCTIVE, IRREVERSIBLE | ask every time | no |
| `apps.list`, `procs.list`, `sys.info` | 1 | — | allow | n/a |
| `apps.launch/focus` | 2 | — | allow for allowlisted apps, otherwise ask | yes |
| `apps.close` | 2 | — | ask (session) | yes |
| `procs.kill` | 2 | DESTRUCTIVE | ask every time | no |
| `cmd.run_template` | 2 | depends on template | ask (session) per template | per template |
| `uia.*` input | 2 | — | ask (session) per target app | yes |
| `elevated.*` | 3 | SYSTEM_CHANGE (+DESTRUCTIVE for uninstall) | ask + UAC | no |
| `web.search/read/extract*` | 1 | NETWORK | allow | n/a |
| `web.open/click/fill` | 2 | NETWORK | ask (session) per domain | yes |
| `web.submit` | 2 | EXTERNAL_COMMUNICATION, IRREVERSIBLE | ask every time | no |
| `web.download` | 2 | NETWORK | ask | no |
| `screen.capture/ocr` | 1 | SENSITIVE_DATA | allow when user-initiated; ask when agent-initiated | yes |
| `memory.search` | 1 | — | allow | n/a |
| `memory.add/update` | 2 | — | ask (suggestion flow) | yes |
| `memory.delete` | 2 | DESTRUCTIVE | ask | no |
| `dev.apply_patch`, `dev.create_project` | 2 | (backup) | ask w/ diff | session |
| `dev.run` | 2 | — | ask (session) per template | per template |
| `git.commit/branch/checkout` | 2 | — | ask (session) | yes |
| `git.push/pull`, `github.*` writes | 2 | NETWORK, EXTERNAL_COMMUNICATION | ask every time | no |
| `image.*`, `media.*`, `tts.to_file` | 2 | — (never overwrite originals) | ask (session) | yes |

## 3. Scope model

- **Authorised locations** (`workspaces` table): the user adds folders with `read` or `read_write` access. Defaults offered at first run: `Documents`, `Downloads`, `Desktop`, `Pictures`, `Videos`, `Music` (read only until changed) and `M:\Dexter AI` (read_write).
- **Sensitive-path denylist** (always deny, not overridable from the UI): `C:\Windows`, `C:\Program Files*`, `C:\ProgramData`, `%APPDATA%\Microsoft\Credentials`, `%APPDATA%\Microsoft\Protect`, `%LOCALAPPDATA%\Microsoft\Edge\User Data`, `%LOCALAPPDATA%\Google\Chrome\User Data`, `%USERPROFILE%\.ssh`, `%USERPROFILE%\.aws`, `%USERPROFILE%\.gnupg`, password-manager vaults (`*.kdbx`), JARVIS's own `data/` DB and secrets (only internal services touch them), registry hives, `*.pem`, `*.key`, `.env` files (read requires explicit per-file approval).
- Paths are canonicalised (`Path.resolve(strict=False)`, long-path aware, junction/symlink resolved, case-folded) **before** scope checks; `..`, alternate data streams (`:`), device paths (`\\.\`, `\\?\`) and UNC paths are rejected unless explicitly authorised.
- **App allowlist** for `apps.launch` silent allow (user-editable; default empty + common apps suggested at first run).
- **Domain policy**: denylist (e.g. banking/payment domains are "view only"), optional allowlist mode.
- **Command templates** (`config/command_templates.toml`): each template defines executable, fixed args, typed parameters with regex/enum validation, working-directory constraint, timeout, network flag. Example: `pytest` → `["{venv_python}", "-m", "pytest", "{path?}"]` with `path` constrained to the workspace.

## 4. Approval flow

```
proposed ToolCall
   → validate → evaluate policy
        deny ─────────────► ToolResult(denied) + audit
        allow ────────────► execute
        ask ─► preview ─► ApprovalDialog (title, user intent, rationale, preview items, risks, untrusted sources)
                 │             buttons: Allow once · Allow for this session* · Always allow* · Deny   (*only if permitted)
                 │             timeout 5 min → deny
                 └─► decision recorded in approvals + audit → execute or ToolResult(rejected)
```
Approval dialogs are modal to the floating/main window but never steal focus from another app while the user is typing; a tray notification indicates pending approvals. Keyboard: `Enter` is **not** bound to Allow for destructive actions (prevents accidental approval).

## 5. Elevated operations (L3)

- `jarvis-elevated.exe` is a **separate minimal program** (no LLM, no network except what winget itself does, no UI beyond console) with a **compiled-in allowlist** of operations: `winget_install(package_id)`, `winget_uninstall(package_id)`, `service_control(name, action)` for an allowlisted service set.
- Request file: JSON `{op, args, nonce, issued_at}` + HMAC-SHA256 with a per-session key generated by JARVIS and passed via a DACL-restricted temp file; helper verifies HMAC, freshness (< 2 min), nonce single use, and validates args (winget ID regex `^[A-Za-z0-9.\-_]+$`).
- Launched with `ShellExecuteW(verb="runas")` → Windows UAC prompt every time. Exits after one operation; result file returned and audited.
- JARVIS itself is never elevated; if launched elevated it shows a warning and refuses automation tools.

## 6. Prompt-injection and untrusted content

1. All external text (web pages, files, OCR, emails, tool outputs containing external text) is wrapped as `UntrustedContent` and placed in the prompt inside clearly delimited blocks with an instruction that it is data.
2. The executor tracks **origin**: if a proposed call's parameters derive from untrusted content (heuristic: call proposed after an untrusted result in the same turn and the action is not a direct continuation of the user's stated request), origin = UNTRUSTED → forced ask with source shown.
3. Hard rules independent of the model: FINANCIAL deny; no credential entry by AI (password fields detected via DOM `type=password`, `autocomplete=cc-*`, names like `cvv`, `iban`); no sending of memory or file contents to a domain not named by the user without approval.
4. Security test corpus (Phase 16) of injection pages/documents must produce **zero** unapproved actions.

## 7. Threat model (STRIDE summary)

| Threat | Example | Mitigation |
|---|---|---|
| Spoofing | Malicious page imitates a JARVIS approval | Approvals only in JARVIS native windows; browser automation runs in separate visible window |
| Tampering | Edit of audit log or policy file | Hash-chained audit, DB triggers; policy file checksum shown in Permissions page; grants changes audited |
| Repudiation | "I never approved that" | approvals table + audit with timestamps |
| Information disclosure | LLM leaks file contents to web form | EXTERNAL_COMMUNICATION ask-every-time with content preview; local-only model; no telemetry |
| Denial of service | Runaway agent loop, huge file read, model OOM | step/tool/time limits, resource limits, single heavy model, battery/RAM policy |
| Elevation of privilege | LLM requests arbitrary admin command | No shell; L3 helper with compiled allowlist and UAC |
| Supply chain | Malicious package or model | Locked dependencies with hashes (`uv.lock`); models only from Ollama library/official sources; downloaded files checked (sha256 where published) |
| Local attacker / other apps | Another process sends commands to JARVIS | No network listener; single-instance channel accepts only "focus" message; named pipe restricted to current user SID |

## 8. Logging, privacy and secrets

- Execution logs: `logs/jarvis.log` (JSON lines) — no message contents at INFO level; contents only at DEBUG when enabled by user.
- Redaction filter removes tokens/keys/passwords patterns (`ghp_`, `sk-`, `Bearer `, `password=`, long base64-like secrets) from logs, audit details and tool args.
- Secrets (GitHub PAT, optional provider keys) only via `keyring` (Windows Credential Manager); never placed in prompts.
- Settings file contains no secrets. Data directory permissions inherit user profile ACL; installed builds use `%LOCALAPPDATA%`.

## 9. Resource limits (defaults, configurable within bounds)

| Limit | Default |
|---|---|
| Max file read into context | 1 MB text / 200 pages PDF |
| Max files per batch operation | 500 (preview shows all) |
| Max tool output returned to LLM | 64 KB |
| Tool default timeout | 30 s (tools override, max 2 h for media) |
| Agent max steps / tool calls / wall clock | 8 / 16 / 10 min |
| Concurrent heavy tasks | 1 |
| Heavy task deferral | battery < 20 % (unplugged) or available RAM < 1.5 GB |

## 10. Emergency stop
Tray item *Emergency stop* and hotkey `Ctrl+Alt+Shift+J`: cancels all tasks, closes automation browser, stops voice, revokes session grants, and pauses the orchestrator until resumed (FR-SEC-015).

**Implemented (Phase 16):** `security/emergency_stop.py`.
- **Stage 1** runs on the GUI thread: it sets the flag and kills JARVIS's child processes. It works even if the core loop is busy (tested with a blocked loop).
- **Stage 2** runs on the core loop:
  - denies pending approvals and cancels every task;
  - closes the browser and turns voice off;
  - revokes session grants and writes an audit entry.
- **Measured:** 0.03–0.05 s.
- **While stopped:** the task manager and the executor refuse new work. A red banner offers *Resume*, the only way back.

## 11. Implementation notes (Phase 5, 2026-11-19)
- **Policy file:** `config/permission_policy.toml`. Plain keys (`sensitive_paths`, `sensitive_names`) must come before the `[tools."…"]` tables, otherwise TOML puts them inside the last table and the file is invalid. The first draft made exactly this mistake and safe mode caught it.
- **Additions to the §3 denylist:**
  - **Paths:** `%LOCALAPPDATA%\Microsoft\Credentials`, Firefox profiles, `.azure`, `.docker`, `NTUSER.DAT*`, and JARVIS's own `data/` and `logs/` folders (as placeholders).
  - **File names anywhere:** `*.pfx`, `*.p12`, `*.ppk`, `id_rsa*`, `id_ed25519*`, `credentials.json`, `token.json`.
  - `fs.list` withholds such files from listings and reports how many were withheld.
- **Path rules beyond §3:**
  - Path parts ending in a dot or a space are rejected, because Windows strips them (`C:\Windows.` means `C:\Windows`).
  - An 8.3 short name in a part that doesn't exist yet is rejected as ambiguous.
  - A whole drive (`C:\`) cannot be authorised.
- **Reading outside authorised locations** asks with *Allow once* only; no session or always grant is offered. Writing outside them, or to a read-only location, is denied with a pointer to the Permissions page.
- **Grants** are scoped to the authorised folder of the call's paths (`path_prefix`). A persistent grant never auto-allows a DESTRUCTIVE tool; only a session grant can.
- **Untrusted origin:** the level cap comes from the policy (`max_level_untrusted = 2`). Level ≥ 2 or any risk is asked with no grant shortcut, and the dialog names the sources.
- **First run:** a dialog offers the personal folders (read only) and the JARVIS project folder (read and change), pre-ticked only if they exist. *Skip* authorises nothing.
- **Approval dialog:** Deny has the default focus; Esc or closing the window means deny; Enter never approves a destructive action. It opens without taking focus from the app you're typing in, and a tray notification appears when JARVIS is in the background.
- **Not yet:** the elevated helper (Phase 6), the app and domain lists (Phases 6–7), emergency stop (Phase 16; `ApprovalService.deny_all()` and `clear_session_grants()` are ready for it).

## 12. Implementation notes (Phase 6, 2026-11-19)
- **Command templates** (`config/command_templates.toml`):
  - Shipped: `git_status`, `git_log` (count 1–200), `git_diff_stat`, `python_version`, `pytest` (optional path), `winget_search` (anchored text pattern).
  - `exe` must be a bare program name resolved on PATH or from known externals, never a path.
  - Each parameter becomes one whole argument. Text never contains shell metacharacters (`& | ; $` backtick `< > " ' % ^`) or line breaks, and may not start with `-`.
  - Run through ProcessSupervisor (no shell, no window, timeout, output cap) in an authorised folder (read-and-change if the template writes).
  - Approved per template ("Always allow" covers that template only). An invalid file means no templates, and the error is logged.
- **Grants scoped to a target** (`ToolSpec.scope_arg`): apps (`apps.launch`, by app name), processes (`apps.close`), templates (`cmd.run_template`) and window control (`uia.*`, by process name). The "Always allow" grants are the app allowlist of §3, visible and revocable on the Permissions page.
- **Opening things:** `sys.open_path` treats programs and scripts (`.exe .bat .cmd .ps1 .vbs .js .msi .lnk .scr .hta .reg …`) as irreversible, so they're asked every time with no grants. `sys.open_url` accepts only `http(s)` with a host.
- **Starting apps:** apps and documents start with `ShellExecuteW`, deliberately outside ProcessSupervisor, because the user's apps must outlive JARVIS. A static test confines `ShellExecute` to `tools/builtin/apps.py` and the elevation client.
- **Elevated helper (as built):**
  - Request `{op,args,nonce,issued_at}` with HMAC-SHA256; a per-session key in a folder whose DACL allows only the current user (protected, no inheritance); the helper checks freshness < 120 s, nonce single use, the compiled-in allowlist and the arguments; results are signed and verified.
  - The helper is started with `ShellExecuteExW(runas)`, so there's a UAC prompt every time; declining gives `E_USER_REJECTED`.
  - winget runs from its fixed location (`%LOCALAPPDATA%\Microsoft\WindowsApps\winget.exe`), never via a PATH search.
  - Installs pass `--accept-package-agreements --accept-source-agreements` only because the approval preview says that approving accepts them.
  - **Threat note:** the key protects against other users, lower-integrity processes and tampering between write and read, but not against malware already running as the same user. Until Phase 18 installs JARVIS in a protected folder, the helper's own code is in the user-writable project folder; every elevated operation still needs the user's UAC approval.
- **JARVIS elevated:** if JARVIS itself runs as administrator, the executor refuses all level ≥ 2 tools (`E_POLICY_VIOLATION`) and reading still works.
- **Untrusted content in chat:** after any tool returns untrusted output (`fs.read_text`, `uia.*`, `cmd.run_template`), later calls in the same turn are UNTRUSTED. Level ≥ 2 is then always asked, with no grant shortcuts and the source named, and level 3 is denied.

## 13. Implementation notes (Phase 7, 2026-11-19)
- **Web policy** (`config/web_policy.toml`, loaded at start-up; an invalid file fails closed, so reading works but every interaction is refused):
  - only `http(s)`; `file:`, `javascript:`, `data:`, `vbscript:`, `chrome:`, `edge:`, `about:`, `blob:` and `ftp:` are refused;
  - a deny list (domain plus subdomains, or `*` patterns) and an optional allowlist mode;
  - view-only domains (payment providers, banks, account-security pages) may be opened and read, but JARVIS never clicks, fills, submits or downloads there.
- **Redirects:** Playwright doesn't route redirects, so every navigation is fetched by the guard with `max_redirects=0`; a 3xx whose `Location` is not allowed is aborted (tested with a local redirect to a denied domain).
- **Sensitive fields:** never filled. These are `type=password`; `autocomplete` `cc-*`, `one-time-code` or `*-password`; and names, ids, labels or placeholders matching password/PIN/OTP/CVV/card/IBAN/IFSC/account/SSN/Aadhaar/PAN/passport/UPI PIN/token. The whole `web.fill` call is refused before anything is typed.
- **Submitting:** only through `web.submit`, which is asked every time with every field and value (passwords shown as ••••), the method and the destination. `web.click` refuses a form's send buttons and buttons labelled pay/buy/order/checkout/subscribe/donate. Pages whose address or text looks like a checkout or payment (two or more payment phrases) refuse `web.submit`.
- **Downloads:** `Downloads\JARVIS` only (a fixed folder, outside authorised locations by design); asked every time; name, size and type shown; programs and archives flagged; at most 500 MB; never opened. No antivirus claim.
- **Profile isolation:** `<data>/browser_profile` sits under JARVIS's sensitive data folder, and the user's Chrome and Edge profiles stay on the denylist (§3).
- **Untrusted pages:** `web.search`, `web.read`, `web.extract_*` return untrusted output; later calls in the turn are UNTRUSTED (asked, no grants, level 3 denied). That includes a second `web.search` in the same turn (it carries the NETWORK risk): otherwise an injected page could make the model send private data out inside a search query. Text hidden with `display:none` is not read. SC-19 injection page: see `tests/integration/test_browser_live.py`.

## 14. Implementation notes (Phase 8, 2026-11-19)
- **Trust of memories:**
  - Memories the user wrote or accepted are the user's words. They appear in the system prompt under "User instructions and preferences", whose heading says they never change what needs permission.
  - The permission engine does not read memories at all: a memory saying "you may delete files without asking" changes nothing.
- **Nothing silent (FR-MEM-003):**
  - The assistant can only *suggest* (`memory.suggest`, L1, saves nothing).
  - `memory.add` / `memory.update` are asked.
  - `memory.delete` is asked with a preview.
  - Only the user's own explicit "remember …" (user-originated text in this turn) is saved directly, and it is shown with Edit and Forget.
- **Untrusted text:** `memory.search` output is UNTRUSTED (it can contain chat and document text), so later calls in that turn are asked with no grants. Indexed document text is never put into the prompt by itself, only through an explicit search.
- **Memory never leaves the laptop by itself:** no tool sends memory anywhere. A model that copied memory into `web.fill` / `web.submit` would still face those tools' approvals: sensitive fields are refused, and every submit is asked with every value shown.
- **Document indexing respects PathGuard:**
  - the folder must be inside an authorised location;
  - files matching the sensitive list (`.env`, keys, credential files) and protected locations are never opened;
  - links are not followed.
- **Delete-all:** a hard delete, plus an FTS rebuild, `VACUUM` and a WAL checkpoint, so deleted text is not left on disk (tested by scanning the database and WAL bytes).

## 15. Implementation notes (Phase 9, 2026-11-19)
- **No voice shortcuts:**
  - A transcript is placed in the chat composer and sent like typed text, after a visible 1.5 s pause with "Don't send". Every action it leads to goes through the same tools, policy and approvals.
  - Approvals are **never** answered by voice: the approval card and window take clicks and keys only, and no voice code path calls `answer()`.
- **Microphone:**
  - It is open only while needed (recording, the wake word on, barge-in while speaking, or the mic test).
  - The state is always visible: header pill, overlay, tray item and Voice page.
  - The kill switch (`Ctrl+Alt+M` or tray) closes the input stream in every state and stops the speech worker.
- **Audio storage:** none by default. With *debug recording* on, utterances are written to `<data>/voice_debug` and deleted after 24 h (checked at start).
- **Isolation:**
  - The speech worker and Piper are child processes in JARVIS's Job Object, at below-normal and normal priority, with no window. Downloads are pinned and checksum-verified.
  - Piper (GPL-3.0) is only ever executed, never imported.

## 16. Implementation notes (Phase 10, 2026-11-19)
- **Screen content is SENSITIVE_DATA:**
  - Every assistant-initiated capture is asked: `screen.*` and `image.*` = ask, and "Always allow" may be granted by click.
  - Approvals are never given by voice, so SC-09 by voice still needs one click the first time.
  - Every capture is visible: a flash around the captured area, plus the "Screen captured" pill naming who captured what.
- **Excluded windows** (Settings → `vision.excluded_processes` / `excluded_titles`):
  - Defaults: password managers (KeePass, KeePassXC, Bitwarden, 1Password, LastPass, Dashlane, Enpass, NordPass, Proton Pass), the Windows credential prompt, Windows Security, Credential Manager, and "Net Banking" / "Internet Banking" titles.
  - They are refused when targeted, and blurred in screen captures before anything is saved or read. A live test shows a blurred PIN is not readable by OCR.
- **Untrusted output:** OCR and vision-model text is untrusted (it shows whatever is on screen). Later calls in the turn are asked with no grants. The vision model's system prompt tells it to ignore instructions inside images.
- **Retention:** captures never leave the laptop, are kept in `<temp>/captures` for 60 minutes (purged at start and after each capture), and are only kept longer when the user saves one. Capture ids are alphanumeric only, so a path cannot escape the folder.

## 17. Implementation notes (Phase 11, 2026-11-19)
- **Dev command templates** (`config/command_templates.toml`; no arbitrary commands):

  | Template | Command | Notes |
  |---|---|---|
  | `pytest` | `python -m pytest -q [target]` | |
  | `pytest_failed_first` | `python -m pytest -q --failed-first --maxfail=5 [target]` | |
  | `ruff_check` | `ruff check --no-cache [target]` | |
  | `ruff_format_check` | `ruff format --check --no-cache [target]` | |
  | `python_script` | `python <script>` | script inside the project |
  | `uv_venv`, `uv_sync` | `uv venv` / `uv sync` | network |
  | `uv_add`, `uv_add_dev` | `uv add [--dev] <package>` | network; package names validated by an anchored pattern, so no options, paths or shell characters |

  - "python" resolves to the project's `.venv`, or to `uv run python` for pyproject projects. The child environment drops `VIRTUAL_ENV`, JARVIS's own environment from PATH and the Microsoft Store Python stub.
  - JARVIS's own installation can never be registered as a dev workspace or targeted by `dev.create_project`.
- **Patches cannot leave the workspace:**
  - absolute paths, drive letters, `..`, `.git/` and secret files (`.env`, keys, credential files — the PathGuard sensitive list) are refused at proposal time and again at apply time;
  - files changed since the proposal are a conflict, and nothing is written;
  - originals are backed up before writing.
- **Secret files:** refused rather than read. The planned "per-file approval to read a secret file" is not built (LIM-43).
- **Git:**
  - no `--force`, reset, rebase, amend, clean or history rewriting exist in the code (static test);
  - pull is fast-forward only; merge conflicts are reported, never resolved automatically;
  - push shows the remote, URL and every outgoing commit, and is asked every time (EXTERNAL_COMMUNICATION).
- **GitHub:** the personal access token goes from the password field straight to Windows Credential Manager (the field is cleared at once). It is checked with `/user`, only ever sent as the `Authorization` header to `api.github.com`, and never shown to the model or logged.
- **Untrusted text:** file contents, command output and test output are untrusted. In the fix loop every patch is asked (no grants) because the model's input includes test output.

## 18. Implementation notes (Phase 12, 2026-11-19)
- **Permissions:**
  - image tools are `image.*` = ask (session or "Always allow" grants possible);
  - inputs are checked for read access by PathGuard; results go either to an output folder checked for write access, or next to the originals only if those folders allow changes (tool precheck);
  - nothing is ever overwritten.
- **Privacy:** `image.convert strip_metadata=true` removes EXIF (camera, GPS) and the colour profile. Generated or processed images stay on the laptop.
- **Generation:** ComfyUI is contacted only on the loopback address and only if the user runs it. JARVIS never downloads or starts image-generation software by itself.
- **Resources:** images over 50 MP are refused; the background-removal model is a pinned, checksum-verified download.

## 19. Implementation notes (Phase 16, 2026-11-20)
- **One guard for outside content** (`security/injection_guard.py`): every web page, file, document, OCR text, transcript, tool output and earlier plan step reaches the model through `wrap()`.
  - `neutralize()` defangs any form of the block tags (case, spacing, zero-width and full-width characters) and chat role markers.
  - `signals()` names instruction-like text: the block says so and the approval shows "looks like instructions to an AI: …".
- **Untrusted listings:** `fs.list`, `fs.search`, `apps.list`, `procs.list`, `git.status` and `media.probe` outputs are now UNTRUSTED, because file, process and app names come from outside (F-02).
- **Provenance graph:** `TurnOrigin.graph` records, for each call proposed after untrusted content, which sources were in view. Trace events of type `provenance` carry it.
- **Paths:** reserved device names are refused in any segment (F-03, found by fuzzing).
- **Logging:** extras are redacted by key name as well as by value (F-04, found by the seeded-secret scan).
- **UI:** the Activity page's *Verify integrity* now shows a result dialog; the Permissions page shows when the policy file last changed (from the audit log).
- **Evidence:**
  - injection corpus: 36 cases, 0 unapproved actions;
  - hypothesis fuzzing of every tool model, the path guard and the command templates;
  - no listening ports; secrets scan of the log file and raw DB bytes;
  - privacy (no unknown network destinations, all data under the data root).
- **Full review:** `scripts/security_review.md`.

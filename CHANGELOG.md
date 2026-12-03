# Changelog

All notable changes are recorded here. Format: date · phase · summary.

## [Unreleased]

### 2026-11-27: Maintenance release (v1.0.1): soak result, memory-check and web search fixes
- **Soak test done** (8.01 h, 10 589 operations): no memory, handle or thread growth; clean exit (KI-055).
- **Fixed:** switching between the Fast and Balanced models no longer refuses an answer for "not enough free memory" right after unloading the other model. JARVIS now waits up to 5 s for Ollama to release the memory, and logs the figures (KI-061).
- **Docs:** Smart App Control blocks unsigned programs such as JARVIS (KI-060, docs/16 §7, LIM-64).
- **Web search fallback:** when the chosen engine (Bing by default) returns only unrelated pages or a bot check, JARVIS tries the other engine (DuckDuckGo) once before giving up; the result says which engine answered. Search may now take up to 90 s (was 60 s) (KI-027).
- **Fixed (first real install):** a fresh install now uses the models already in Ollama. Each empty profile is filled once from the catalog (Balanced, Fast, Vision), so chat works without visiting Models; a profile you set yourself is never changed (`models.profiles_initialised`, KI-062).
- **Fixed:** the self-test (`--headless --selftest`) no longer hands off to an open JARVIS window and reports success without testing; it now runs on its own data folder, and fails if it cannot run (KI-063).
- **Found:** the unrelated Bing results came from headless Chrome, which only the tests used. The live web-research test (SC-06) now uses a visible window like the app, and passes.

### 2026-11-20: Phase 18: Packaging and release (v1.0.0)
- **New (owner-approved):** `pyinstaller` 6.22.3 and `pyinstaller-hooks-contrib` 2026.9 as dev-only build tools (GPL-2.0+ with the bootloader exception; they are not part of the app), with `altgraph`, `pefile`, `setuptools`. Inno Setup 6.7.3 installed per-user through winget.
- **Windows installer** (`JARVIS-1.0.0-setup.exe`): installs for your user only, no administrator rights, into `%LOCALAPPDATA%\Programs\JARVIS`; Start-menu shortcut, optional desktop shortcut and start with Windows; uninstalling asks before deleting your data (default: keep). Models are not bundled.
- **Packaged programs:** `jarvis.exe` plus three small helpers (speech recognition, speech output, administrator helper) sharing one runtime folder. Every place that starts a helper goes through one launcher, so source and packaged builds behave the same.
- **About JARVIS** (tray menu and Settings): version, where your data is, and every third-party licence.
- **Faster start-up:** pages are built when first opened; labels become selectable on first click; Qt's one-time style and font work runs while the services start; keyring loads on first use. Installed app: launch to a usable window **3.5 s** (was 5.8–6.5 s; UI build 3.7 s → 0.9 s); from source 4.3 s. Target 3 s not quite reached (KI-052).
- **Licences shipped:** Piper text-to-speech (GPL-3.0) is bundled as its own program with the GPL-3.0 text and a written source offer; Qt (LGPL-3.0) with the LGPL text; all in `_internal\licenses`. Program files are installed read-only.
- **Tested:** `scripts/installer_test.py` installs 0.17.0, upgrades to 1.0.0 (data kept), smoke-tests the installed copy and uninstalls cleanly.
- **Fixed:** a helper-launch change briefly used `subprocess` outside `core/procs` (caught by the architecture test).
- **Build pipeline** (`scripts/build_release.ps1`): locked dependencies, full tests, PyInstaller, smoke test of the built program (`scripts/smoke_test_build.py`), installer, SHA-256 checksums.

### 2026-11-20: Phase 17: Integration and end-to-end testing (v0.17.0)
- **No new packages or downloads.** The version shown by the app is right again (it said 0.12.0 since Phase 12); a test now keeps it, `pyproject.toml` and this file in step.
- **New tests:**
  - all 20 user scenarios through the whole app with a scripted model (`tests/e2e`), with a check that every scenario has automated evidence;
  - six scenarios with the real model, where model quality is recorded apart from code faults;
  - performance targets measured on the real app (`tests/perf`);
  - fault injection: the AI engine dying mid-answer, a full disk, an unplugged microphone.
- **Soak test** (`scripts/soak_test.py`): the whole app under a mixed workload for hours, tracking memory, handles, threads, child processes, database size and GUI stalls (with what the GUI was doing at the time).
- **Fixed (found by these tests):**
  - the Tasks page kept a row for every finished task, so memory grew ~360 MB an hour under a busy workload; it now keeps the newest 300 on screen;
  - "Delete the temp files in project X" could not delete: the word "project" also matched the coding tools, and the delete tool fell off the offered list;
  - listing processes could fail at random (two listings at once) and froze the window for up to 1.4 s; it now takes one Windows snapshot in a few milliseconds;
  - the AI engine stopping mid-answer showed "Something went wrong (RemoteProtocolError)"; it now says what happened and that Regenerate works, and keeps what had arrived;
  - a full disk showed "Unexpected error: OSError" and left a half-written file; writes are now all-or-nothing and Windows errors are explained;
  - an unplugged microphone went unnoticed; JARVIS now closes it and says so;
  - the Agents page showed every card empty;
  - switches on the Tasks and Agents pages and on memory cards had no visible label; some pages still mentioned development phases or features as "coming".

### 2026-11-20: Phase 16: Security hardening (v0.16.0)
- **New (dev-only, owner-approved):** `hypothesis` for fuzzing. `pip-audit` was run once through a temporary environment (77 packages, no known vulnerabilities) and then removed.
- **Emergency stop** (Ctrl+Alt+Shift+J, tray, or button): in 0.03–0.05 s JARVIS cancels every task, kills its helper processes, closes its browser, turns voice off and revokes this session's permissions. Nothing starts again until you press Resume. It works even when JARVIS is busy.
- **Prompt-injection defences completed:**
  - all outside content (web, files, documents, screen text, transcripts, earlier plan steps) goes through one guard that cannot be broken out of;
  - instruction-like text is flagged on the approval card;
  - file, app and process names are treated as outside content;
  - tested with 36 hostile texts: nothing was ever done without your approval.
- **Fixed (found by the new tests):**
  - lookalike closing tags could break out of the untrusted block;
  - Windows device names like CON were accepted as file paths;
  - a password passed to a log call as a named field was written in plain text;
  - file names in folder listings were trusted.
- **Activity:** *Verify integrity* shows a result dialog. **Permissions** shows when the policy file last changed.
- **New documents:** `THIRD_PARTY_LICENSES.md` (every package, model and external program, with copyleft and non-commercial items assessed) and `scripts/security_review.md` (STRIDE against the real code; no open High or Medium findings).

### 2026-11-20: Phase 15: Background task manager and notifications (v0.15.0)
- **No new packages or downloads.**
- **Battery and memory aware:** heavy background work (AI model jobs, transcription) waits while the laptop is unplugged below 20 % or has less than 1.5 GB free, and runs side by side with the AI model only when there is memory for both.
  - The Tasks page shows why a task is waiting, and **Start anyway** overrides it.
  - Chat answers are never held back.
- **After a crash or forced exit:**
  - tasks that were waiting are queued again;
  - interrupted indexing, model downloads and media transcriptions can be **resumed** from where they stopped (SC-17: killed at 40 of 240 files, resumed and finished in 0.6 s, every file once);
  - failed tasks with a temporary error can be **retried**;
  - administrator tasks are never resumed automatically.
- **Tasks page:** Running / Queued / History with counts, search and result filters, bulk cancel, time left after 10 %, and a detail panel with a plain-language timeline, steps, outputs, errors with hints, and Pause / Resume / Retry / Start anyway.
- **Notifications** follow each task's setting (failures; successes only where you asked), with a **Do Not Disturb** switch. Clicking a Windows notification opens that task.
- **History** older than 90 days is cleaned up daily.
- **System Monitor:** a "Background tasks" panel shows whether heavy work may start, and why not.

### 2026-11-20: Phase 14: Multi-agent orchestration (v0.14.0)
- **No downloads or new packages.**
- **Nine agents** (`config/agents.toml`): main assistant, files, Windows system, research, browser, coding, memory, vision, media. Each has its own tools, permission level, model and limits, and the file is checked at start-up.
- **Each request goes to the right agent instantly** (keyword routing, 95.6 % on a 68-request evaluation). That agent sees and may use only its own tools; the executor enforces this too, so a model can no longer call a tool it was not offered.
- **Multi-step requests that need several agents** ("search the web … then save a summary to notes.txt") get a **plan card**:
  - nothing runs until you press **Run**;
  - you can remove steps first;
  - each step runs as its own task, with progress, approvals and tool cards on the plan;
  - results are checked (file exists, tests passed, page visited…);
  - a failed step offers Retry / Skip / Cancel;
  - a summary message is posted at the end;
  - pages or files read during a run can never add steps.
- **Loop protection:** the same tool call a third time is refused, and three steps without progress stop the run; retryable errors are retried at most twice.
- **Agents page:** every agent with its status (and why it is off), its tools, model and limits, and an on/off switch. You can choose keyword or model routing and switch planning on or off. Recent plan runs open a step-by-step trace.
- **Fixed:** "write an essay…" or "printing press" no longer offer file or window tools; only writing *to a file* or pressing a key does.
- **Fixed:** closing JARVIS while a message was being sent could try to show an error on a window that was already gone.
- **Measured:**
  - keyword routing about 0.1 ms;
  - model routing 1.8 s per request at 78 % (qwen3:4b) or 53 % (qwen3:1.7b), so keywords stay the default;
  - writing a plan 39–46 s with qwen3:4b.

### 2026-11-19: Phase 13: Audio and video (v0.13.0)
- **New (owner-approved):** FFmpeg 9.0.2 essentials build via winget (GPL-3.0, about 115 MB). No new Python packages or models: the Phase 9 speech models, the Piper voice and the chat model are reused.
- **Ask in chat to work on audio and video files:**
  - read details (duration, resolution, codecs);
  - convert with presets (MP4 1080p/720p/480p, H.265, WhatsApp, WebM, GIF, MP3, M4A, Opus, OGG, FLAC, WAV);
  - cut a clip (exact by default, or fast);
  - extract the sound; save a frame as a picture;
  - join files; compress (quality level or a target size in MB);
  - even out loudness (EBU R128).
- **Speech:**
  - transcribe recordings with timestamps (English or Tamil), resuming where it stopped if interrupted;
  - SRT/WebVTT subtitles (≤ 2 lines of 42 characters), optionally burned into a copy of the video;
  - Markdown summaries of recordings with key points, timestamps and action items;
  - save text as speech to MP3 or WAV.
- **Measured:** transcription 16.5× real time (English model) and 4.3× (multilingual); subtitles for an 18.6 s clip with 3.3 % word errors; cancel stops FFmpeg in 0.05 s.
- **Results** are new files next to the originals (`name-jarvis.ext`, `name.srt`, `name-transcript.txt`, `name-summary.md`); originals are never changed. Chat cards show progress with time left, file details, and a transcript viewer (click a line to copy).
- **Safety:** the model chooses presets and times, never FFmpeg arguments; file names can never act as options or network addresses.
- **Honest limits:** generating video or music is explained as not possible on this hardware.
- **Fixed:**
  - a cancelled speech-recognition request could leave a late reply that the next request would read (the worker is now stopped);
  - tool requests that matched several groups could lose a whole group to the 16-tool limit.

### 2026-11-19: Phase 12: Image tools (v0.12.0)
- **New (owner-approved):** the ISNet background-removal model (179 MB, Apache-2.0, checksum pinned). No new Python packages.
- **Ask in chat to work on one photo or up to 500:**
  - convert or compress (JPEG, PNG, WebP…);
  - strip camera/GPS data;
  - resize, rotate, flip, crop;
  - enhance (contrast, sharpen, noise);
  - remove backgrounds (about 1 s per photo);
  - enlarge 2× (classic, not AI).
- **Results:** saved next to the originals as `name-jarvis.ext` (never overwritten), with progress, cancel and a preview of the output names.
- **Chat cards** show thumbnails; click one to compare before and after.
- **Image generation:** only through a ComfyUI you run yourself. Otherwise JARVIS explains why (video generation is not possible on this hardware).
- **Skipped or deferred by your choice:** experimental local text-to-image; AI upscaling (no official model release).
- **Fixed:** occasional 100–170 ms interface hiccups. Measured as Python's full garbage collection walking about 115,000 start-up objects on the interface thread (up to about 70 ms); start-up objects are now frozen (`gc.freeze()`), and the longest gap in the final run was 21 ms.

### 2026-11-19: Phase 11: Software development agent (v0.11.0)
- **No new downloads or packages:** uses the installed qwen3:4b (your choice), Git and uv.
- **Code page:**
  - register project folders, or create one from a template (Python package, FastAPI service, static site, PySide6 app — each with passing tests);
  - see an overview and git status;
  - run tests, lint or dependency installs with a live console.
- **Changes:**
  - JARVIS proposes code changes as patches that you review in a diff viewer (per-file accept);
  - originals are backed up, every applied change can be reverted, and nothing is written without your OK;
  - patches never leave the project or touch `.git` or secret files.
- **"Fix the failing tests":** runs the tests, reads the failures, proposes a fix, asks you, applies it and re-runs (up to 3 rounds). Live: the 4B model fixed a deliberate bug in 27 s.
- **Git:**
  - status, diff, log, add, commit, branch;
  - push and pull are asked every time with the remote, URL and commits shown;
  - never force-push or rewrite history; pull is fast-forward only.
- **GitHub (optional):** create repositories, issues and pull requests with your own token, stored in Windows Credential Manager. Off until you add one.
- **Project environments with uv** run in the project's own `.venv`; JARVIS's environment is never touched.
- **Fixed during the phase:**
  - the failed-first pytest template used an invalid option;
  - the overview cache missed new files within the same folder tick.

### 2026-11-19: Phase 10: Screen understanding and vision (v0.10.0)
- **New (owner-approved):**
  - packages: mss, Pillow, Windows OCR bindings (all MIT / MIT-CMU, < 8 MB);
  - vision model: qwen3-vl:2b-instruct (1.93 GB, Apache-2.0), swapped in for the slower "thinking" variant at your OK.
- **Asking about the screen:** "What's on my screen?" or "Read the error in this window" asks once for permission ("Always allow" possible). JARVIS then:
  - captures the screen or window;
  - reads its text with Windows' built-in OCR (milliseconds);
  - uses the vision model only when the question needs understanding (about 40 s on this laptop).
- **Screenshot button** in the message box (whole screen, an area, a window). The image is attached and described when you send. You can also attach image files.
- **Every capture is visible:** a blue flash and a "Screen captured" pill (click to view, with recognised-text boxes, Copy text and Save).
- **Excluded windows:** password managers, Windows Security and banking titles are never captured. They are refused by name and blurred in screen captures.
- **Retention:** captures stay on the laptop and are deleted after 1 hour unless you save them.
- **Tests:**
  - OCR accuracy on synthetic fixtures;
  - live capture of real windows, including the exclusion blur;
  - the real vision model on fixtures;
  - chat image attachments;
  - approval before screen capture;
  - SC-09 voice part ("Hey Jarvis, what's on my screen?").

### 2026-11-19: Phase 9: Voice assistant (v0.9.0)
- **New dependencies (owner-approved):**
  - Python packages: faster-whisper, ctranslate2, onnxruntime, PyAV, sounddevice, piper-tts (GPL-3.0, run only as a separate process), winrt speech bindings.
  - Models, pinned and checksum-verified (`config/voice_assets.toml`): Whisper base.en (148 MB) and small (486 MB, for Tamil), the Piper British English voice (63 MB) and the "Hey Jarvis" wake word (4 MB).
- **Talking to JARVIS:**
  - hold `Ctrl+Alt+Space` anywhere, or click the mic button;
  - what you said appears in the message box and is sent after 1.5 s (edit it or press "Don't send");
  - answers are read aloud.
- **Tamil:** choose Tamil on the Voice page for recognition (small model). Tamil answers are spoken by the Windows Tamil voice once you add it in Windows Settings.
- **Optional modes** (all off by default): "Hey Jarvis" wake word, conversation mode (listens for a follow-up), barge-in (interrupt by speaking; use headphones).
- **Privacy:**
  - the microphone is open only while JARVIS listens; its state is always shown (header, overlay, tray);
  - `Ctrl+Alt+M` or the tray turns it off at once;
  - no audio is saved unless you turn on debug recording (24 h);
  - approvals are never given by voice.
- **Voice page** (`Ctrl+0`): models, devices with a level meter, speaker test, language, voices, latency.
- **Fixed during the phase:** a speech worker that died between requests was replaced without counting as a crash, so the give-up rule never triggered for it. Also, end-of-speech was reported on every frame after the pause.
- **Measured:**
  - end of speech to first spoken word 5.0–6.4 s (target 8 s);
  - wake word 1.5 % of one core (limit 5 %);
  - stop speaking 136 ms;
  - GUI stall while transcribing 30 s of speech: 12 ms.

### 2026-11-19: Phase 8: Personal memory (v0.8.0)
- **New dependency:** python-docx 1.2.0 (MIT) with lxml 6.1.3 (BSD), to read Word files. No model download: by ADR-009, search is keyword-based (SQLite FTS5) until a test with your real queries shows it isn't enough.
- **Memory:**
  - kinds: preferences, instructions, facts, notes and project memories;
  - view, add, edit, pin and forget them on the new Memory page (`Ctrl+8`);
  - say "Remember that …" in chat to save directly, with Edit and Forget on the card;
  - JARVIS can only *suggest* memories, and you accept or reject each one.
- **In chat:** your instructions and preferences are always used; other memories when they match the question. Each is marked with its id, and the prompt viewer shows which were used.
- **Search:** one search over memories, past chats and indexed documents.
- **Documents:**
  - index folders you have authorised (txt, Markdown, code, PDF, Word) in the background, with pause and resume;
  - only changed files are re-read;
  - secret files such as `.env` are skipped.
- **Projects page** (`Ctrl+9`): name, folder (offers read access), notes and linked chats.
- **Export** (JSON + Markdown) and **Delete everything**: a hard delete that leaves no text in the database file.
- **ADR-009 evaluation script:** `scripts/eval_memory_search.py`.
- **Fixed during the phase:** the search box needed every word to match, so questions found nothing. It now also tries any meaningful word (self-test recall@5 0.20 → 0.85).
- **Tests:**
  - unit: sanitiser, chunker, classifier, budget, export;
  - integration: CRUD, suggestions, prompt, indexing of real PDF/Word/text fixtures, change detection, resume after interruption, delete-all byte scan;
  - search latency with 10 k memories and 100 k messages (≤ 300 ms);
  - scripted SC-08;
  - UI tests for the Memory and Projects pages and the chat cards.

### 2026-11-19: Phase 7: Browser automation (v0.7.0)
- **New dependency:** playwright 1.65.2 (Apache-2.0, plus greenlet MIT/PSF). No browser download: it uses the installed **Chrome** (Edge as fallback; ADR-028, the owner's choice).
- **JARVIS browser:** its own profile, visible window, closed after 10 idle minutes; every navigation and redirect checked against the web policy; element ids for page controls.
- **Tools:** `web.search` (Bing; key-less), `web.open`, `web.read`, `web.extract_links`, `web.extract_table`, `web.screenshot`, `web.click`, `web.fill`, `web.submit`, `web.download`. Page text is untrusted; grants are per site.
- **Web policy** (`config/web_policy.toml`):
  - web addresses only;
  - deny list and allowlist mode;
  - banks, payments and account pages are view-only;
  - passwords, card, bank, ID and one-time-code fields are never filled;
  - payment and checkout pages are never submitted;
  - downloads are always asked, flagged and never opened.
- **Executor:** `Tool.precheck()`, so refusals happen before any approval is asked.
- **UI:** the Automation page (`Ctrl+7`).
- **Fixed:**
  - Redirects bypassed the navigation guard (Playwright doesn't route them); now each hop is checked.
  - The persona still told the model "You have no internet access", so it refused to search; the persona now reflects the browser tools.
  - "search" pulled in all the file tools (16 tools, 71 s of prompt reading); file tools now need a file word.
  - A bad edit had put backspace characters into the router, silently disabling web tools; a static test now rejects control characters in source.
  - Wordy searches returning unrelated pages are retried with the key terms.
- **Tests:**
  - Web policy and parsers on saved real Bing and DuckDuckGo pages.
  - Live browser tests against a local server (read, fill, submit, payment refusal, download, blocked redirect, view-only, SC-19 injection).
  - Live SC-06 with the real model and web.

### 2026-11-19: Phase 6: Windows system agent, MVP complete (v0.6.0)
- **New dependencies:** pywinauto 0.6.9 (BSD-3), comtypes 1.5.0 (MIT), six (MIT). No downloads.
- **New tools (31 in total):**
  - Files: write, folders, copy, move, sort by type (`fs.organize`), rename, Recycle Bin delete, permanent delete, undo, search.
  - Apps and processes: list, launch, focus, close, kill.
  - Open a path or a URL; approved command templates; UI Automation (list, inspect, click, type).
  - Administrator operations through the UAC helper (winget install/uninstall, two allowlisted services).
- **Undo journal** (migration `0005_undo`): batches journal each step, and the chat shows an Undo button.
- **Elevated helper:** separate process started through UAC for one operation; HMAC-signed, fresh, single-use requests in a folder only the user can read; compiled-in allowlist; signed results; winget from its fixed location. JARVIS refuses to change anything if it is itself started as administrator.
- **Tool use in chat:** a keyword router offers relevant tools per request (plain chat gets none); native tool calls run through the executor; action cards show progress and results; approvals appear inline in the visible chat (dialog otherwise); actions are remembered in later turns; limits of 6 steps and 12 calls.
- **Executor:**
  - grants scoped per app, process or template (`scope_arg`);
  - argument-dependent risk (opening a program counts as irreversible);
  - path checks for lists of paths;
  - pausable batches.
- **Fixed:**
  - A chat turn hit by an unexpected error stayed "streaming" forever; it now ends as failed with a trace ID.
  - A tool call could fail to be recorded if its task row was not written yet; it now retries, then records it unlinked.
  - COM threads already initialised by comtypes made later shell calls fail ("Cannot change thread mode").
  - The sys.* allow rule would have auto-allowed opening files and URLs; open tools now ask.
  - The router offered window-control tools for "by file type".
  - The model reported free RAM as used; `sys.info` now gives explicit used figures.
  - Contract tests guard that every tool has a policy rule and that no level-2+ tool is auto-allowed.
- **Tests:**
  - File tools end to end (SC-03/04 with undo and cancellation), templates (15 injection attempts), elevation (protocol, real helper process in dry-run mode, ACL, forged results).
  - Scripted-model chat scenarios (SC-02…05, injection, limits), chat UI (cards, inline approval, Undo, restore).
  - Live desktop tests (Notepad launch/close; UIA on a test window) and live model tests (SC-05, SC-03, plain chat).

### 2026-11-19: Phase 5: Permission and tool execution engine (v0.5.0)
- **New dependency:** keyring 25.7.0 (MIT; plus jaraco.* MIT, more-itertools MIT, pywin32-ctypes BSD-3). No downloads.
- **New code:**
  - Contracts `contracts/tools.py`, `approvals.py`, `policy.py` (`CONTRACT_VERSION` 0.2.0).
  - `config/permission_policy.toml` (the docs/12 §2 matrix and the sensitive denylist).
  - `security/`: policy loader with checksum and safe mode; PathGuard; a pure decision function; PermissionManager with session and persistent grants; ApprovalService; hash-chained AuditLog; SecretStore (Windows Credential Manager); origin scaffolding; SecurityService.
  - `tools/`: tool base with registration checks; registry; limits and output truncation; **ToolExecutor**, the only path that runs tools (8-step pipeline, every outcome audited).
  - Read-only tools `fs.list`, `fs.stat`, `fs.read_text` (output marked untrusted) and `sys.info`.
  - Migration `0004_security` (tool calls, approvals, grants, append-only audit log, authorised locations); `data/repos/security.py`.
  - `[security]` settings: limits within hard bounds, first-run flag, developer tools.
- **UI:**
  - Approval dialog: only the permitted buttons; Deny is the default and Enter never approves; preview; untrusted-source warning; countdown; queued; doesn't steal focus; tray notification in the background.
  - Permissions page (`Ctrl+5`): locations, grants with revoke, the policy shown read-only with its SHA-256.
  - Activity page (`Ctrl+6`): filters, details with audit entries, *Verify integrity*.
  - First-run "Which folders may JARVIS use?" dialog.
  - Developer "Run tool" panel (Settings → Advanced).
  - New original icons: shield, log.
- **Fixed:**
  - UI tests leaked every app window, so each theme switch restyled all of them (one test took 70 s). Windows are now deleted on teardown; the UI suite went from about 145 s to 28 s.
  - The fake model's per-token delay depended on the Windows timer resolution (1 ms became 15.6 ms). It now keeps its average delay.
  - The persona would have told the model it can "use tools" as soon as the engine existed. That phrase now waits for Phase 6.
  - The first policy draft put its denylist inside the last TOML table. Safe mode caught it; the file is fixed and a test guards it.
- **Tests:** PathGuard attack cases (24, including a real junction into `C:\Windows` and 8.3 names); decision table (53 checks); executor end to end (13); static rules (only the executor calls `Tool.run`; no raw-command fields; layering; the policy file is never written by code); tool contract suite; secrets and truncation; Phase 5 UI (9).

### 2026-11-19: Phase 4: Chat and conversation (v0.4.0)
- **New dependency:** pypdf 7.1.1 (BSD-3) for PDF attachments. No downloads.
- **New code:**
  - `contracts/chat.py`; migration `0003_conversations` (conversations, messages with FTS5 search, `tasks.conversation_id`); `data/repos/conversations.py`.
  - `chat/service.py` `ConversationService`: streaming turns as cancellable `chat.turn` tasks, stop, regenerate, edit-and-resend, per-conversation model profile, auto-titles (Fast model), rolling summaries, search, rename/archive/delete, Markdown export, prompt viewer, pre-warm.
  - `chat/context.py` (persona + capability honesty + summary + budgeted history), `chat/attachments.py` (text/code/PDF as untrusted content), `chat/prompts/persona.md`.
  - Settings: new `[chat]` section (temperature, answer length, stream batching, auto-title, attachment limits).
- **UI:**
  - Assistant page: conversation list with search and right-click Rename / Export / Archive / Delete; streaming Markdown answers with Copy, Copy code, Regenerate, stats; Edit on the last message; Stop (`Ctrl+.`); attachments; profile switch; prompt viewer (ⓘ); `Ctrl+N` new chat.
  - Floating window: the same conversation, compact.
- **Performance (ADR-024):** short date-only persona so Ollama's prompt cache is reused; titles and summaries only after 15 s idle; other models unloaded only when memory is short; model pre-warm while typing. Warm first token went from 7–10 s to 0.11–0.54 s; stop takes 5–8 ms (`docs/06` §0.1).
- **Fixed:**
  - GUI stalls of up to 280 ms while the real model streamed. Cause: Windows 11 power throttling of a JARVIS window that is not in front. JARVIS now asks for full speed for its own process only while an answer is being written (ADR-025). Hidden messages no longer re-render, and the render rate adapts to render cost. Longest gap is now 19–30 ms.
  - A test-suite hang: the 1 100-token live test (~2 min) tripped the 120 s hang detector, whose forced exit crashed with an access violation and left the process frozen. The detector now allows 300 s.
  - Auto-titles from the Fast model were kebab-case, CamelCase or copied from the answer ("update settings > update windows and driver"). Titles now come from the request only, with one worked example and a JSON schema, and a guard rejects anything that looks copied (fallback: the first words of the message).
  - The stats line under an answer could not wrap, so long answers were pushed past the window edge. It now has its own line.
  - The persona made the model refuse long answers ("I cannot generate long-form content"): its list of things JARVIS cannot do yet was read too broadly. It now says first what chat can do; unit and live tests guard it.
  - `CoreBridge.call` raised inside a Qt slot when a timer fired after the core runtime had stopped (seen with the composer's typing timer). It now reports `E_CANCELLED` through the normal error path; regression test added.
  - Answers were clipped, code did not wrap, answers had a border, the conversation list scrolled sideways.
  - The ModelManager's memory guard unloaded the Balanced model to run a title job even with plenty of free memory.
- **Tooling:** `scripts/check.ps1` runs wall-clock budget tests (marker `timing`) in a second pass without coverage. `StallWatchdog` records when each stall happened.
- **Tests:** unit (context, attachments, titles, search sanitiser), PowerQoS, integration (`ConversationService` with a scripted provider, 15), UI (chat page, floating window, stop, errors, 1 500-word streaming stall test), and live tests against qwen3:4b-instruct (chat service, real-model GUI stall test).

### 2026-11-19: Phase 3: Local AI model engine (v0.3.0)
- **Installed (owner-approved):** Ollama 0.40.16 via winget, with its model folder set to `M:\JARVIS-models`. Models qwen3:1.7b (Fast) and qwen3:4b-instruct (Balanced), 3.6 GB in total. qwen3:4b was downloaded, found unsuitable, and deleted (ADR-022).
- **New dependency:** httpx 0.28.1.
- **New code:**
  - `contracts/llm.py`
  - `brain/`: provider protocol and base, with structured output (one repair retry) and native or JSON-fallback tool calls; loopback-only Ollama provider; test doubles; catalog loader; token budgeting; ModelManager with profiles, resource guard, downloads, delete, benchmarks
  - `integrations/ollama_runtime.py`: uses an external server or manages a private one (no cloud, 1 model, below-normal priority, watchdog)
  - `data/repos/models.py` and migration `0002_models`
  - `config/model_catalog.toml`: 13 models, sizes and licenses verified against the registry
- **UI:**
  - Models page (`Ctrl+4`): engine status and start, profiles, catalog cards with license, hardware-fit and benchmark info, download with progress and cancel, benchmark, delete.
  - The header AI pill shows the real engine state and opens Models.
- **Scripts:** `scripts/model_tool.py` (status/pull/bench/profile) and `scripts/igpu_experiment.py`.
- **Measured:**
  - Balanced 12.7 tokens/s, first token 0.41 s.
  - Fast 20–26 tokens/s.
  - The iGPU is 38 % slower than the CPU, so it stays off.
  - Results are in `docs/06` §0.
- **Fixed:**
  - Theme-change handlers called deleted widgets (lambda connections). Now bound-method slots, with a regression test and a static rule.
  - The benchmark memory sampler missed Ollama's `llama-server` runner and started before the previous model was unloaded.
  - UI tests could reach the real Ollama. They now always use test doubles.
- **Tests:** provider protocol (mock transport), catalog and tokens, ModelManager, runtime with a stand-in server process, Models page UI, and a live contract suite (12 passing on real models).

### 2026-11-18: Phase 2: Desktop application shell (v0.2.0)
- Added PySide6-Essentials 6.12.0 (ADR-020) and pytest-qt 4.5.0.
- New `jarvis.ui` package:
  - Design system: tokens for dark/light, generated QSS, original icon set (ADR-021), WCAG AA contrast enforced by tests.
  - Components: button, icon button, text field/area, toggle, select, card, key hint, status pill, progress row, empty state, banner, toasts, confirm dialog, Markdown view, composer, sidebar, header.
  - Main window, floating assistant window, system tray, global hotkey via `RegisterHotKey`, `CoreBridge` (GUI ↔ core loop), stall watchdog, shortcut sheet.
  - Pages: Assistant (true capability status; chat disabled until phases 3–4), Tasks (live list, cancel/pause/resume, details timeline, built-in *System check* task), System Monitor (psutil every 2 s while visible), Settings (tray, start with Windows, theme, hotkey, data folders, log level, watchdog).
- `python -m jarvis` now starts the desktop app; `--minimized` starts in the tray; `--headless --selftest` unchanged.
- New: `core/autostart.py` (HKCU Run), `diagnostics.py`, `scripts/ui_snapshots.py`, `scripts/measure_ui.py`.
- Fixed:
  - Hotkey log call used a reserved `LogRecord` key, which crashed startup.
  - Non-ASCII hotkey keys were accepted.
  - Toasts never auto-dismissed when their window was hidden.
  - Ctrl+Enter submitted the composer instead of reaching the window.
  - An unclosed aiosqlite connection or a stuck core thread could block process exit. aiosqlite's worker is now a daemon, the core thread is a daemon, and `Services.close` is bounded and shielded.
- Tests:
  - New UI suites: design system, shell, a 10 s responsiveness test, live global-hotkey test, autostart on a test registry key.
  - New architecture rules: UI goes through the bridge, services never import UI, no reserved log keys.
  - pytest now dumps stacks and exits if a test hangs for more than 120 s.
- Measured: cold start 1.4 s, hotkey → window 26 ms, idle 134 MB / 0.1 % CPU, clean shutdown 0.19 s.

### 2026-11-18: Phase 1: Foundation (v0.1.0)
- Owner approved the Phase 0 architecture and ADR-012; installed uv 0.13.9 (winget, owner-approved) and CPython 3.13.18 into `.uv/python` (ADR-019).
- Added `pyproject.toml`, `uv.lock` and `.python-version`. Runtime deps: pydantic, tomli-w, aiosqlite, psutil, pywin32. Dev deps: pytest, pytest-asyncio, pytest-cov, ruff.
- Added `jarvis` package:
  - `contracts`: errors, tasks, events.
  - `core`: paths, settings, JSON logging with redaction, event bus, core runtime thread, process supervisor with Windows Job Objects, externals detection, capability registry, single-instance guard, crash handlers.
  - `data`: aiosqlite database, forward-only migrations with backups and checksums, `0001_foundation`.
  - `tasks`: manager with validated state machine, priority slots, progress throttling, timeouts, cancellation incl. forced and process-tree kill, pause/resume, interrupted-on-startup.
- Added `python -m jarvis --headless --selftest`, `scripts/audit_environment.py`, `scripts/check.ps1`.
- Added the test suite: 319 tests (unit, architecture rules, integration) with all passing.
- Fixed during testing: second-instance focus message raced the primary's pipe creation (now retried until timeout); headless "running" line was not flushed.
- Docs updated: 07 (installed versions), 08 (layout/startup), 10 (actual `tasks` schema), 16 (verified setup), 19 (ADR-012 accepted, ADR-019).

### 2026-11-18 — Phase 0: Environment audit and architecture
- Performed read-only hardware/software audit of the target laptop (Intel Core Ultra 5 322, 16 GB RAM, Intel iGPU + NPU, Windows 11 Home 26300, Python 3.15.2, Git 2.56.1).
- Found Python 3.15 incompatible with onnxruntime/openvino wheels → selected Python 3.13 via uv (ADR-003/004).
- Created documentation package: `README.md`, `docs/01`–`docs/19`.
- Created phase prompts `prompts/00`–`prompts/18`.
- Created tracking files: `PROJECT_STATUS.md`, `NEXT_STEP.md`, `KNOWN_ISSUES.md`, `IMPLEMENTATION_CHECKLIST.md`, this changelog.
- Created project folders (`src`, `tests`, `config`, `scripts`, `assets`, `data`, `logs`, `models`) and `.gitignore`.
- No application code written; no software installed; no system settings changed.

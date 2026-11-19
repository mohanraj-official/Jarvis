# 13 — UI/UX Specification

## 1. Design principles

1. **Calm, premium, dark-first.** Deep neutral surfaces, one accent color, generous spacing, no neon overload, no fake "sci-fi HUD".
2. **Truthful UI.** Every indicator binds to real state from `EventBus`. Unavailable features show a reason and, where possible, a fix action.
3. **Simple by default, deep on demand.** Everyday surfaces (assistant, tasks) are minimal; technical details sit behind *Advanced* disclosures.
4. **Keyboard-first.** Everything reachable without a mouse; visible focus.
5. **One design system.** All screens are composed from `ui/components`; colors and sizes come only from `ui/theme/tokens.py`.

## 2. Design tokens (`ui/theme/tokens.py`)

| Token group | Dark (default) | Light |
|---|---|---|
| `bg.app` | `#0E1013` | `#F6F7F9` |
| `bg.surface` | `#15181D` | `#FFFFFF` |
| `bg.elevated` | `#1C2027` | `#FFFFFF` (+shadow) |
| `bg.hover` | `#232833` | `#EEF0F4` |
| `border.subtle` | `#262B34` | `#E2E5EA` |
| `text.primary` | `#E8EAED` | `#16181C` |
| `text.secondary` | `#A3A9B4` | `#4E5562` |
| `text.muted` | `#6E7581` | `#7C8390` |
| `accent` | `#4C8DFF` | `#2F6FE4` |
| `accent.fg` | `#FFFFFF` | `#FFFFFF` |
| `success` / `warning` / `danger` / `info` | `#3FB97A` / `#E3A33B` / `#E5534B` / `#58A6FF` | `#1F8A55` / `#B7791F` / `#C93C37` / `#2F6FE4` |
| `listening` (mic live) | `#E5534B` pulse | same |

- **Typography:** Segoe UI Variable (Windows 11 system font, no download); sizes 12 / 13 (body) / 15 / 18 / 22 / 28; weights 400/600; code: Cascadia Mono (ships with Windows Terminal) → fallback Consolas.
- **Spacing scale:** 4, 8, 12, 16, 20, 24, 32, 40.
- **Radius:** 6 (controls), 10 (cards), 14 (floating window), full (pills).
- **Motion:** 120 ms (hover/press), 180 ms (panel), 240 ms (window show); ease-out; disabled when Windows "Animation effects" is off.
- **Icons:** one set only: original stroke icons in `src/jarvis/ui/icons.py`, recoloured from tokens (ADR-021).
- Contrast for text ≥ 4.5:1 (verified for both themes in a unit test computing WCAG ratio from tokens).

## 3. Information architecture

Sidebar (collapsible to icons), grouped:

| Group | Page | Phase available | Purpose |
|---|---|---|---|
| Assistant | **Home / Assistant** | 2 (shell), 4 (chat) | Conversation, composer, task strip |
| | **Voice** | 9 | Mic devices, mode, wake word, voices, test |
| Work | **Tasks** | 2 (basic list) / 15 | Running/queued/history, details, cancel |
| | **Projects** | 8 / 11 | Projects & dev workspaces |
| | **Automation** | 7 | Browser workflows, saved routines |
| | **Agents** | 14 | Agent list, enable/disable, run traces |
| Knowledge | **Memory** | 8 | Memories, suggestions, documents, export |
| System | **Models** | 3 | Model Manager, profiles, benchmarks |
| | **Permissions** | 5 | Locations, grants, policy, app/domain lists |
| | **Activity** | 5 | Audit/tool-call log |
| | **System Monitor** | 2 | CPU/RAM/disk/model memory |
| | **Settings** | 2 | General, appearance, hotkeys, startup, data, advanced |

Pages appear only when their capability is implemented (FR-UI-008). Features within an implemented page that are unsupported on this hardware are shown with a *Not supported on this hardware* pill and explanation, never as active buttons.

## 4. Layouts

### 4.1 Main window (default 1200×780, min 900×600)
```
┌────────┬──────────────────────────────────────────────────────────┐
│ ◉ JARVIS│ Header: page title · model pill (Balanced · qwen…·Ready) │
│        │         · task indicator (2 running) · mic state · ⋯       │
│ Nav    ├──────────────────────────────────────────────────────────┤
│ groups │                                                          │
│        │                 Page content (max width 920 for chat)    │
│        │                                                          │
│ ───── │                                                          │
│ Status │                                                          │
│ footer │                                                          │
└────────┴──────────────────────────────────────────────────────────┘
```
### 4.2 Assistant page
- Left: conversation list (search, new, pinned) — collapsible.
- Center: messages (user right-aligned subtle bubble, assistant full-width Markdown), tool activity rendered as compact **action cards** (icon, title, status, expandable details/preview), approval cards inline.
- Composer: multiline field, attach button, mic button (hold/click), profile selector, Send/**Stop** (Stop replaces Send while generating), character/token hint.
- Task strip above composer when tasks run: name, progress bar, cancel.
- Empty state: greeting, 4 example prompts that actually work at the current phase, model status if not ready (with *Open Model Manager*).

### 4.3 Floating assistant (420×560, resizable, radius 14)
Header (drag area, pin-on-top toggle, expand-to-main, close), message list (last conversation or new), composer. Appears near the cursor's monitor top-right; `Esc` hides; `Ctrl+Enter` expands.

### 4.4 Approval dialog / card
Title ("JARVIS wants to move 37 files"), user's request quote, agent rationale (labelled "JARVIS's reason"), risk chips, scrollable preview list (action · from → to · size), untrusted-source warning banner, buttons right-aligned: **Deny** (secondary, default focus for destructive), *Allow once* (primary), *Allow for this session*, *Always allow* (only where permitted).

### 4.5 Tasks page
Tabs: Running · Queued · History. Row: status icon, title, origin (you/agent), progress, elapsed, actions (Cancel/Retry/Resume/Open output). Detail drawer: events timeline, tool calls, logs, errors with hints.

### 4.6 Models page
Cards per catalog entry: name, profile, size on disk, RAM needed, license (with "non-commercial" warning chip), hardware fit badge (*Good fit* / *Slow* / *Too large*), status (Not installed / Downloading 43 % / Installed / Loaded), actions (Download, Cancel, Set as profile, Benchmark, Delete). Ollama runtime status panel at top with Start/Install guidance.

### 4.7 Permissions & Activity
Permissions: tabs Locations · Grants · Apps · Domains · Command templates · Policy (read-only view + checksum). Activity: virtualised table with filters (time, tool, level, outcome, agent), row detail, *Verify audit integrity* button.

## 5. Component library (minimum set, Phase 2)

| Component | States / variants |
|---|---|
| Button | primary, secondary, ghost, danger; default, hover, pressed, focus, disabled, loading |
| IconButton | with tooltip (mandatory) |
| TextField / TextArea | default, focus, error with message, disabled |
| Toggle, Select, Slider | — |
| Card, Section, Divider | — |
| StatusPill | neutral, success, warning, danger, info, live (pulsing) |
| ProgressRow | determinate, indeterminate, cancellable |
| EmptyState | icon, title, body, primary action |
| InlineError / Banner | error, warning, info with action |
| Toast | auto-dismiss 5 s; persistent for errors |
| ConfirmDialog / ApprovalDialog | as §4.4 |
| MarkdownView | headings, lists, tables, code blocks with copy, links open via `sys.open_url` policy |
| SidebarNav, HeaderBar, KeyHint, Spinner | — |

## 6. Interaction patterns

- **Loading:** skeleton rows for lists > 300 ms; spinners only inside buttons.
- **Long operations:** always a task with progress; never a modal spinner.
- **Errors:** inline near cause + toast for background failures; message = what happened + why + action (NFR-USE-003).
- **Destructive confirmations:** require reading the preview; no "don't ask again" for destructive.
- **Mic state:** red pulsing pill in header + tray icon variant whenever audio is being captured.
- **Shortcuts:** `Ctrl+Alt+J` floating assistant · `Ctrl+N` new chat · `Ctrl+K` command palette (Phase 4) · `Ctrl+/` shortcuts · `Ctrl+.` stop generation · `Ctrl+Alt+Shift+J` emergency stop · push-to-talk default `Ctrl+Alt+Space` (configurable).

## 7. Responsive behaviour
- < 1000 px width: sidebar collapses to icons; conversation list becomes a drawer.
- Floating window min 360×420; composer stays visible; long messages scroll.
- DPI: Qt high-DPI scaling with `PassThrough` rounding; icons SVG; tested at 100/125/150 %.

## 8. Tray
Icon states: idle, working (badge), listening (red dot), paused, error. Menu: Open JARVIS · Floating assistant · Pause/Resume listening · Stop everything · Turn off JARVIS. Left click toggles floating assistant; double click opens main window.

## 9. Acceptance checklist (used each UI phase)
- [ ] No hardcoded colors outside tokens (automated scan)
- [ ] Every button triggers a real action or is absent
- [ ] Empty/loading/error states for every list and page
- [ ] Keyboard navigation and focus visible
- [ ] 125 % DPI screenshot reviewed
- [ ] Dark and light screenshots reviewed
- [ ] UI stays responsive during a simulated 10 s core task (pytest-qt)

## 10. Implementation notes (Phase 2, 2026-11-18)
- **Contrast-driven token changes:** contrast is checked automatically by `tests/ui/test_design_system.py` (WCAG AA ≥ 4.5:1 for every text/background pair actually used).
  - Added `accent_fill` for primary-button backgrounds: white on the dark theme's `#4C8DFF` accent was only 3.2:1.
  - Light theme: `accent`, `success`, `warning`, `danger` and `info` were darkened.
  - Dark theme: `danger` was lightened.
  - The danger button no longer turns white-on-red on hover.
- **Pages available now:** Assistant, Tasks (basic), System Monitor and Settings. Other pages appear when their phases deliver them.
- **Tray menu now:** Open JARVIS, Floating assistant, Turn off JARVIS. Not shown until they work: *Pause listening* (Phase 9) and *Stop everything* (Phase 16).
- **Composer before chat exists:** the input area is replaced by a readable explanation ("Chat arrives once the local AI engine is set up"), and Send is disabled.
- **Floating window keys:** `Esc` and `Ctrl+Enter` are handled in `keyPressEvent`, so they work whichever child has focus.
- **Screenshots:** reviewed renders at 125 % for both themes are in `tests/manual/screenshots/`. Regenerate them with `uv run python scripts/ui_snapshots.py`.

## 11. Implementation notes (Phase 4, 2026-11-19)
- **Assistant page as built:**
  - Left: conversation list (260 px): *New chat* (`Ctrl+N`), search (titles and message text, 250 ms debounce), right-click menu Rename… / Export as Markdown… / Archive / Delete… (delete asks for confirmation and says it is permanent). Pinning and collapsing the list are not built yet.
  - Header: conversation title, floating-assistant hotkey hint, and an ⓘ button that shows the exact prompt last sent to the model (messages, token estimate, how many older messages were left out, whether a summary was used).
- **Messages:**
  - User: right-aligned bubble with *Edit* on the last one (edit-and-resend).
  - Assistant: full-width Markdown (code blocks wrap, no border) with Copy, one *Copy code* per code block (first 4), *Regenerate* on the last answer, and a stats line (model · tokens/s · time to first words · "cut off at the length limit" when it was).
  - Status pill: *Stopped* / *Failed*. Failed answers show the error and its hint, with *Open Models* when the engine is the cause.
  - While streaming, the Markdown is re-rendered at most 15 times per second; the list follows the bottom unless the user scrolled up.
- **Composer:**
  - `Enter` sends, `Shift+Enter` new line, `↑` in an empty box recalls the last message.
  - Send becomes **Stop** while answering; `Ctrl+.` also stops.
  - *Attach* (text, code, PDF; up to 5, shown as removable chips).
  - Profile selector (only when more than one chat profile is assigned) and the model name (main window only).
  - No character/token hint and no mic button yet (voice is Phase 9).
- **Task strip:** not built; chat turns appear on the Tasks page instead.
- **Floating window:** same `ConversationView` in compact mode, following whichever conversation is open in the main window (and vice versa).
- **Empty state:** example prompts that work with chat only (no tool use yet).

## 12. Implementation notes (Phase 5, 2026-11-19)
- **Approval dialog (§4.4)** as built:
  - Contents: "JARVIS wants to: …", a level pill (Read only / Changes things / Administrator), risk pills, an untrusted-content warning naming the sources, *You asked*, *JARVIS's reason* (labelled, never trusted), *Why JARVIS is asking*, details (redacted arguments), the preview list, a "cannot be undone" banner when relevant, and a countdown to automatic denial.
  - Buttons right-aligned: Deny · Always allow · Allow for this session · Allow once, showing only those the policy permits.
  - Deny has default focus; Esc or closing means deny; Enter never approves a destructive action.
  - One dialog at a time (queued). It opens without taking focus; when the main window is hidden it stays on top and a tray notification appears.
  - Not built yet: inline approval cards in chat (Phase 6).
- **Permissions (§4.7), `Ctrl+5`:**
  - Authorised locations (add with access choice, change access, remove) and granted permissions (revoke, end all session permissions).
  - The policy shown read-only with path, SHA-256 and every rule; the always-blocked list; a safe-mode banner when the file is invalid.
  - The "Apps and websites" card says these lists arrive in Phases 6–7 (nothing editable that would do nothing). The planned *Command templates* tab arrives with Phase 6.
- **Activity (§4.7), `Ctrl+6`:**
  - Search plus result and level filters over the last 500 calls.
  - The details pane shows level, actor, origin, decision, redacted arguments, the result summary and the call's audit entries.
  - *Verify integrity* re-checks the whole hash chain.
  - It refreshes live (debounced) only while visible. A plain table widget is enough at this size; a model/view table can replace it if the history grows.
- **First run:** "Which folders may JARVIS use?" appears 0.4 s after the main window first shows, once.
- **Developer tools:** Settings → Advanced → toggle shows the *Run tool* panel (tool picker, JSON arguments pre-filled with an example, result as JSON).

## 13. Implementation notes (Phase 8, 2026-11-19)
- **Memory page** (`Ctrl+8`, Work group). A summary line shows the counts and database size, with a warning above `memory.db_warning_gb`. Actions: Add memory, Export…, Delete everything… (confirmation lists the counts). Tabs:
  - **Memories:** kind filter, word filter, table, Edit…, Pin / unpin, Forget (confirmed).
  - **Suggestions:** pending only; Remember, Edit and remember…, Reject. The tab title shows the count.
  - **Documents:** indexed folders with status and counters; Add folder…, Index / resume, Pause, Re-index all, Remove; the files of the selected folder with status and reason.
  - **Search:** one box over memories, chats and documents. Double-click opens the chat, selects the memory, or opens the document's folder in Explorer (the file itself is never opened or run).
- **Projects page** (`Ctrl+9`): list and detail (folder, notes, chats); New / Edit / Delete; "Add the open chat"; choosing a folder offers read access (Permissions flow).
- **Chat:** memory cards under the answer. Remembered items offer Edit… / Forget; suggestions offer Remember / Edit… / No thanks. Reopened chats show each card's current state (Saved, Forgotten, Not remembered, No longer saved).
- **Empty state:** explains that JARVIS remembers only what you tell it or accept, and that everything stays local.

## 14. Implementation notes (Phase 9, 2026-11-19)
- **Voice page** (`Ctrl+0`, System group):
  - on/off with an explanation of when the mic is open;
  - speech models (status, size, licence; one Download button, run as a task);
  - microphone/speaker selection, with a live level meter and a speaker test;
  - language (English · Tamil · Detect);
  - toggles: read answers aloud, auto-send, "Hey Jarvis", conversation mode, barge-in (with a headphones note), debug recording;
  - voices, including the Tamil voice and how to add it in Windows;
  - the latency of the last turn.
- **Header pill:** Mic off · Mic ready · Listening for "Hey Jarvis" (amber) · Listening… · Transcribing… · Thinking… · Speaking…; click opens the Voice page.
- **Overlay:** a frameless, always-on-top bar near the bottom of the screen, shown while active. It shows the state, a level bar while recording, and the transcript with "Sending in 1.5 s…" and **Don't send**, plus **Stop**.
- **Composer:** a mic button (click to talk; ends by itself after a pause).
- **Tray:** "Pause listening / Turn voice on".

## 15. Implementation notes (Phase 10, 2026-11-19)
- **Capture indicator:**
  - a 450 ms blue border around the captured area;
  - a "Screen captured" header pill for 6 s, whose tooltip says who captured what and which windows were blurred;
  - clicking the pill opens the viewer.
- **Screenshot menu** in both composers: Whole screen · Choose an area… · A window…. JARVIS's windows hide for 350 ms during the capture. The image is attached to the message and described when sent.
- **Region selector:** dimmed full-screen overlay on the screen under the cursor; drag to choose; Esc cancels; reports physical pixels.
- **Image viewer:** the capture with a "Show recognised text" toggle (OCR boxes), Copy text, Save as…, Ask JARVIS about it.

## 16. Implementation notes (Phase 11, 2026-11-19)
- **Code page** (Work group; a separate page rather than a Projects tab):
  - code workspaces: Add project folder…, New project… (template, name, parent folder);
  - an overview card with a git pill and git status;
  - Run tests / Lint / Install dependencies (as cancellable tasks with Stop), with a live monospace console (ANSI stripped, Copy output);
  - proposed and applied changes: Review… opens the diff viewer; Revert (confirmed);
  - GitHub: a password field, Connect / Disconnect, and status.
- **Diff viewer:** a file list with checkboxes (new/changed/deleted, +/−) and the unified diff coloured (added green, removed red, hunk headers blue); Apply selected files / Reject / Close. Applied patches are view-only.
- **Notification:** a toast "JARVIS proposed a code change — review it on the Code page".

# Phase 2 — Desktop Application Shell and Design System

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Deliver the real desktop application: main window with sidebar navigation, header, design-token theme (dark default, light), reusable component library, system tray, global hotkey, floating assistant window (composer present but sending disabled with an honest "AI engine not set up yet — Phase 3" state), Settings page, System Monitor page and a basic Tasks list bound to the Phase 1 TaskManager. UI must remain responsive while the core runs long tasks.

## 2. Documentation to read
`docs/13` (all), `08` §4–5, §8, `09` M02, `04` (PERF, USE), `19` ADR-001/002/013, checklist UI section.

## 3. Preconditions
- [ ] Phase 1 status *Completed*; `uv run pytest -q` passes now (run it).
- [ ] `python -m jarvis --headless --selftest` exits 0.

## 4. Dependencies
`PySide6` (LGPL-3.0). Icons: Lucide SVG subset copied into `assets/icons/` with `assets/icons/LICENSE` (ISC). No other UI libraries.

## 5. Files to create / modify
```
src/jarvis/ui/{__init__,bridge,app_window,floating,tray,hotkey,notifications,page_registry}.py
src/jarvis/ui/theme/{tokens,qss,fonts}.py
src/jarvis/ui/components/{button,icon_button,text_field,toggle,select,card,status_pill,progress_row,empty_state,banner,toast,confirm_dialog,markdown_view,sidebar_nav,header_bar,key_hint,spinner}.py
src/jarvis/ui/pages/{assistant,tasks,system_monitor,settings}.py
src/jarvis/app.py                (GUI mode default; --headless kept)
src/jarvis/core/config.py        (UI/hotkey/startup settings)
assets/icons/*.svg, assets/app.ico
tests/ui/test_*.py, tests/manual/phase02.md
```

## 6. Depends on
Phase 1: runtime, EventBus, settings, TaskManager, capabilities, single instance (focus message now shows the window).

## 7. Interfaces and contracts
`CoreBridge` and `HotkeyManager` per `docs/09` M02. Page registration via `PageSpec(id, title, icon, group, factory, capability_id)`; pages appear only if capability available (FR-UI-008).

## 8. Implementation requirements
1. `CoreBridge.call()` uses `run_coroutine_threadsafe`; completion delivered through a queued Qt signal to the GUI thread; exceptions surface as `ErrorInfo` to the caller callback.
2. EventBus → single `event` Qt signal; pages subscribe by topic in the GUI thread.
3. Theme: tokens per `docs/13` §2 → QSS generated once per theme; runtime theme switch re-applies stylesheet; WCAG contrast test from tokens.
4. Main window layout and sizes per `docs/13` §4.1; remembers geometry; close → tray (configurable).
5. Tray per `docs/13` §8 (states: idle, working, paused, error; *listening* added in Ph9). "Turn off JARVIS" runs the shutdown sequence from `docs/08` §8.
6. Hotkey: `RegisterHotKey` via native event filter; default `Ctrl+Alt+J`; configurable in Settings with conflict detection (registration failure → message); unregister on exit.
7. Floating window per `docs/13` §4.3; frameless with custom drag area; `Esc` hides; shows on the monitor where the cursor is.
8. Settings page: General (close-to-tray, start with Windows via `HKCU\...\Run`), Appearance (theme), Hotkeys, Data location (read-only display + open folder), Advanced (log level, open logs folder).
9. System Monitor: CPU %, RAM used/available, disk free per drive, JARVIS process RSS, battery; refresh 2 s via core task using psutil in `to_thread`.
10. Tasks page (basic): list running/history from TaskManager with cancel; detail drawer with events.
11. Assistant page: layout, empty state that honestly states chat arrives with the AI engine; composer disabled with tooltip; no fake messages.
12. Notifications: `QSystemTrayIcon.showMessage` + in-app toasts; `notify` events.
13. DPI: high-DPI policy PassThrough; verify at 125 %.
14. UI stall watchdog (debug setting): 50 ms QTimer measuring drift; logs stalls > 100 ms.

## 9. UI/UX requirements
Follow `docs/13` exactly; no hex colors outside `tokens.py` (add test scanning `src/jarvis/ui` excluding theme); every control has hover/focus/disabled states; keyboard navigation for nav, settings and dialogs; `Ctrl+/` shortcut sheet.

## 10. Security
Start-with-Windows writes only to HKCU Run; no admin. Single-instance pipe accepts only `focus`. Detect if process is elevated → banner warning (no automation exists yet, but warning shown).

## 11. Error handling
Hotkey conflict; tray unavailable; theme load failure → fallback dark; settings save failure → banner with retry; core not responding to bridge call within 10 s → banner "Core busy".

## 12. Async requirements
No blocking calls in GUI thread: psutil, file dialogs results processing, registry writes go through bridge/`to_thread`. Test: run a core task that blocks a worker thread for 10 s and a coroutine that awaits 10 s; GUI timer drift < 100 ms (pytest-qt).

## 13. Unit tests
tokens contrast; QSS generation; page registry visibility by capability; hotkey combo parsing; settings binding.

## 14. Integration tests
Window opens/closes to tray; theme switch; tasks page reflects TaskManager events and cancel works; system monitor values non-zero; bridge round-trip; UI stall test; shutdown sequence terminates runtime < 5 s.
Manual (`tests/manual/phase02.md`): hotkey works while Notepad/Chrome focused; tray menu items; 125 % DPI screenshots dark & light; start-with-Windows toggle.

## 15. Acceptance criteria
FR-UI-001…015 (FR-UI-003, 012, 013, 014 may be P1/P2 — record status) with evidence; NFR-PERF-001/002/003/004 measured and recorded; all tests pass.

## 16. Documentation updates
`docs/13` (any refinements with screenshots paths), `docs/07` (PySide6 version), status files, checklist, `NEXT_STEP.md` → Phase 3.

## 17. Completion report
Format per `prompts/00_MASTER_ORCHESTRATION.md` §7.

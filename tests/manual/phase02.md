# Manual / measured record: Phase 2 (desktop shell)

Date: 2026-11-18 · Lenovo 83UR · Windows 11 Home 26300 · display 1920×1200 at 125 %

## Measured by `uv run python scripts/measure_ui.py`

The real app was launched on a temporary data folder with the test-only hotkey `Ctrl+Alt+Shift+F12` and close-to-tray off.

| Metric | Target | Measured | Result |
|---|---|---|---|
| Launch to "UI ready" (NFR-PERF-002) | ≤ 3 s | 1 396 ms (UI build 496 ms) | Pass |
| Hotkey to floating window visible (NFR-PERF-003) | ≤ 300 ms | 26 ms | Pass |
| Idle RSS (NFR-PERF-004) | ≤ 400 MB | 133.8 MB, 13 threads | Pass |
| Idle CPU, 10 s average (NFR-PERF-005) | < 1 % | 0.1 % | Pass |
| WM_CLOSE to process exit (SC-18 shape) | clean | 191 ms, exit 0, no child processes left, "JARVIS stopped" logged | Pass |
| GUI stall under 10 s of core load (NFR-PERF-001) | < 100 ms | 0 gaps ≥ 100 ms (`test_gui_stays_responsive_during_core_work`) | Pass |

## Visual review

Renders made with `scripts/ui_snapshots.py --scale 1.25` are in `tests/manual/screenshots/`: dark and light, for Assistant, Tasks, System Monitor, Settings and the floating window.

Issues found in review and fixed:
- Status pills stretched to the full header height.
- Shortcut caps mis-split "Ctrl+1 / Ctrl+2".
- The disabled composer showed its message twice, as a faint placeholder plus a label.
- Some labels wrapped awkwardly.
- The sidebar footer printed a raw path.
- The empty-state text was clipped.
- Five token colours were below WCAG AA (see `docs/13` §10).

## Owner checks (pending, take about 5 minutes)

| # | Check | Steps | Expected | Result |
|---|---|---|---|---|
| M2-01 | Launch | `uv run python -m jarvis` | Window opens; tray icon appears | Pending |
| M2-02 | Real display | Look at every page in dark and light on your 125 % screen | Crisp text and icons; nothing clipped | Pending |
| M2-03 | Tray | Left-click the icon; right-click → each item | Left-click toggles the floating window; Open / Floating / Turn off work | Pending |
| M2-04 | Windows notification | Close the window (it hides to the tray) → Tasks → *Run system check* from the tray-opened window, then hide it again | A Windows notification appears when the check finishes while the window is hidden | Pending |
| M2-05 | Start with Windows | Settings → toggle on; sign out and back in; toggle off | JARVIS starts in the tray; the Run entry is removed afterwards | Pending |
| M2-06 | Keyboard only | Use Tab / Shift+Tab / Enter / Space / Esc through all pages | Every control is reachable with a visible focus ring | Pending |
| M2-07 | `Ctrl+Alt+J` in other apps | Press it while Chrome or VS Code is focused | The floating assistant appears focused; Esc hides it | Pending |

## Defects found by running the real app (not caught by the earlier tests)
1. **Startup crash.** The hotkey log call used the reserved `LogRecord` key `name` in `extra`. Fixed. Two guards were added: a static test rejects reserved keys, and the test suite now runs every log call at DEBUG.
2. **Non-ASCII key accepted.** `Ctrl+ä` was accepted as a shortcut, which would register the wrong virtual key. Fixed (ASCII letters and digits only) and covered by a test.
3. **Process could hang at exit.** An unclosed database connection kept a non-daemon aiosqlite thread alive. Fixed (daemon worker thread, bounded and shielded `Services.close`, daemon core thread). The regression test is proven to fail without the fix.

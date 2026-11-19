# Manual / measured record: Phase 4 (chat and conversation)

Date: 2026-11-19 · Lenovo 83UR · Windows 11 Home 26300 · Ollama 0.40.16 (external tray app)

## Environment steps
| # | Step | Result |
|---|---|---|
| M4-01 | `uv add pypdf` (BSD-3, owner-approved with Phase 4) | pypdf 7.1.1; used only for reading the text layer of attached PDFs |
| — | Downloads | None. Uses the Phase 3 models (qwen3:4b-instruct Balanced, qwen3:1.7b Fast) |

## Live measurements (real models, `-m live_ollama`)
`tests/integration/test_chat_live.py` (chat service → ModelManager → Ollama):

| Situation | First token | Notes |
|---|---|---|
| Cold (no model loaded) | 6.4–7.5 s | includes reading 2.5 GB from disk; pre-warm while typing hides most of it (KI-014) |
| Warm, new chat | 0.11 s | persona prefix reused from Ollama's prompt cache |
| Warm, follow-up with history | 0.51–0.56 s | "And what river runs through it?" answered "Seine": history is used |
| Stop → partial answer saved as *cancelled* | 5–8 ms | |
| Auto-title | "Capital of France" | Fast model, after 15 s idle |

`tests/ui/test_chat_ui.py::test_live_gui_responsive_while_real_model_streams`: real window, 1 100-token essay from qwen3:4b-instruct, 20 ms watchdog.

| Version | Longest GUI gap | Stalls ≥ 100 ms |
|---|---|---|
| Before ADR-025 (window not in front) | 113–282 ms | up to 17 |
| GUI thread at above-normal priority (tried, dropped) | 55 ms | 0 (one run) |
| ADR-025: full CPU speed while streaming (shipped) | 18–30 ms in 4 runs | 0 |

## Findings during this phase
1. **First answers took 7–10 s even with a warm model.** A long persona with the time to the minute defeated Ollama's prompt cache, and title jobs loaded the Fast model between turns, which unloaded Balanced. Fixed by ADR-024 (short date-only persona, idle-only background jobs, memory-aware unloading, pre-warm).
2. **The model refused to write an essay.** It said it "cannot generate long-form content or maintain context". The persona's honest list of things JARVIS cannot do yet ("remember things between conversations", "work on code projects") together with "answer concisely" was read too broadly by the 4B model. The persona now first states what chat can do. Found by the live GUI test, which expects 1 000+ tokens.
3. **GUI stalls of up to 280 ms while the real model streamed.** Profiling showed a 4 ms Markdown render taking 30–70 ms, with no garbage-collector pauses and 2 of 6 cores free. Cause: Windows 11 power throttling (EcoQoS) of a process whose window is not in front. Switching it off for JARVIS removed every stall. JARVIS now asks for full speed only while an answer streams (ADR-025). Hidden messages (the floating window follows the same chat) no longer re-render.
4. **Test-suite "hang" explained (KI-009).** The 2-minute live test exceeded the 120 s hang detector; its forced exit crashed (access violation) and froze the process. The limit is now 300 s, and wall-clock tests run in a separate pass without coverage (`scripts/check.ps1`).
5. **Titles from the 1.7B model were poor:** "disk-cleanup defragmentation memory-processes", "SpeedUpWindowsLaptopChecklist", "update settings > update windows and driver". With one worked example and a JSON schema, every probe gave a sensible title ("Optimizing a Slow Windows Laptop", "Starting a Sourdough Starter", "Declining a Meeting").
6. **Screenshots caught a layout bug.** The non-wrapping stats line pushed long answers past the window edge. Fixed.
7. **`CoreBridge.call` after shutdown** raised inside a Qt slot (the composer's typing timer fired after the runtime stopped). It now reports `E_CANCELLED`.
8. **Model accuracy, not an app bug:** in one screenshot answer the 4B model claimed `Get-Process` needs administrator rights (it doesn't). Small local models make such mistakes; JARVIS does not fact-check chat answers (`docs/18` LIM-03).

## Screenshots
`tests/manual/screenshots/{dark,light}-{assistant,floating,…}.png`, rendered at 125 % with a real question answered by qwen3:4b-instruct (`uv run python scripts/ui_snapshots.py --chat`). Reviewed: answer wraps inside the window, code block wraps, Copy / Copy code / Regenerate, stats line, auto-title in the header and the conversation list, floating window shows the same chat.

## Owner checks (pending, optional)
| # | Check | Expected |
|---|---|---|
| M4-02 | Open JARVIS, type a question, press Enter | Words appear within about a second (a few seconds if the model was not loaded); title appears ~15 s after you stop chatting |
| M4-03 | Ask for a long essay, click **Stop** (or `Ctrl+.`) | Stops at once; the answer is kept and marked *Stopped* |
| M4-04 | Attach a PDF or text file and ask for a summary | Summary of the file; ⓘ shows the file wrapped as untrusted content |
| M4-05 | `Ctrl+Alt+J` while an answer streams in the main window | Floating window shows the same conversation, still streaming |
| M4-06 | Right-click a conversation → Export as Markdown… / Delete… | File written; delete asks first and says it is permanent |
| M4-07 | Quit and restart JARVIS | Conversations and messages are still there; search finds words from old answers |

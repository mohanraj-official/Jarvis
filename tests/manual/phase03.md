# Manual / measured record: Phase 3 (local AI model engine)

Date: 2026-11-19 · Lenovo 83UR · Windows 11 Home 26300

## Environment steps (owner-approved)
| # | Step | Result |
|---|---|---|
| M3-01 | `winget install --id Ollama.Ollama -e` | Ollama 0.40.16 installed (~3.2 GB, C:). Its tray app serves on 127.0.0.1:11434 and starts at sign-in |
| M3-02 | User env var `OLLAMA_MODELS=M:\JARVIS-models`; owner set Ollama app → Settings → Model location = `M:\JARVIS-models` | Verified in Ollama's server log (`OLLAMA_MODELS:M:\\JARVIS-models`) and app settings |
| M3-03 | Downloads through JARVIS's ModelManager (`scripts/model_tool.py pull`) | qwen3:4b 205 s · qwen3:1.7b 112 s · qwen3:4b-instruct 210 s; one at a time; auto-assigned to empty profiles |
| M3-04 | Owner-approved swap: Balanced = qwen3:4b-instruct; qwen3:4b deleted | Models on disk: 3.6 GB (qwen3:1.7b + qwen3:4b-instruct) |

## Benchmarks
See `docs/06_FEASIBILITY_ASSESSMENT.md` §0. Results are also stored per model in the JARVIS database and shown on the Models page.

## Live tests (`uv run pytest -m live_ollama`)
12 passed against the real server, on both qwen3:1.7b and qwen3:4b-instruct:
- health and listing
- chat with usage figures
- structured JSON output
- native tool call (`get_weather` called with "Chennai")
- streaming cancellation in under 1 s
- unknown model → `E_NOT_FOUND`

## Desktop app re-measured (`scripts/measure_ui.py`, engine running)
| Run | Launch → UI ready | UI build | Idle RSS | Idle CPU | Hotkey → window | Shutdown |
|---|---|---|---|---|---|---|
| 1 (just after a screenshot render) | 3 046 ms | 1 557 ms | 163 MB | 0.49 % | 54 ms | 296 ms |
| 2 | 1 292 ms | 551 ms | 169 MB | — | — | — |
| 3 | 1 381 ms | 564 ms | 176 MB | — | — | — |

Run 1 is treated as a cold-cache outlier. Runs 2–3 match Phase 2 (1.4 s). The engine probe runs in the background and does not delay the window.

## Findings during this phase
1. `qwen3:4b` now resolves to the Qwen3-4B-**Thinking**-2507 weights (registry layer identical to `qwen3:4b-thinking-2507-q4_K_M`). Benchmarks now record `done_reason` so this is detectable automatically.
2. **Memory sampler was wrong.** Peak memory read 41 MB: Ollama 0.40 runs models in a child `llama-server` process. Fixed to sum the whole server process tree; it now reads 3.1 GB for the 4B model, matching Task Manager.
3. **Memory sampler started too early.** It caught the previous model's memory before the unload finished. Fixed: sampling starts after the server reports nothing loaded.
4. **Theme-change crash in deleted widgets.** Theme handlers were lambdas, so deleted widgets were still called. Fixed with bound-method slots, a regression test proven to fail without the fix, and a static rule.
5. **Ollama app overrides the model folder.** The app's own model-location setting overrides `OLLAMA_MODELS`, and its settings API refuses other programs (403). JARVIS doesn't work around this; the owner changed it in the app.
6. **iGPU not worth it.** The integrated GPU (Vulkan) works but is 38 % slower at generation than the CPU for qwen3:1.7b.

## Owner checks (pending, optional)
| # | Check | Expected |
|---|---|---|
| M3-05 | Open JARVIS → Models (`Ctrl+4`) | Running · Ollama 0.40.16; Fast = qwen3:1.7b, Balanced = qwen3:4b-instruct; benchmark lines on both cards; header shows "AI ready · qwen3:4b-instruct" |
| M3-06 | Quit the Ollama tray app, then click *Start engine* in JARVIS | JARVIS starts its own server; pill turns Running; quitting JARVIS stops that server |

# 06 — Feasibility Assessment

Based on [05_HARDWARE_AUDIT.md](05_HARDWARE_AUDIT.md): Intel Core Ultra 5 322 (2P + 4LPE cores), 16 GB shared RAM, integrated Intel Xe3 graphics, Intel NPU, no dedicated GPU, Windows 11 Home, ₹0 budget, local-first.

Estimates below are **engineering estimates** from published model sizes and typical CPU throughput for this class of chip. They are not measurements. Phase 3, 9, 10, 12 and 13 must replace them with benchmarks recorded in `data/benchmarks/` and in this document.

## 0. Measured results (Phase 3, 2026-11-19)

Measured on this laptop with `scripts/model_tool.py bench` and `scripts/igpu_experiment.py`. Setup: Ollama 0.40.16, CPU inference, 4 threads, 4 k context, Q4_K_M, a warm model unless stated. About 2.5–4.6 GB of RAM was free during the runs, with normal apps open.

| Model (profile) | Load (cold) | First token, short prompt | First token, 160-token prompt | Generation | Prompt reading | Peak memory | Answer quality checks |
|---|---|---|---|---|---|---|---|
| qwen3:1.7b (Fast) | 1.3–2.4 s | 0.24–0.29 s | 1.4–1.5 s | **20–26 tokens/s** | 115–133 tokens/s | 1.9 GB | one-sentence answer ✓, 3-bullet summary ✓, JSON decision ✓ (1.1–1.5 s) |
| qwen3:4b-instruct (Balanced) | 2.6 s | 0.41 s | 3.0 s | **12.7 tokens/s** | 53 tokens/s | 3.1 GB | one-sentence answer ✓, 3-bullet summary ✓, JSON decision ✓ (2.3 s) |
| qwen3:4b, thinking-2507 (rejected) | 3.8 s | n/a | n/a | 11.8 tokens/s | 49 tokens/s | n/a | ✗ reasoning leaked into answers with `think:false`; with `think:true`, 300 tokens / 24.6 s of reasoning and no answer |
| qwen3:1.7b on the iGPU (Vulkan, experimental) | 5.9 s | 0.32 s | n/a | 16.3 tokens/s (**−38 %**) | 152 tokens/s (+14 %) | 2.1 GB | iGPU slower overall → **stay on CPU** (LIM-21) |

What this means against the earlier estimates (§3.1):
- **Better than estimated.** The Balanced model generates at about 12–13 tokens/s, against the estimated 6–12. The first token arrives in 0.4 s for short prompts and about 3 s for paragraph-length prompts, comfortably within NFR-PERF-007 (≤ 4 s).
- **Fast profile.** At about 25 tokens/s it's suitable for titles, routing and quick replies.
- **Category A confirmed** for chat, summarisation and structured decisions with 1.7–4 B models.
- **Not yet measured.** 7–8 B "Quality" models are still estimated (category B) and will be benchmarked if one is downloaded.

### 0.1 Chat latency (Phase 4, 2026-11-19)
Measured through the full chat path (`ConversationService` → ModelManager → Ollama), `tests/integration/test_chat_live.py` and `tests/ui/test_chat_ui.py::test_live_gui_responsive_while_real_model_streams`, Balanced = qwen3:4b-instruct:

| Situation | First token | Notes |
|---|---|---|
| Cold (no model loaded; includes loading 2.5 GB from disk) | 6.4–7.5 s | Pre-warm on typing hides most of this: the model starts loading while the user writes |
| Warm, first message of a conversation | 0.11 s | persona prefix already in Ollama's prompt cache (0.56 s the first time after the persona text changes) |
| Warm, follow-up with history | 0.51–0.54 s | |
| Stop → answer marked cancelled | 5–8 ms | |
| Generation through the app | 12.9–14.0 tokens/s (9.0–9.5 tokens/s for a 1 100-token essay while the GUI rendered it; longest GUI gap 19–30 ms with ADR-025, up to 280 ms without it) | close to the raw benchmark |

Before the Phase 4 fixes (ADR-024) the first token took 7–10 s even when warm: a ~900-token persona with a per-minute timestamp defeated the prompt cache, and title jobs loaded the Fast model between turns, unloading Balanced. SC-01 / NFR-PERF-007 (≤ 4 s warm) is met; a cold start does not meet 4 s and relies on pre-warm.

### 0.2 Tool turns in chat (Phase 6, 2026-11-19)
Real qwen3:4b-instruct through the full stack (`tests/integration/test_chat_tools_live.py`), per-step timings from Ollama:

| Request | Tools offered | Steps | Prompt | Time | Result |
|---|---|---|---|---|---|
| "How much disk space and RAM am I using?" | 3 | 2 | ~1 500 tokens | 22–40 s | `sys.info`; correct used/free figures (after adding explicit "used" fields) |
| "Organise the files in … by file type" | 10 | 2 | 1 777 tokens | 25–57 s | one approved `fs.organize`; 5 files sorted; undoable |
| Same, before the router fix (15 tools incl. window control) | 15 | 5 | 2 481–3 437 tokens | 116–153 s | detours (`fs.create_dir` ×3), nothing moved |
| "In one sentence, what is a CPU?" | 0 | 1 | short | 3–6 s | plain answer |

Prompt reading runs at ~47–53 tokens/s when not cached (the first tool step); later steps reuse Ollama's cache (3–6 s). Generation slows to ~6–9 tokens/s with a 2–3 k-token context, against ~13 with a short one. All 29 tool definitions together would cost ~3 000 tokens, hence the router (ADR-027).

### 0.3 Voice (Phase 9, 2026-11-19)
Measured on this laptop (CPU only, 4 threads):

| Measurement | Result | Target |
|---|---|---|
| Speech recognition, base.en int8 | 4.1 s clip in 1.0–1.1 s once warm; first call 3.0 s; 30 s of speech in 19.8 s | — |
| Speech recognition, small int8 (multilingual), language given | 4.7 s clip in 3.1 s; with auto-detect 5.8 s | — |
| Model load in the worker | base.en 1.0 s · small 2.0 s | — |
| Piper (en_GB northern_english_male medium) | first audio 1.07 s; 7.4 s of speech in 1.47 s (RTF ≈ 0.2) | — |
| Windows voice (WinRT) | first audio 0.08 s | — |
| Stop speaking | 136 ms (Piper process killed; playback aborted at once) | < 300 ms |
| Wake word "Hey Jarvis" (onnxruntime) | 1.5 % of one core while listening; score 0.999 on "Hey Jarvis", < 0.3 on other speech and noise | NFR-PERF-009 ≤ 5 % |
| VAD (Silero, streaming) | 0.09 ms per 32 ms frame (0.2 % of one core) | — |
| End of speech → first spoken word of the answer (base.en + warm qwen3:4b + Piper, short question, synthetic clip, no mic path) | 5.0–6.4 s including the 0.7 s end-of-speech pause | S6 ≤ 8 s |
| GUI while 30 s of speech is transcribed | longest stall 12 ms | NFR-PERF-001 < 100 ms |

### 0.4 Screen and vision (Phase 10, 2026-11-19)
| Measurement | Result |
|---|---|
| Full-screen capture, 1920×1200 (mss) | 83 ms |
| Windows OCR | 13–137 ms per image (fixtures and a full screen); 30 lines of a real screen in 137 ms |
| qwen3-vl:2b-instruct, new image (≈ 1 050–1 150 prompt tokens at ≤ 1024 px) | 33–47 s (prompt reading dominates); follow-up questions on the same image 2–6 s (Ollama prompt cache) |
| qwen3-vl:2b (Ollama's default tag = thinking variant) | thinks silently even with `think: false`; 14 s per image for 200 tokens, empty answers with short limits → replaced by the instruct variant (ADR-033) |
| Accuracy on fixtures | read "ModuleNotFoundError: No module named 'pandas'", the invoice total 586.00 INR and who it is billed to, and described a drawing correctly |

### 0.7 Orchestration (Phase 14, 2026-11-20)
| Measurement | Result |
|---|---|
| Keyword routing, 68 fixed requests (final) | 95.6 % correct (64-request first set: 93.8 %), about 0.1 ms per request |
| LLM routing, qwen3:4b-instruct (64-request set) | 78.1 %, median 1.8 s per request |
| LLM routing, qwen3:1.7b, thinking off (64-request set) | 53.1 %, median 1.4 s (thinking on: 17.2 %, 8.4 s) |
| Planner (qwen3:4b-instruct), two-agent request → validated plan | 39.4–45.8 s |
| Live tool turns through the orchestrator (SC-05 / SC-03 / SC-06 / plain) | 49.7 s / 59.5 s / 53.1 s / 3.3 s (Phase 6 baseline: same range, LIM-24) |

### 0.6 Audio and video (Phase 13, 2026-11-19)
| Measurement | Result |
|---|---|
| File transcription, base.en int8 (74 s of speech, incl. worker start + model load) | 4.5 s → **16.5× real time** |
| File transcription, small int8, language auto-detected | 17.1 s → **4.3× real time** |
| Subtitles for an 18.6 s spoken video incl. burn-in (SC-14) | 3.0 s; 8 captions, all ≤ 2 × 42 characters; WER 3.3 % |
| Cancel a running FFmpeg conversion (SC-16) | 0.05 s (limit 3 s); process tree gone, partial file deleted |
| Convert a 6 s 640×360 clip (MP4/H.264, MP3, FLAC, WAV) | 0.1–0.3 s each; VP9 WebM 0.8 s |
| Summary of an 18 s memo (qwen3:4b-instruct) | about 31 s including transcription |
| Piper speech to file | 18.6 s of speech synthesised and encoded to MP3 in about 3 s |

### 0.5 Image tools (Phase 12, 2026-11-19)
| Measurement | Result |
|---|---|
| Background removal, ISNet general-use (ONNX, 4 threads), 640×480 photo | 1.1 s per image (first one 2.5 s including model load) |
| Mask quality on 10 synthetic product photos (exact reference masks) | IoU 0.989–0.999 (mean 0.995). Synthetic scenes are easier than real photos (owner check M12-03) |
| SC-13: 10 photos as one batch (open → remove → save PNG) | all 10 done with progress and cancel; outputs `<name>-jarvis.png` next to the originals |
| Classic operations (Pillow) | milliseconds per image |
| Text-to-image | **not installed** (owner skipped the experiment: OpenVINO + LCM-Dreamshaper-v7 int8, 2.3 GB, 4–6 GB RAM, tens of seconds per image expected) |
| GUI responsiveness after `gc.freeze()` at start-up (NFR-PERF-001) | real-model 1 100-token stream: 21 ms longest gap (before: occasional 103–174 ms spikes from about 70 ms generation-2 garbage collections) |
| AI 2× upscaling | **deferred**: no official ONNX release of a Real-ESRGAN-class model (only community conversions); classic 2× enlarge provided instead |

### 0.8 Whole product (Phase 17, 2026-11-20, final measurements)
Real desktop app as its own process (`tests/perf`), quiet machine, on battery, ~4–6 GB of 15.6 GB free.

| Measure | Target | Measured |
|---|---|---|
| Launch → UI ready (NFR-PERF-002) | ≤ 3 s | **5.7–6.2 s** (imports ~2.8 s, services 0.8 s, UI build 2.2 s; was 1.4 s in Phase 2) - missed, KI-052 |
| Idle RSS (PERF-004) | ≤ 400 MB | 239 MB |
| Idle CPU over 60 s (PERF-005) | < 1 % | 0.01 % |
| Hotkey → floating window (PERF-003) | ≤ 300 ms | 30–48 ms |
| First token, warm Balanced (PERF-007) | ≤ 4 s | 0.1 s; ~10 s when the model was swapped out for the title model under memory pressure (KI-053) |
| Stop generation (PERF-008) | ≤ 1 s | 3 ms; next request's first token 0.45 s |
| Cancel a task with a child process (PERF-008) | ≤ 3 s | 0.02 s, nothing left running |
| Shutdown (REL-005) | ≤ 10 s | 0.20 s, exit 0 |
| GUI stall, soak burst workload (PERF-001) | ≤ 100 ms | worst 211 ms (≈ 5 tasks finishing per second); normal use 12–30 ms - KI-054 |
| Memory over time (soak) | no growth trend | before the fix +245 MB private in 40 min (Tasks page rows); after: +9 MB over 2 090 operations (18 min). Full 8 h run pending (KI-055) |
| `procs.list` | — | was ~3.5 s of GIL time per call (froze the GUI up to 1.4 s); one Windows snapshot now: 26 ms |

## 1. Categories

| Code | Meaning |
|---|---|
| **A** | Practical on this laptop |
| **B** | Possible with reduced model size, quality or speed |
| **C** | Needs optional external hardware or an online service (never required) |
| **D** | Not realistically achievable under zero-cost / local-only constraints |

## 2. Memory budget (target, with normal apps open)

| Component | Budget | Notes |
|---|---|---|
| Windows + user's apps | 7–9 GB | Observed ~11.8 GB in use at audit, including browser |
| JARVIS UI + core | ≤ 400 MB | NFR-PERF-004 |
| Resident LLM | ≤ 3.5 GB | ≈ 3–4 B parameters at Q4_K_M with 4–8 K context |
| STT model | ≤ 600 MB | faster-whisper `base`/`small` int8 |
| TTS | ≤ 200 MB | Piper medium voice |
| **Rule** | Only one "heavy" model (LLM ≥ 7 B, VLM, diffusion) may be resident at once | Enforced by Model Manager (FR-BRN-009) |

## 3. Feature-by-feature classification

### 3.1 Text intelligence

| Feature | Cat. | Recommended approach | Expected performance (estimate) |
|---|---|---|---|
| Chat, Q&A, summarisation | **A** | 3–4 B instruction model, Q4 (e.g. Qwen-family 3–4 B, Llama 3.2 3 B, Gemma 4 B, Phi-mini class) via Ollama | ~6–12 tokens/s generation on CPU; first token 1–4 s for short prompts |
| Tool selection / intent routing | **A** | Same model with JSON-schema constrained output; small 1–2 B model optional as router | < 2 s for routing decisions |
| Multi-step planning | **B** | 3–4 B models plan short tasks (≤ 5 steps) acceptably; longer plans need a 7–8 B model ("Quality mode") | 7–8 B Q4: ~2–5 tokens/s, ~5 GB RAM; usable for occasional, not interactive, use |
| Coding assistance | **B** | Coder-tuned 7 B Q4 in Quality mode; 3 B coder for quick edits | Good for snippets, explanations, small refactors; weak for large multi-file reasoning |
| Long documents (> 30 pages) | **B** | Chunked map-reduce summarisation, FTS retrieval | Minutes, runs as background task |
| Frontier-level reasoning | **C** | Optional free-tier online provider, disabled by default, never required | — |

### 3.2 Voice

| Feature | Cat. | Approach |
|---|---|---|
| Speech-to-text (commands, dictation) | **A** | faster-whisper `base.en`/`small` int8 on CPU; Silero VAD (bundled in faster-whisper) |
| Text-to-speech | **A** | Piper (fast on CPU, real-time factor < 0.3 expected); Windows SAPI fallback with zero download |
| Wake word "Hey Jarvis" | **A** | openWakeWord ships a pretrained "hey jarvis" model; ~1–3 % CPU continuous (to be measured) |
| Barge-in / interruption | **A** | Stop TTS playback on VAD speech start |
| Fully natural, low-latency duplex conversation | **B** | Expected end-to-end turn latency 3–8 s with a 3–4 B LLM; not phone-call-natural |
| Voice cloning | **D** | Excluded (quality and ethics) |

### 3.3 Desktop, system and browser automation

| Feature | Cat. | Approach |
|---|---|---|
| Tray, global hotkey, notifications | **A** | Qt `QSystemTrayIcon`, Win32 `RegisterHotKey` |
| Process/app control, file operations, disk/CPU/RAM info | **A** | psutil, pathlib, pywin32 |
| Windows UI Automation (click buttons in apps) | **A/B** | pywinauto UIA backend; works for standard Win32/WinUI apps, unreliable for custom-drawn apps |
| Browser automation (navigate, extract, fill forms) | **A** | Playwright with the already-installed Microsoft Edge channel, isolated profile |
| LLM-driven autonomous multi-step web agent | **B** | Works for short, structured tasks with plan + verification; small models make mistakes, so each irreversible step needs confirmation |
| Elevated operations | **A** | Separate UAC-elevated helper per operation |

### 3.4 Memory

| Feature | Cat. | Approach |
|---|---|---|
| Conversation history, notes, preferences, export | **A** | SQLite |
| Keyword search | **A** | SQLite FTS5 (verified available) |
| Semantic search | **B** | Small embedding model via Ollama (e.g. ~140–300 MB nomic/mxbai/bge class) + `sqlite-vec` or brute-force cosine; only if FTS proves insufficient (ADR-009) |

### 3.5 Vision and screen understanding

| Feature | Cat. | Approach |
|---|---|---|
| Screenshot capture | **A** | `mss` |
| OCR of screen/documents | **A** | Windows built-in OCR (`Windows.Media.Ocr` via WinRT) — free, fast; RapidOCR (ONNX) fallback |
| Image/screen understanding (describe, answer questions) | **B** | Small VLM (≈ 2–4 B, e.g. Gemma/Qwen-VL/Moondream class) via Ollama: expected 15–60 s per image on CPU |
| Real-time screen agent (continuous) | **D** | Too slow on this hardware |

### 3.6 Image generation and processing

| Feature | Cat. | Approach |
|---|---|---|
| Convert, resize, crop, enhance (classic) | **A** | Pillow |
| Background removal | **A** | rembg-style U²-Net / ISNet ONNX model (~40–170 MB), 2–10 s/image |
| Upscaling (2×) | **B** | Small Real-ESRGAN ONNX/NCNN models; slow on CPU (10–60 s) |
| Text-to-image | **B (experimental)** | Distilled SD-class models (LCM / Turbo, 512 px, 1–4 steps) via OpenVINO on CPU/iGPU: expected 20–120 s per image; SDXL-size models: several minutes and ~7–10 GB RAM → effectively **D** while user works |
| ComfyUI integration | **B/C** | Supported as an *optional external* backend if the user installs it; not bundled |
| FLUX-class / modern large image models | **D** | RAM and compute exceed the machine |

### 3.7 Audio

| Feature | Cat. | Approach |
|---|---|---|
| Transcription of files | **A** | faster-whisper in a worker process, 30 s windows cut at pauses, checkpointed. **Measured:** 16.5× real time (base.en), 4.3× (small) — §0.6 |
| Summarisation of audio | **A** | Transcribe → LLM summarise |
| Conversion, trimming, normalising | **A** | FFmpeg |
| Speech synthesis to file | **A** | Piper |
| Sound effects / music generation | **D** (listed as experimental research only) | MusicGen-small-class models run far slower than real time on this CPU and most weights are non-commercial |

### 3.8 Video

| Feature | Cat. | Approach |
|---|---|---|
| Convert, trim, extract audio, thumbnails, merge | **A** | FFmpeg subprocess |
| Subtitle generation (SRT/VTT) | **A** | FFmpeg → faster-whisper → SRT |
| Video summarisation | **B** | Transcript summary (A) + sampled keyframes through VLM (slow) |
| Image-to-video, text-to-video | **D** | Requires high-VRAM GPUs; not offered locally. May be documented as an optional external service (C) only |

## 4. Summary matrix

| Domain | Category |
|---|---|
| Text intelligence | A (3–4 B), B (7–8 B / complex planning) |
| Image understanding | B |
| Image generation | B-experimental (small distilled models), D (large models) |
| Image processing | A |
| Audio processing | A |
| Audio generation (speech) | A |
| Audio generation (music/sfx) | D |
| Video processing | A |
| Video generation | D |

## 5. Rules derived from this assessment

1. Default model profile = **"Balanced"**: one 3–4 B Q4 chat model. "Quality" profile (7–8 B) is opt-in with an on-screen speed warning.
2. Never download two models concurrently; show size, RAM need and license before every download (FR-BRN-010).
3. All CPU-heavy inference runs with a configurable thread cap (default: 4 of 6 cores) and at *below-normal* process priority so the laptop remains usable (NFR-PERF-006).
4. Features in category D are shown in the UI as **"Not supported on this hardware"**, never as hidden or broken buttons.
5. Re-run this assessment after Phase 3 benchmarks and record measured numbers here.

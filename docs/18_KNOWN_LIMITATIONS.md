# 18 — Known Limitations

Limitations known at Phase 0. Runtime bugs go to `KNOWN_ISSUES.md`; this file covers structural constraints.

## 1. Hardware-imposed

| ID | Limitation | Impact | Mitigation / option |
|---|---|---|---|
| LIM-01 | No dedicated GPU; 2 performance cores | LLM answers are slower than cloud assistants; 7–8 B models ~2–5 tok/s (estimate) | Balanced 3–4 B default; Quality profile opt-in; benchmark in Ph3 |
| LIM-02 | 16 GB shared RAM, ~3.8 GB free at audit | Only one heavy model at a time; heavy features compete with the user's browser | Resource guard, unload on idle, RAM-based deferral |
| LIM-03 | Small local models make reasoning/tool-selection mistakes | Multi-step automation may need retries or clarification | Explicit plans, verification, confirmations; scripted tests separate logic from model quality |
| LIM-04 | Image generation on CPU/iGPU is slow and low-resolution | Text-to-image is experimental (minutes, 512 px) | Optional ComfyUI/external hardware (category C) |
| LIM-05 | Video generation, music generation not feasible | Category D | Shown as unsupported |
| LIM-06 | VLM image understanding 15–60 s per image (estimate) | Not real-time | OCR first; VLM on demand |
| LIM-07 | iGPU/NPU acceleration unproven for our stack | May provide no speed-up | Benchmarked as experimental (OpenVINO, Ollama `OLLAMA_IGPU_ENABLE`/Vulkan) |
| LIM-08 | Battery operation reduces performance | Slower inference, heavy tasks deferred | Battery policy |

## 2. Platform and software

| ID | Limitation | Notes |
|---|---|---|
| LIM-09 | System Python 3.15 unsupported by onnxruntime/openvino wheels | Project uses Python 3.13 via uv |
| LIM-10 | Windows 11 Home: no Group Policy/Sandbox | Policies implemented in JARVIS itself |
| LIM-11 | UI Automation does not work on every app (custom-drawn, games, some Electron apps, elevated windows) | UIPI blocks a normal-user process from automating elevated windows |
| LIM-12 | Windows OCR language packs | Only installed OCR languages are available |
| LIM-13 | Websites change and may block automation (captchas, bot detection) | JARVIS does not bypass CAPTCHAs/bot detection; hands control to user |
| LIM-14 | Free web search without API keys relies on HTML result pages | Can break or be rate-limited; parser isolated for maintenance |
| LIM-15 | Ollama model availability and names change over time | Catalog verified at Phase 3 and editable |
| LIM-20 | The Ollama tray app's own *Model location* setting overrides `OLLAMA_MODELS`, and its settings API rejects other programs | JARVIS cannot change where the Ollama app stores models. The owner sets it once in Ollama's Settings (done: `M:\JARVIS-models`) |
| LIM-21 | Ollama drops the integrated GPU by default ("dropping integrated GPU"); all inference runs on the CPU | `OLLAMA_IGPU_ENABLE` is offered as an experimental setting for a JARVIS-managed server; see the benchmark notes in docs/06 |
| LIM-22 | When the Ollama app (external server) is running, JARVIS cannot enforce one-model-at-a-time at the server level | The ModelManager unloads other large models before loading a profile's model (resource guard) |

## 3. Licensing

| ID | Limitation |
|---|---|
| LIM-16 | openWakeWord pretrained models are CC BY-NC-SA 4.0 — fine for personal use; not for commercial distribution |
| LIM-17 | Piper is GPL-3.0 — kept as a separate executable; redistribution of a bundled build must comply with GPL for that component |
| LIM-18 | Some model families (Llama, Gemma) have custom licenses with use restrictions — recorded per model |
| LIM-19 | "JARVIS" name/icon may conflict with trademarks if distributed publicly — personal use only unless renamed |

## 4. Deliberate exclusions (safety)
- JARVIS never enters passwords, payment or banking details, never completes purchases, never bypasses CAPTCHAs, never sends messages/submits forms without confirmation.
- No arbitrary shell execution by the model.
- No permanent administrator mode.
| LIM-23 | Small local models are unreliable at multi-step tool use (observed with qwen3:4b-instruct: it created folders it did not need, and stopped after listing instead of moving) | JARVIS offers few, relevant tools per request (router) and high-level tools for common jobs (`fs.organize`). Every step still needs approval where policy says so, so a confused model wastes time but cannot do harm unapproved |
| LIM-24 | A tool turn takes 20–60 s on this laptop (a prompt with tool definitions of ~1 700–2 500 tokens is read at ~50 tokens/s when not cached; generation runs at ~6–13 tokens/s with a longer context) | Measured in docs/06 §0.2. Plain chat stays fast (no tools offered) |
| LIM-25 | UI Automation (observed): pywinauto takes ~2.5 s to import (done lazily); window titles can reveal what the user is working on (kept local, marked untrusted); apps running as administrator cannot be controlled (UIPI); `uia.click` moves the real mouse only for controls without the Invoke pattern | — |
| LIM-26 | Key-less web search depends on search-engine result pages: DuckDuckGo's HTML page answered automated Chrome with a bot check, and Bing sometimes returns unrelated pages for wordy queries (seen: "latest PySide6 release notes" → Google Translate pages) | Bing is the default; bot checks are reported, never bypassed; unrelated results trigger one retry with key terms, then "only unrelated pages". Parsers are versioned and tested on saved real pages, and a layout change means "search unavailable", not wrong results |
| LIM-27 | The JARVIS browser profile starts logged out of every site, and JARVIS never types passwords, so sites that need a login can only be used after the user logs in themselves in the JARVIS window | By design (docs/12) |
| LIM-28 | The 4B model often answers from search snippets instead of opening a page (seen in SC-06) | The answer cites its source; asking "open it and read the release notes" makes it open the page |
| LIM-29 | Memory search is keyword-based (FTS5). It misses paraphrases with no shared word (synthetic self-test: "what computer do I have" does not find "My laptop is a Lenovo 83UR"; 17 of 20 found, recall@5 0.85) | ADR-009: an evaluation on ≥ 50 of the owner's real queries (`scripts/eval_memory_search.py`) decides whether a local embedding model is worth adding. Until then, use a word the memory contains, or pin important memories |
| LIM-30 | Scanned PDFs (no text layer) and images are not indexed | Reported as "skipped: no text layer"; OCR arrives with Vision (Phase 10) |
| LIM-31 | The 4B model suggests memories only when the router sees memory talk or self-description ("I prefer…", "my name is…"); it can also skip the suggestion | Say "remember that …" to save directly, or add it on the Memory page |
| LIM-32 | The "Hey Jarvis" model was tested on synthetic speech only; its false-accept rate in a real room (TV, conversation) is not measured yet. It is licensed CC BY-NC-SA 4.0 (personal, non-commercial use) | Off by default; threshold adjustable (`voice.wake_threshold`); owner check M9-05 (30 min idle) |
| LIM-33 | Tamil recognition accuracy is not measured: no Tamil test speech exists in the project (the Windows voices used for fixtures are English), and Whisper small is noticeably weaker in Tamil than in English. Tamil speech output needs the Windows Tamil voice, which the user installs | Owner check M9-06; a larger model can be evaluated later if small is not good enough |
| LIM-34 | Barge-in with laptop speakers can trigger on JARVIS's own voice (no echo cancellation) | Off by default; use headphones |
| LIM-35 | Answers are read aloud only after the whole answer is ready (not while it streams), so long answers wait before speaking | Short answers 5–6 s end to end (S6 met); streaming speech can be added with the orchestration work |
| LIM-36 | The local vision model takes about 35–50 s to look at a new image on this CPU (follow-up questions on the same image: a few seconds) | OCR answers text questions in milliseconds; the model is used only when the question needs understanding or the screen has little text |
| LIM-37 | Windows OCR on this laptop reads English only; Windows has no Tamil OCR engine | Tamil on screen can be described by the vision model (quality not measured) |
| LIM-38 | Exclusions match window titles and process names: a banking site in an ordinary browser tab is only excluded if its window title matches the list | Add your bank's name to `vision.excluded_titles`; captures are always asked and visibly indicated |
| LIM-39 | A window capture records the screen pixels of that window's area, so anything covering it is captured too; the region selector works on one screen at a time | JARVIS hides its own windows while capturing |
| LIM-40 | The local 4B model writes reliable fixes only for small, local bugs (live: a one-line bug fixed in 27 s, 1 round). Larger refactors and multi-file features are unreliable, and unified diffs written by the model often have wrong line numbers | JARVIS asks for find/replace edits and builds the diff itself; every patch is reviewed, backed up and revertible; the fix loop stops after 3 rounds; a coder model (Qwen2.5 Coder 7B, 4.7 GB) can be assigned to `dev.model_profile = "quality"` later |
| LIM-41 | Projects without a `.venv` or `pyproject.toml` run with a Python found on PATH (outside JARVIS's environment), which may lack their dependencies | Create the project's environment with `uv_venv` / `uv_sync` (asked) |
| LIM-42 | Merge conflicts and diverged branches are reported, never resolved; pull is fast-forward only | Resolve in your editor or terminal |
| LIM-43 | Secret files (`.env`, keys) are refused outright; asking per file to let JARVIS read one is not built | Paste the needed (non-secret) values into chat yourself |
| LIM-44 | Background-removal quality is measured on synthetic product photos only (IoU ≥ 0.989); hair, glass, low contrast and busy scenes are harder | Check results in the before/after view; owner check M12-03 with real photos |
| LIM-45 | No AI upscaling: "Enlarge" is classic resizing with sharpening and does not add detail | Deferred until an official ONNX release of a suitable model exists |
| LIM-46 | No local text-to-image (owner skipped the experiment); no video generation at all on this hardware | A self-installed ComfyUI can be used; JARVIS says so honestly (SC-20) |
| LIM-47 | Speech in files is recognised with the same small local Whisper models as live voice: clear speech works well (3.3 % word errors on synthetic speech), but music, crosstalk, heavy accents and Tamil are less accurate, and speakers are not told apart | The transcript says it may contain mistakes; subtitles can be edited in any text editor |
| LIM-48 | Summaries of recordings use the local 4B chat model (map-reduce over transcript parts): about 30 s for a short memo and roughly 1 minute per 10 minutes of speech; quality is that of a small model | The transcript is always saved next to the summary |
| LIM-49 | No video or music generation: text-to-video, image-to-video and music models need large dedicated GPUs (and music models are mostly non-commercial) | JARVIS says so plainly (FR-MED-008) |
| LIM-50 | Joining files re-encodes everything (fitted to the first video's size); audio-only and video files, or videos with and without sound, cannot be mixed in one join | Convert first, then join |
| LIM-51 | Requests are routed by keywords (95.6 % on the fixed set): unusual wording can reach the main assistant instead of a specialist, or produce a plan where one turn would do. The model router (78 % with qwen3:4b, 1.8 s per request) is optional | Plans never run without your Run; specialists only narrow tools |
| LIM-52 | A plan is fixed once written: if a step's result shows a better way, JARVIS does not change the plan by itself | Cancel and ask again with what you learned |
| LIM-53 | Steps run one after another (one model at a time on this laptop) | — |
| LIM-54 | Battery and memory are re-checked at most every 30 s while a task waits (a finishing task wakes it at once) | Start anyway |
| LIM-55 | Only tasks with their own checkpoint (indexing, model downloads, media transcription) resume after a restart; others must be started again | — |
| LIM-56 | Injection *detection* is heuristic (34 of 36 corpus cases flagged); safety does not depend on it: every change after untrusted content is asked with its source | Read the approval card |
| LIM-57 | Emergency stop turns voice off (microphone closed) and revokes this session's permissions; after Resume, turn voice on again if wanted | — |
| LIM-58 | Starting JARVIS takes about 3.5 s in the installed version (7.5 s the first time, while antivirus checks the new files; 4.3 s from source), slightly above the 3 s target | Start JARVIS with Windows and keep it in the tray |
| LIM-59 | With little free memory the Balanced model is unloaded to make room for the small title model; the next answer then waits ~10 s while it loads again | Close other large apps; the first word is 0.1 s when the model stays loaded |
| LIM-60 | Under a burst of background work (several tasks finishing every second) the window can pause for up to ~0.2 s; normal use stays under 30 ms | — |
| LIM-61 | The Tasks page shows the newest 300 finished tasks; older ones stay in the database | — |
| LIM-62 | The installer is not code-signed; Windows SmartScreen may warn the first time | Check the SHA-256 checksum, then More info → Run anyway |
| LIM-63 | Models, Ollama and FFmpeg are not inside the installer (size and licences); JARVIS installs each when you ask, showing size and licence | — |
| LIM-64 | JARVIS does not run while Windows Smart App Control is on: its programs are not code-signed (a trusted certificate costs money) | Turn Smart App Control off (Windows Security → App & browser control); on many Windows 11 versions this cannot be undone without resetting Windows |

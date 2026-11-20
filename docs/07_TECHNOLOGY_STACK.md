# 07 — Technology Stack

Selection rule: prefer the simplest free, maintained, Windows-native option that meets the requirements on the audited hardware. Versions shown are the latest observed on PyPI on 2026-11-18; exact pins live in `uv.lock` (single source of truth). **Licenses must be re-checked when a dependency is added** (Phase 16 runs an automated license report).

## 1. Selected stack

| Layer | Selection | Purpose | License | Install | HW need | Phase |
|---|---|---|---|---|---|---|
| Language/runtime | **Python 3.13 x64** | Whole application | PSF | `uv python install 3.13` | — | 1 |
| Env/dependency manager | **uv** | Python version pinning, venv, lockfile | MIT / Apache-2.0 | `winget install astral-sh.uv` | — | 1 |
| Desktop UI | **PySide6 6.12** (Qt 6) | Windows, tray, widgets, Markdown, notifications | LGPL-3.0 (dynamic linking) | uv | ~150 MB disk | 2 |
| Settings/data models | **pydantic 2** | Validation of settings, tool I/O, contracts | MIT | uv | — | 1 |
| Config files | `tomllib` (stdlib) + **tomli-w** | Read/write TOML | PSF / MIT | uv | — | 1 |
| Database | **SQLite 3.53 (stdlib) + FTS5**, **aiosqlite** | Persistence and full-text search | Public domain / MIT | stdlib / uv | — | 1 |
| HTTP client | **httpx** | Ollama API, downloads | BSD-3 | uv | — | 3 |
| Local LLM runtime | **Ollama** for Windows | Model download, quantised inference, tool calling, embeddings, VLMs | MIT (models have own licenses) | `winget install Ollama.Ollama` (user approved) | 2–5 GB RAM per model | 3 |
| System info / processes | **psutil** | CPU/RAM/disk/process | BSD-3 | uv | — | 1/6 |
| Win32 APIs | **pywin32** | Hotkey, recycle bin (SHFileOperation), Start menu, credential, ShellExecute runas | PSF | uv | — | 2/6 |
| Windows UI Automation | **pywinauto** (UIA backend) + **comtypes** | Control other apps | BSD-3 / MIT | uv | — | 6 |
| Secrets | **keyring** | Windows Credential Manager | MIT | uv | — | 5 |
| Browser automation | **Playwright for Python** with `msedge` channel | Web navigation, extraction, forms | Apache-2.0 | uv + `playwright install msedge` not needed (Edge preinstalled); driver only | ~300 MB RAM per browser | 7 |
| Screenshot | **mss** | Fast screen capture | MIT | uv | — | 10 |
| OCR | **Windows.Media.Ocr** via **winrt** projections (`winrt-Windows.Media.Ocr` etc.) | Built-in, offline OCR | MIT (bindings); OS component | uv | — | 10 |
| OCR fallback | RapidOCR (ONNX) — only if Windows OCR is insufficient | — | Apache-2.0 | uv | ~100 MB | 10 |
| STT | **faster-whisper** (CTranslate2) `base.en`/`small` int8 | Speech recognition, transcription | MIT (models MIT) | uv + model download | 0.3–1 GB RAM | 9 |
| VAD | Silero VAD (bundled in faster-whisper, ONNX) | Speech end detection | MIT | — | small | 9 |
| Wake word | **openWakeWord** ("hey jarvis" pretrained) + onnxruntime | Hands-free activation | Code Apache-2.0; **pretrained models CC BY-NC-SA 4.0 (personal use OK, non-commercial)** | uv | ~1 core-% | 9 |
| Audio I/O | **sounddevice** (PortAudio) + numpy | Mic capture, playback | MIT | uv | — | 9 |
| TTS | **Piper** (executable/`piper-tts`) run as **separate subprocess** | Natural offline speech | **GPL-3.0** (kept as a separate process); voices have individual licenses | download | ~100 MB | 9 |
| TTS fallback | Windows SAPI (via comtypes) | Zero-download speech | OS component | — | — | 9 |
| Image processing | **Pillow** | Conversion, resize, enhance | MIT-CMU | uv | — | 12 |
| Background removal | ONNX segmentation model (U²-Net/ISNet class) on **onnxruntime** | Cut-outs | Model license checked per model (e.g. Apache-2.0) | download | ~200 MB RAM | 12 |
| Experimental image gen / NPU path | **OpenVINO (+ openvino-genai)** | Distilled SD on CPU/iGPU/NPU; optional NPU LLM test | Apache-2.0 | uv (optional group) | 4–6 GB RAM | 12 (exp.) |
| Media | **FFmpeg** (gyan.dev essentials build) via subprocess | Video/audio processing | LGPL/GPL (separate executable) | `winget install Gyan.FFmpeg` | — | 13 |
| PDF text | **pypdf** | Attachments, document indexing | BSD-3 | uv | — | 4/8 |
| DOCX text | **python-docx** | Document indexing | MIT | uv | — | 8 |
| Orchestration | **Custom lightweight orchestrator** (no framework) | Routing, plans, agent loops | — | — | — | 14 |
| Testing | **pytest**, **pytest-asyncio**, **pytest-qt**, **pytest-cov**, **ruff** | Tests, lint, format | MIT | uv (dev group) | — | 1 |
| Packaging | **PyInstaller 6.22.3** (one-folder) + `pyinstaller-hooks-contrib` 2026.9, `altgraph`, `pefile`, `setuptools` (dev-only) + **Inno Setup 6.7.3** | Executables + per-user installer | GPL-2.0+ with bootloader exception (built app not affected) / hooks GPL-2.0 or Apache-2.0 / MIT / MIT / MIT / Inno Setup licence (free, commercial use allowed) | uv dev group / winget `--scope user` (owner-approved, Phase 18) | — | 18 |
| VCS | Git 2.56 (installed) | Source control; dev agent | GPL-2.0 (external) | present | — | 1/11 |

### Optional (disabled by default, never required)
| Item | Purpose | Note |
|---|---|---|
| ComfyUI (user-installed) | External image-generation backend over localhost | Only detected/connected; not bundled |
| GitHub REST API with user PAT | Repo/PR/issue operations | Free GitHub account; token in Credential Manager |
| sqlite-vec | Vector search for semantic memory | Only if ADR-009 gate passes |
| Online LLM providers | Frontier reasoning | Interface only; must never be required |

### 1.1 Installed so far (Phase 1, 2026-11-18)
| Package | Version | License | Why |
|---|---|---|---|
| pydantic | 2.14.3 | MIT | Settings and contract validation |
| tomli-w | 1.2.0 | MIT | Writing `settings.toml` |
| aiosqlite | 0.22.1 | MIT | Async SQLite connection on its own thread |
| psutil | 7.2.2 | BSD-3 | Process-tree kill, system info |
| pywin32 | 312 | PSF | Job Objects, named mutex/pipe, WMI audit |
| pytest / pytest-asyncio / pytest-cov | 9.2.0 / 1.5.0 / 7.1.0 | MIT | Tests (dev group) |
| ruff | 0.17.5 | MIT | Lint + format (dev group) |

| PySide6-Essentials | 6.12.0 | LGPL-3.0 | Qt Widgets/GUI/SVG (Phase 2). The full `pyside6` meta-package (+ Addons, WebEngine, ~650 MB) is deliberately **not** used; Essentials is ~209 MB |
| pytest-qt | 4.5.0 | MIT | Qt widget tests (dev group, Phase 2) |
| httpx | 0.28.1 | BSD-3 | Loopback HTTP client for the Ollama API (Phase 3) |
| Ollama (external) | 0.40.16 | MIT | Local model server, installed with winget (Phase 3, owner-approved); ~3.2 GB including GPU runtime libraries |

Previously: `pytest-qt` was deferred to Phase 2: its plugin requires a Qt binding at import time and PySide6 is not installed until then. Tool: uv 0.13.9 (MIT/Apache-2.0); interpreter CPython 3.13.18 (PSF) stored in `.uv/python` (ADR-019).

### 1.2 Installed in Phase 9 (voice, owner-approved 2026-11-19)
| Package / file | Version | Licence | Why |
|---|---|---|---|
| faster-whisper | 1.2.1 | MIT | Speech recognition (in its own worker process) |
| ctranslate2 | 4.9.0 | MIT | Whisper inference engine |
| onnxruntime | 1.32.0 | MIT | Silero VAD, wake-word models, Piper |
| av (PyAV) | 19.0.2 | BSD-3 (bundles FFmpeg, LGPL) | faster-whisper dependency (JARVIS passes raw PCM) |
| tokenizers / huggingface-hub | 0.23.3 / 2.4.0 | Apache-2.0 | faster-whisper dependencies (models are downloaded by JARVIS, not by the hub) |
| sounddevice | 0.5.6 | MIT (PortAudio MIT) | Microphone and speaker |
| numpy | 2.5.5 | BSD-3 | Audio buffers |
| piper-tts | 1.8.0 | **GPL-3.0** | Speech output, **only run as a separate process** (`python -m piper`) |
| winrt-runtime + Windows.Media.SpeechSynthesis bindings | 4.2.0 / 10.0.28000 | MIT | Windows voices including the newer ones (Tamil *Microsoft Valluvar*) |
| Whisper base.en / small (Systran CTranslate2 conversions) | pinned revisions | MIT | English (148 MB) / Tamil and other languages (486 MB) |
| Piper voice en_GB-northern_english_male-medium | pinned revision | CC BY-SA 4.0 (OpenSLR 83) | JARVIS's English voice (63 MB) |
| openWakeWord melspectrogram / embedding models | v0.5.1 | Apache-2.0 | Wake-word features |
| openWakeWord hey_jarvis_v0.1 | v0.5.1 | **CC BY-NC-SA 4.0** | "Hey Jarvis" (personal, non-commercial use only; off by default) |

The `openwakeword` package itself is **not** installed: it pulls scipy and scikit-learn (~45 MB) for training utilities. JARVIS runs its three ONNX models directly (ADR-031). All model files are listed with pinned URLs, sizes and SHA-256 in `config/voice_assets.toml`.

### 1.3 Installed in Phase 10 (vision, owner-approved 2026-11-19)
| Package / model | Version | Licence | Why |
|---|---|---|---|
| mss | 10.2.0 | MIT | Screen capture (physical pixels, all monitors) |
| Pillow | 13.0.0 | MIT-CMU | Images: crop, blur, resize, PNG |
| winrt Windows.Media.Ocr / Graphics.Imaging / Globalization | 10.0.28000 | MIT | Windows' built-in OCR (no model download) — **ADR-016 verified on Python 3.13; RapidOCR not needed** |
| qwen3-vl:2b-instruct (Ollama) | 1.93 GB | Apache-2.0 | Vision profile: describing images and screens (replaced the thinking variant, ADR-033) |

### 1.4 Installed in Phase 12 (image tools, owner-approved 2026-11-19)
| Package / model | Version | Licence | Why |
|---|---|---|---|
| (no new Python packages) | — | — | Pillow, numpy and onnxruntime were already installed |
| ISNet general-use (DIS) ONNX, from the rembg project's v0.0.0 release | 178.6 MB, SHA-256 pinned in `config/image_assets.toml` | Apache-2.0 | Background removal |
| *Not installed:* OpenVINO 2026.4 + openvino-genai, LCM-Dreamshaper-v7 int8 | ~90 MB + 2.3 GB | Apache-2.0; model card MIT (Dreamshaper base: CreativeML OpenRAIL-M) | Experimental text-to-image, skipped by the owner |
| *Not installed:* Real-ESRGAN ONNX | — | BSD-3 (original) | No official ONNX release; deferred |

## 2. Alternatives considered

| Need | Chosen | Alternatives | Why not chosen |
|---|---|---|---|
| UI | PySide6 | Electron/Tauri + web frontend; Tkinter; Flet | Web stacks add Node/Rust toolchains and a second process; Tkinter lacks polish, tray and rich text; Flet adds a Flutter runtime. PySide6 gives native tray, hotkey integration and a mature widget/QSS system in one language. |
| LLM runtime | Ollama | llama.cpp server, LM Studio, OpenVINO GenAI, llama-cpp-python | LM Studio is not open source; llama-cpp-python has no Windows wheels (source build); raw llama.cpp lacks model management. OpenVINO GenAI is kept as an **experimental NPU/iGPU path** behind the same provider interface (ADR-006). |
| Orchestration | Custom | LangGraph, CrewAI, AutoGen | Small local models need tight, explicit control and simple loops; frameworks add large dependency trees and abstractions that hide the permission boundary. Custom code is ~1–2 k lines and fully testable (ADR-007). |
| API layer | none (in-process) | FastAPI | Single process, single user; no external client needs an API. Revisit only if a browser extension or mobile client is approved (ADR-005). |
| DB | SQLite | PostgreSQL, Chroma, LanceDB | Server DBs violate simplicity; vector DBs unjustified until FTS is shown insufficient (ADR-009). |
| Async/Qt glue | Dedicated core thread with asyncio + Qt signals | qasync, QtAsyncio | qasync/QtAsyncio merge loops into the GUI thread, where a slow coroutine step freezes the UI; a separate core thread isolates UI (ADR-002). |
| STT | faster-whisper | whisper.cpp, Vosk, Windows Speech | whisper.cpp needs native build; Vosk accuracy lower; Windows dictation not scriptable offline. |
| TTS | Piper | Kokoro (Apache-2.0, ~300 MB), Coqui XTTS (non-commercial, heavy), SAPI | Piper is fastest on CPU with good quality; Kokoro evaluated in Phase 9 as a higher-quality option; SAPI kept as fallback. |
| Input automation | pywinauto (UIA + its keyboard/mouse) | PyAutoGUI | Coordinate clicking is brittle; UIA addresses controls semantically. PyAutoGUI may be added only for apps without UIA support (ADR-010). |
| Global hotkey | Win32 `RegisterHotKey` | `keyboard` library | `keyboard` installs a low-level global hook (privacy-sensitive, sometimes needs admin); RegisterHotKey is the OS-sanctioned API. |
| Python manager | uv | pip + venv, Poetry, conda | uv installs Python 3.13 without touching the system 3.15, produces a lockfile and is fast; plain `pip` remains a documented fallback. |
| Packaging | PyInstaller | Nuitka, Briefcase | PyInstaller has the best PySide6 support; Nuitka evaluated if startup time is poor. |

## 3. Models (verified 2026-11-19, Phase 3)

The curated, versioned list lives in `config/model_catalog.toml` (single source of truth). Sizes and licenses are taken directly from the Ollama registry manifests and their license layers. RAM figures are estimates until a model is benchmarked on this laptop.

| Profile | Catalog models (download size, license) |
|---|---|
| Fast | **qwen3:1.7b** (1.36 GB, Apache-2.0) · gemma3:1b (0.81 GB, Gemma Terms) |
| Balanced | **qwen3:4b** (2.50 GB, Apache-2.0) · phi4-mini:3.8b (2.49 GB, MIT) · granite4:micro (2.10 GB, Apache-2.0) · llama3.2:3b (2.02 GB, Llama 3.2 Community License) · qwen3.5:4b (3.32 GB, Apache-2.0, also vision) |
| Quality | qwen3:8b (5.23 GB, Apache-2.0) · qwen2.5-coder:7b (4.68 GB, Apache-2.0) |
| Vision | **qwen3-vl:2b-instruct** (1.93 GB, Apache-2.0; Phase 10) · gemma3:4b (3.35 GB, Gemma Terms) |
| Embedding | nomic-embed-text (0.27 GB, Apache-2.0) |

Bold = installed in Phase 3 with the owner's approval. Deliberately excluded: `qwen2.5-coder:3b` (Qwen **Research** license, non-commercial).

Qwen3 models support a "thinking" mode. JARVIS sends `think: false` only to models that report the `thinking` capability, because reasoning traces multiply response time on this CPU.

## 4. Integration strategy

- Python dependencies are grouped in `pyproject.toml`: core (always), `voice`, `browser`, `vision`, `media`, `imagegen` (experimental), `dev`. A feature whose group is not installed shows *"Not installed — install from Model/Feature Manager"* rather than failing.
- External executables (Ollama, FFmpeg, Piper, Git) are located by `jarvis.core.externals`, which checks settings path → PATH → known install locations, records version and capabilities, and is the single place that resolves them.
- Every external process is launched through `jarvis.core.procs` (Job Object–based process supervision so children die with JARVIS).

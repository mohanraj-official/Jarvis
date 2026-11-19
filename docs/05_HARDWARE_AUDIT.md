# 05 — Hardware and Software Audit

| Field | Value |
|---|---|
| Audit date | 2026-11-18 |
| Method | Read-only PowerShell/WMI/CIM queries, `Get-PnpDevice`, `python -c`, PyPI JSON metadata lookups (package names only) |
| Performed by | Phase 0 audit (no software installed, no settings changed) |
| Re-audit trigger | Any hardware change, OS feature update, or before Phase 3 / Phase 12 model selection |

## 1. Machine

| Item | Finding | Notes |
|---|---|---|
| Manufacturer / model | Lenovo 83UR | Laptop, battery powered (44% at audit, power plan *Balanced*) |
| OS | Windows 11 Home Single Language, 10.0.26300 (build 26300), 64-bit | Home edition: no Group Policy editor, no Hyper-V Manager, no Windows Sandbox |
| Display | 1920×1200 @ 60 Hz, 120 DPI (125 % scaling) | UI must be DPI-aware and tested at 125 % |
| User privileges | Current process **not** elevated | Matches requirement: JARVIS runs as a normal user |

## 2. Processor

| Item | Finding |
|---|---|
| Model | Intel Core Ultra 5 322 (Panther Lake, Intel 18A) |
| Cores / threads | 6 cores / 6 threads — **2 Performance + 4 Low-Power-Efficiency cores**, no Hyper-Threading |
| Clock | WMI reports base 2.5 GHz (current 1.9 GHz). Public sources disagree on boost (3.3–4.4 GHz) |
| Cache | L2 10 MB, L3 12 MB |
| Power | ~25 W base, up to ~55 W turbo (public spec sheets) |

**Implication:** This is an efficiency-oriented mobile CPU. Only two cores are high-performance. Sustained LLM inference will be noticeably slower than on a 6P/8P desktop part and will heat and drain the battery. Model sizes must be small and inference must be bounded by thread limits so the laptop stays usable.

## 3. Memory

| Item | Finding |
|---|---|
| Installed RAM | 16 GB (single SODIMM/package, DDR5-5600 class, 15.61 GB visible) |
| Available at audit | ~3.8 GB (Chrome, Claude desktop and system services running; *Memory Compression* at 1.26 GB indicates existing memory pressure) |
| Virtual memory total | 20.5 GB (≈ 4.9 GB pagefile) |
| GPU memory | **Shared** with system RAM (no dedicated VRAM) |

**Implication:** Realistic working budget for JARVIS + AI models is **6–8 GB** when the user's normal apps are open, up to ~10 GB with apps closed. Only one large model may be resident at a time.

## 4. Graphics and AI accelerators

| Device | Finding | Usability for JARVIS |
|---|---|---|
| GPU | Intel Graphics (Xe3, ~2–4 Xe cores per public sources), driver 32.0.101.8860 | **Integrated, weak.** WMI's 2 GB "AdapterRAM" is a capped reporting value, not dedicated VRAM. No CUDA. Vulkan/OpenVINO possible but must be benchmarked; Ollama disables iGPUs by default because weak iGPUs can be slower than CPU |
| NPU | Intel NPU present (`ComputeAccelerator`, status OK); public spec ~46–50 INT8 TOPS | Usable only through OpenVINO (or DirectML/WinML). Not used by Ollama. Treated as an **experimental** acceleration path to benchmark in Phase 3/9/10 |
| Dedicated GPU | **None** | All plans assume CPU-first inference |

## 5. Storage

| Volume | Size | Free | Use |
|---|---|---|---|
| C: (NTFS, OS) | 230.4 GB | 106.2 GB | OS, user profile |
| D: (NTFS) | 146.5 GB | 142.9 GB | User installs software here (`D:\INSTALLED\…`) |
| M: (NTFS) | 97.7 GB | 97.6 GB | **Project workspace** — models and data stored here |
| Physical | UMIS 512 GB NVMe SSD | — | All volumes are partitions of one NVMe SSD (fast model loading) |

## 6. Peripherals

| Device | Finding |
|---|---|
| Microphones | Intel Smart Sound digital microphone array; Realtek external mic jack |
| Audio output | Realtek speakers; Realtek headphones |
| Cameras | Integrated camera; Integrated IR camera (Windows Hello) |

## 7. Software environment

| Tool | Status | Version / path | Action |
|---|---|---|---|
| Python | Installed | **3.15.2** (`%LOCALAPPDATA%\Programs\Python\Python315`), only `pip` installed | **Not suitable as the project interpreter** — see §8 |
| `py` launcher | Installed | Lists only 3.15 | — |
| Git | Installed | 2.56.1.windows.1 (`D:\INSTALLED\Git`) | OK |
| VS Code | Installed | `D:\INSTALLED\Microsoft VS Code` | OK |
| winget | Installed | v1.30.310 | Used for free installs (user-approved) |
| Docker Desktop | Client 29.9.3 installed, **engine not running**; WSL **not installed** | — | Not required by JARVIS; must not become a dependency |
| Node.js / npm | Not found | — | Not required (Python-only architecture) |
| Ollama | Not found | — | Install in Phase 3 |
| FFmpeg | Not found | — | Install in Phase 13 |
| uv | Not found | — | Install in Phase 1 (see ADR-004) |
| GitHub CLI (`gh`) | Not found | — | Optional, Phase 11 |
| NVIDIA tools | Not found | — | Not applicable |
| SQLite (Python stdlib) | 3.53.4 with **FTS5 available** | — | Memory full-text search is viable |

## 8. Python version finding (blocking for Phase 1)

PyPI metadata checked on 2026-11-18 for the latest release of each candidate dependency:

| Package | Wheels incl. cp315? | Wheels for cp313 / cp314? |
|---|---|---|
| PySide6 6.12.0 | abi3 (works) | yes |
| onnxruntime 1.32.0 | **no** | yes |
| openvino 2026.4.1 | **no** | yes |
| ctranslate2 4.9.0 (faster-whisper) | yes | yes |
| numpy 2.5.5, Pillow 13.0.0, pydantic-core 2.50.4, pywin32 312 | yes | yes |
| psutil 7.2.2 | abi3 (works) | yes |
| llama-cpp-python 0.3.37 | no Windows wheel at all | no (source build only) |

`onnxruntime` is needed for wake-word, VAD and background removal; `openvino` is needed for the NPU path. **Decision: use Python 3.13 (x64) in a project virtual environment** (ADR-003). Python 3.15 stays installed and untouched.

## 9. Missing prerequisites (to be installed in later phases, each with user approval)

| Prerequisite | Phase | Cost | Approx. disk |
|---|---|---|---|
| uv (Python/venv/lock manager) | 1 | Free (MIT/Apache-2.0) | ~40 MB |
| Python 3.13 x64 (managed by uv) | 1 | Free (PSF) | ~100 MB |
| Ollama for Windows | 3 | Free (MIT) | ~1–2 GB runtime |
| First LLM (≈3–4 B, Q4) | 3 | Free (license per model) | ~2–3 GB |
| faster-whisper model (base/small int8) | 9 | Free (MIT) | 150–500 MB |
| Piper voice | 9 | Free (voice-specific license) | ~60–120 MB |
| Playwright driver (uses installed Microsoft Edge channel) | 7 | Free (Apache-2.0) | ~50 MB |
| FFmpeg | 13 | Free (LGPL/GPL build) | ~150 MB |

## 10. Audit commands (reproducible, read-only)

```powershell
Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version,BuildNumber,FreePhysicalMemory
Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors,L2CacheSize,L3CacheSize
Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion
Get-PnpDevice -PresentOnly | Where-Object FriendlyName -match 'NPU|Graphics'
Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3"
python -I -c "import sqlite3;c=sqlite3.connect(':memory:');c.execute('create virtual table t using fts5(x)');print(sqlite3.sqlite_version)"
```

Phase 1 will turn these into `scripts/audit_environment.py`, which writes a machine-readable `data/environment.json` used by the Model Manager and feasibility checks at runtime.

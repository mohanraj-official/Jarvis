# JARVIS — Personal AI Operating Assistant (Windows, local-first)

JARVIS is a single Windows desktop application that runs a local language model and carries out real, permission-controlled tasks on this laptop: answering questions, managing files and apps, browsing, remembering preferences, speaking and listening, helping with software projects, and processing media. It has no mandatory cost and runs offline after setup.

> **Status: Phase 3 complete. The desktop app runs (`uv run python -m jarvis`) with a working local AI engine: Ollama + qwen3:4b-instruct (Balanced, ~12.7 tokens/s) and qwen3:1.7b (Fast, ~25 tokens/s), managed from the Models page. Chat arrives in Phase 4.** See [PROJECT_STATUS.md](PROJECT_STATUS.md).

## Target machine (audited 2026-11-18)
Intel Core Ultra 5 322 (2P + 4LPE cores) · 16 GB shared RAM · Intel integrated graphics + NPU · no dedicated GPU · Windows 11 Home 26300. Details: [docs/05_HARDWARE_AUDIT.md](docs/05_HARDWARE_AUDIT.md).

## What will and won't work locally
- **Practical:** chat with a 3–4 B model, system/file/app automation, browser automation, memory with full-text search, voice (Whisper + Piper + wake word), OCR, image editing and background removal, audio/video conversion, transcription and subtitles.
- **Reduced:** 7–8 B "Quality" models (slow), image understanding (seconds to a minute per image), complex multi-step agents, experimental small-model image generation.
- **Not supported on this hardware:** video generation, music generation, large image models.
Full analysis: [docs/06_FEASIBILITY_ASSESSMENT.md](docs/06_FEASIBILITY_ASSESSMENT.md).

## Stack
Python 3.13 (uv) · PySide6 · Ollama · SQLite FTS5 · faster-whisper · Piper · openWakeWord · Playwright (Edge) · pywinauto · Windows OCR · FFmpeg · Pillow/ONNX Runtime · pytest · PyInstaller. Rationale and licenses: [docs/07_TECHNOLOGY_STACK.md](docs/07_TECHNOLOGY_STACK.md).

## Repository layout
```
JARVIS/
  README.md  PROJECT_STATUS.md  NEXT_STEP.md  CHANGELOG.md  KNOWN_ISSUES.md  IMPLEMENTATION_CHECKLIST.md
  docs/      01–19 design documents
  prompts/   00 master orchestration + 01–18 phase prompts (prompt NN = phase NN)
  src/       application package jarvis/ (from Phase 1)
  tests/     test suite (from Phase 1)
  config/    version-controlled defaults: permission policy, agents, command templates, model catalog
  scripts/   dev and audit scripts
  assets/    icons, fonts (bundled, licensed)
  data/ logs/ models/   runtime folders (gitignored)
```

## Documentation index
| # | Document |
|---|---|
| 01 | [Project vision](docs/01_PROJECT_VISION.md) |
| 02 | [Product requirements](docs/02_PRODUCT_REQUIREMENTS.md) |
| 03 | [Functional requirements](docs/03_FUNCTIONAL_REQUIREMENTS.md) |
| 04 | [Non-functional requirements](docs/04_NON_FUNCTIONAL_REQUIREMENTS.md) |
| 05 | [Hardware audit](docs/05_HARDWARE_AUDIT.md) |
| 06 | [Feasibility assessment](docs/06_FEASIBILITY_ASSESSMENT.md) |
| 07 | [Technology stack](docs/07_TECHNOLOGY_STACK.md) |
| 08 | [System architecture](docs/08_SYSTEM_ARCHITECTURE.md) |
| 09 | [Module specifications](docs/09_MODULE_SPECIFICATIONS.md) |
| 10 | [Database design](docs/10_DATABASE_DESIGN.md) |
| 11 | [Agent and tool contracts](docs/11_AGENT_AND_TOOL_CONTRACTS.md) |
| 12 | [Permission and security](docs/12_PERMISSION_AND_SECURITY.md) |
| 13 | [UI/UX specification](docs/13_UI_UX_SPECIFICATION.md) |
| 14 | [Task execution design](docs/14_TASK_EXECUTION_DESIGN.md) |
| 15 | [Testing strategy](docs/15_TESTING_STRATEGY.md) |
| 16 | [Installation guide](docs/16_INSTALLATION_GUIDE.md) |
| 17 | [Development roadmap](docs/17_DEVELOPMENT_ROADMAP.md) |
| 18 | [Known limitations](docs/18_KNOWN_LIMITATIONS.md) |
| 19 | [Architecture decisions](docs/19_ARCHITECTURE_DECISIONS.md) |

## Working with this project in Claude
Commands understood by the workflow ([prompts/00_MASTER_ORCHESTRATION.md](prompts/00_MASTER_ORCHESTRATION.md)): `START NEXT MODULE`, `START MODULE <N>`, `TEST CURRENT MODULE`, `REVIEW PROJECT`, `RESUME PROJECT`.

## License
Personal project; third-party licenses are listed in docs/07 and (from Phase 16) in `THIRD_PARTY_LICENSES.md`.

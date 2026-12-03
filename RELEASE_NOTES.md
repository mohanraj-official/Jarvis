# JARVIS 1.0.1 (2026-11-27)

Your personal AI assistant for Windows 11. It runs a language model on your own laptop and does real work for you: answers, files and apps, the web, memory, voice, your screen, code projects, images, audio and video. Every action is checked against your permissions, asked when it changes something, and recorded in an activity log you can verify.

## Download and check
| File | Size | SHA-256 |
|---|---|---|
| `JARVIS-1.0.1-setup.exe` | 168 MB | `0a1e3a9301347aa335240d5c235627a5df2446de01afc146b49872b02a5db9f6` |

Check before running:
```powershell
Get-FileHash .\JARVIS-1.0.1-setup.exe -Algorithm SHA256
```
The installer is **not code-signed** (a certificate costs money). If Windows SmartScreen says *Windows protected your PC*, choose *More info* → *Run anyway*, but only after the checksum matches.

## New in 1.0.1
- A fresh install uses the models you already have in Ollama: no "AI engine: setup needed" until you pick each profile (KI-062).
- Switching between the Fast and Balanced models no longer refuses an answer for "not enough free memory" right after the other model is unloaded (KI-061).
- Web search tries DuckDuckGo when Bing gives only unrelated pages or a bot check, and the other way round (KI-027).
- 8-hour soak test: no memory, handle or thread growth (KI-055).

## Install
- For your Windows user only; **no administrator rights** needed.
- Program: `%LOCALAPPDATA%\Programs\JARVIS` (read-only). Your data: `%LOCALAPPDATA%\JARVIS`.
- Options: desktop shortcut, start with Windows (both off by default).
- Not included: Ollama and the AI models, FFmpeg, voice files. JARVIS shows how to get each, with size and licence, when you need it.
- Upgrading keeps your data (the database is backed up before any change). Uninstalling asks before deleting your data; the default keeps it.

## What's in 1.0
- **Chat** with a local model (Ollama: qwen3:4b-instruct Balanced, qwen3:1.7b Fast): streaming answers, saved and searchable conversations, attachments.
- **Tools with permissions**: files (organise, move, delete to the Recycle Bin, undo), apps and processes, command templates, window automation, installs through Windows UAC, each previewed and asked when it changes something; a hash-chained activity log.
- **Browser**: searches and reads the web in its own Chrome window; never types passwords or card numbers; banks and payments are view-only.
- **Memory**: only what you tell it to remember or accept; view, edit, pin, forget, export.
- **Voice**: push-to-talk or "Hey Jarvis", English and Tamil recognition, spoken answers.
- **Screen**: "what's on my screen?" with Windows OCR and a local vision model; password managers are never captured.
- **Code**: projects you register; reviewed patches with backups, tests, templates, git (push asked every time).
- **Images and media**: convert, resize, enhance, remove backgrounds; audio/video conversion, transcription, subtitles, summaries.
- **Agents and plans**: requests go to specialist agents with only their own tools; multi-step work is shown as a plan you run.
- **Background tasks** that wait for battery and memory, resume after a crash where possible, and notify you.
- **Security**: everything read from outside is treated as untrusted; emergency stop `Ctrl+Alt+Shift+J`; no telemetry.

## Measured on the reference laptop (Core Ultra 5, 16 GB, no GPU)
Start to a usable window 3.5 s (first launch after install ~7.5 s while antivirus scans the new files) · idle 239 MB, 0.01 % CPU · first word of an answer 0.1 s with the model loaded · stop an answer 3 ms · hotkey to the floating window 30–48 ms.

## Known issues
See [KNOWN_ISSUES.md](KNOWN_ISSUES.md). Most relevant:
- Start-up is 3.5 s against a 3 s target (KI-052).
- Not code-signed (KI-057). **With Windows Smart App Control on, JARVIS cannot run at all** ("An Application Control policy has blocked this file"); it has to be turned off first (KI-060, docs/16 §7).
- Web search reads Bing's or DuckDuckGo's ordinary result pages. If one gives unrelated pages or a bot check, JARVIS tries the other; if both fail it says so instead of using them (KI-027).
- A small local model makes mistakes: every change is shown to you first (KI-037).

## Licences
JARVIS bundles third-party software under its own licences, listed in `THIRD_PARTY_LICENSES.md` and under **About JARVIS**. GPL-3.0 Piper text-to-speech runs as a separate program; its licence and a source offer are in `_internal\licenses\` of the install folder.

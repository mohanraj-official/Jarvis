# 01 — Project Vision

## 1. Purpose

JARVIS is a **local-first personal AI operating assistant for Windows**. It runs as one desktop application on the owner's laptop. It understands natural-language text and voice, answers questions with a locally hosted language model, and carries out real, permission-controlled operations on the computer: files, applications, browser tasks, software projects and media processing.

JARVIS exists to **save the owner time on repetitive work and on software development**. It is not a demo, a chatbot skin or a set of scripts.

## 2. The owner (primary and only user)

- A single technically capable user on a Lenovo laptop (Intel Core Ultra 5 322, 16 GB RAM, no dedicated GPU, Windows 11 Home).
- Works on software, data and analytics projects; uses the laptop for everyday tasks at the same time JARVIS is running.
- Budget for software: **₹0**. Cares about privacy, stability and honesty about what works.

## 3. Intended experience

1. JARVIS starts like a normal Windows app (Start menu / desktop shortcut), optionally at login, and lives in the **system tray**.
2. The owner presses a **global shortcut** (default `Ctrl+Alt+J`) anywhere in Windows. A compact floating assistant window appears with the input focused.
3. The owner types or holds the push-to-talk key and speaks: *"Summarise the PDFs in my Downloads from this week and put the summary in my notes."*
4. JARVIS shows a short **plan**, lists which permissions it needs, and asks for approval where the policy requires it.
5. The work runs as a **background task**. The owner keeps using the laptop. Progress shows in the task strip; a Windows notification announces completion or failure.
6. Every action is logged. The owner can inspect, cancel, or undo where possible, and can see exactly what JARVIS remembers.
7. One click (tray → *Turn off JARVIS*) stops listening, cancels tasks safely, unloads models and exits.

## 4. Scope

### In scope (whole project)
Local LLM chat and reasoning; voice input/output with wake word; desktop shell (tray, hotkey, floating window, dashboard pages); permission and tool execution engine; Windows system agent; browser automation; personal memory; screen OCR and image understanding; software development agent; image processing and experimental small-model image generation; audio/video processing; multi-agent orchestration; background task manager; security hardening; packaging.

### Out of scope
- Paid APIs, subscriptions or cloud hosting as **requirements** (optional integrations may be documented, disabled by default).
- Multi-user accounts, remote access, mobile apps.
- Local video generation and music generation as supported features (category D in [06_FEASIBILITY_ASSESSMENT.md](06_FEASIBILITY_ASSESSMENT.md)).
- Running permanently as Administrator.
- Autonomous financial transactions, sending messages without confirmation, credential entry by the AI.

## 5. Guiding principles

1. **Honesty over appearance.** Every status reflects real state. Unavailable features say so.
2. **The LLM proposes; the executor decides.** No model output is ever executed without validation by the permission layer.
3. **Responsive always.** The UI thread never performs blocking work.
4. **Small, verified steps.** One module at a time, each passing the quality gates in [15_TESTING_STRATEGY.md](15_TESTING_STRATEGY.md).
5. **Local and private.** No data leaves the laptop unless the owner explicitly enables an online integration.
6. **Hardware-aware.** Model choices follow measured capacity, not wishful thinking.

## 6. Success criteria

The project is successful when, on this laptop:

| # | Criterion | Measure |
|---|---|---|
| S1 | Daily use | Owner uses JARVIS on ≥ 5 days a week for a month without reverting to manual workflows for the supported tasks |
| S2 | Responsiveness | UI frame stalls < 100 ms during inference, downloads and automation (NFR-PERF-001) |
| S3 | Useful local intelligence | Chat answers start streaming in ≤ 4 s for normal prompts with the Balanced model |
| S4 | Real automation | ≥ 20 tested tools across files, apps, browser, Git and media, all under the permission system |
| S5 | Safety | Zero unapproved destructive, elevated or outbound-communication actions in the security test suite |
| S6 | Voice | Push-to-talk command → spoken reply in ≤ 8 s end-to-end for short questions |
| S7 | Reliability | No data loss on crash; interrupted tasks are marked `INTERRUPTED` and reported on next start |
| S8 | Cost | ₹0 mandatory spend; every dependency's license documented |
| S9 | Quality | Automated test suite passes; each module's acceptance criteria met with evidence |

## 7. Naming

"JARVIS" is the working name for personal use. If the application is ever distributed publicly, the name and icon must be reviewed for trademark conflicts (see [18_KNOWN_LIMITATIONS.md](18_KNOWN_LIMITATIONS.md)).

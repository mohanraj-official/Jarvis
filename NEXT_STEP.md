# Next Step

All 18 phases are complete: **JARVIS 1.0.0** (`build\release\JARVIS-1.0.0-setup.exe`, `RELEASE_NOTES.md`).

## Maintenance backlog (owner's choice of order)
| # | Item | Why | Size |
|---|---|---|---|
| 1 | Owner checks on the installed app (`tests/manual/phase18.md` M18-06…11) and the open checks of earlier phases | Things only a person at this laptop can confirm (voice, UAC, DPI, real use) | Your time |
| 2 | Optional: a shorter soak (2–3 h) to confirm the KI-061 fix (chats no longer refused after a model switch) | The 8 h soak is done (KI-055) | Small (your laptop's time) |
| 3 | Start-up 3.5 s → 3 s: evaluate Nuitka (needs a new ADR and your approval) or trim imports further | KI-052 | Medium |
| 4 | FR-MEM-008 semantic memory search after the ADR-009 evaluation on your own queries | KI-030 | Medium |
| 5 | Optional: publish the installer and checksums as a GitHub release (would need a rebuild to include today's fixes) | Sharing | Small (asked first) |

Done 2026-11-27: web search fallback (KI-027).

### How to continue
Name an item (for example "Do backlog item 3"), or use `REVIEW PROJECT` / `RESUME PROJECT` from `prompts/00_MASTER_ORCHESTRATION.md`.

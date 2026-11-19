# Manual / measured record: Phase 9 (voice assistant)

Date: 2026-11-19 · Lenovo 83UR · Windows 11 Home 26300 · Realtek audio (speakers, headphones, external mic) + Intel Smart Sound microphone array

## Decisions and environment
| # | Step | Result |
|---|---|---|
| M9-01 | Windows microphone privacy | Allowed for the user, desktop apps and the machine (registry consent store) |
| M9-02 | Owner choices | base.en + small (Tamil), British male Piper voice, wake word added (off by default); Tamil speech through the Windows Tamil voice |
| — | Downloads | 13 files, all size- and checksum-verified (published SHA-256 matched for the large files; small files pinned at first download) |

## Verified automatically (synthetic speech, fake mic/speaker; nothing played aloud)
- **Speech recognition:** base.en and small transcribe 3 fixture clips with WER ≤ 0.15. Auto-detect finds English.
- **Worker restart:** a killed worker is restarted and counted. After repeated crashes the client gives up and says so.
- **Wake word:** 0.999 on "Hey Jarvis", < 0.3 on other speech and on noise, 1.5 % of one core.
- **VAD:** speech start about 0.5 s into a padded clip; end within 1 s after the speech ends.
- **Whole turns through the VoiceService:**
  - mic button → recording → transcript → (simulated answer) → spoken through Piper → ready;
  - push-to-talk;
  - empty and silent recordings give "Didn't catch that" / "Didn't hear anything";
  - barge-in stops playback and records;
  - kill switch from speaking closes the mic and persists *off*;
  - wake word keeps the mic open and the kill switch closes it.
- **UI:**
  - overlay and pill follow the state;
  - a transcript goes to the composer and is sent (and can be edited or cancelled);
  - the tray kill switch without models explains what to do;
  - the GUI stalls at most 12 ms while 30 s of speech is transcribed.
- **Latency:** end of speech to first spoken word 5.0–6.4 s with base.en, warm qwen3:4b and Piper on a short question (S6 ≤ 8 s).

## Findings during this phase
1. **Uncounted crashes:** a worker that died *between* requests was silently replaced without counting as a crash.
2. **Repeated end-of-speech:** the end-pointer reported "end of speech" on every frame after the pause; it now reports once.
3. **Static rule false positive:** the static rule "only the executor calls `Tool.run`" flagged onnxruntime's `session.run`. ONNX sessions are now named and allowed explicitly.

## Owner checks (need your voice)
| # | Check | Expected |
|---|---|---|
| M9-03 | Voice page → Turn voice on → hold `Ctrl+Alt+Space`, ask "What is the capital of France?", release | The overlay shows Listening → Transcribing; the text appears in the message box, is sent after 1.5 s, and the answer is spoken within about 8 s |
| M9-04 | Press `Ctrl+Alt+M` while JARVIS speaks | Speech stops, the pill shows "Mic off", the Windows microphone indicator is off |
| M9-05 | Turn on "Hey Jarvis", leave the laptop listening 30 min with normal room sound / TV | Count false wake-ups (ideally 0–1); then say "Hey Jarvis, what time is it?" |
| M9-06 | Language → Tamil; speak a short Tamil question. Optionally install the Windows Tamil voice and ask for a Tamil answer | Rough accuracy of the Tamil transcript; the Tamil answer is read by Valluvar once installed |
| M9-07 | With headphones, turn on barge-in; interrupt a long answer by speaking | JARVIS stops and listens |
| M9-08 | Conversation mode: ask something, then ask a follow-up without pressing anything within 8 s | The follow-up is heard; silence returns to ready |

# Phase 9 — Voice Assistant

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Natural voice interaction under user control: device selection, push-to-talk, VAD end-pointing, faster-whisper STT in a supervised worker process, Piper TTS (SAPI fallback), barge-in, optional "Hey Jarvis" wake word, continuous conversation mode, a microphone kill switch and always-visible mic state.

## 2. Documentation to read
`docs/09` M09, `06` §3.2, `07` (voice rows + licenses), `13` (Voice page, mic state, tray), `14` §8 (worker supervision), `04` PERF-009, PRV-003, `19` ADR-013/015, checklist VOI.

## 3. Preconditions
- [ ] Phases 1–4 *Completed* (chat), Phase 5 for settings permissions; tests pass.
- [ ] Windows microphone privacy setting allows desktop apps (check; if denied, show guidance).
- [ ] Before downloading STT model, Piper and voice, wake-word models: show sizes and licenses (openWakeWord pretrained models CC BY-NC-SA 4.0; Piper GPL-3.0 executable; voice license per voice) and get approval.

## 4. Dependencies (extra `voice`)
`sounddevice` (MIT), `numpy`, `faster-whisper` (MIT, pulls ctranslate2), `openwakeword` (Apache-2.0 code) + `onnxruntime` (MIT). Piper: official Windows release binary downloaded into `<models>/piper` (verify checksum if published) — or `piper-tts` package run via `python -m piper` in a **separate process**. Evaluate Kokoro (Apache-2.0) only if Piper quality is unacceptable; record.

## 5. Files
```
src/jarvis/voice/{audio_io,vad,wakeword,stt_client,tts,tts_piper,tts_sapi,voice_service,state}.py
src/jarvis/integrations/stt_worker/__main__.py   (separate process: loads faster-whisper, JSON-lines protocol)
src/jarvis/ui/pages/voice.py, ui/components/{level_meter,mic_button,voice_overlay}.py
tests/unit/voice/*, tests/integration/test_stt_worker.py (synthetic audio via TTS/SAPI-generated WAV fixtures), tests/manual/phase09.md
```

## 6. Depends on
Phase 4 chat (send transcript), Phase 2 tray/hotkey (PTT hotkey `Ctrl+Alt+Space`, kill switch), Phase 1 supervisor/tasks, Phase 3 model manager for RAM budget awareness.

## 7. Interfaces
`VoiceService`, `STTClient`, `TTSEngine` per `docs/09` M09; events `voice.state`, `voice.level`, `voice.transcript`.

## 8. Implementation requirements
1. Audio capture 16 kHz mono int16 via sounddevice callback thread → ring buffer → core via `call_soon_threadsafe`; device hot-plug handling; level meter at 15 Hz.
2. PTT: hotkey press starts recording; release detected by `GetAsyncKeyState` polling at 50 Hz while recording only (ADR-013); UI mic button (click-to-toggle) as alternative.
3. VAD: Silero (via faster-whisper's bundled VAD or onnx) in voice DSP thread; end-of-utterance after 700 ms silence (configurable); max utterance 30 s.
4. STT worker: long-lived process started on enable; model `base.en` int8 default (`small` option; multilingual option if owner needs Tamil/Hindi etc. — ask once); `cpu_threads=4`; returns text + segments + language + timing; restart policy per `docs/14` §8; transcript shown in composer for 1.5 s (editable) then auto-sent (setting: auto-send on/off).
5. TTS: Piper process per reply sentence streaming (sentence splitter) → playback via sounddevice; speech queue; `stop_speaking` kills Piper and stops playback < 300 ms; SAPI fallback when Piper unavailable; voice/rate/volume settings.
6. Barge-in: VAD speech start during SPEAKING → stop TTS and start recording (setting).
7. Wake word (off by default): openWakeWord "hey jarvis" model, threshold configurable, cooldown 2 s; when enabled tray + header show *Listening for wake word*; measure CPU (NFR-PERF-009) and record.
8. Continuous conversation mode: after reply, listen for follow-up for 8 s (configurable) then return to idle.
9. Kill switch: tray "Pause listening" + hotkey; closes the input stream (OS mic indicator off), unloads wake word; state persisted.
10. No audio saved unless debug recording enabled (retention 24 h, auto-delete).

## 9. UI/UX
Voice page: devices, test mic (meter), test speaker, mode (PTT / wake word / continuous), STT model size, voice picker with preview, latency stats from last turns. Floating overlay showing live state (Listening / Transcribing / Thinking / Speaking) with Stop.

## 10. Security & privacy
Mic state always visible; voice commands go through the same chat → tool → permission path (no voice-only shortcuts to actions); approvals are **never** granted by voice in this phase (click/keyboard only) to prevent misrecognition approving actions.

## 11. Error handling
No input device; device busy; mic privacy denied (guide to Settings page `ms-settings:privacy-microphone`); STT worker crash (restart, then Unavailable); Piper missing (fallback SAPI); empty transcript (toast "Didn't catch that").

## 12. Async
Audio callback never blocks; STT out-of-process; TTS playback non-blocking; UI stall test during STT of 30 s audio.

## 13. Unit tests
state machine transitions (including kill switch from every state); sentence splitter; VAD end-point logic with synthetic frames; worker protocol encode/decode; restart policy.

## 14. Integration tests
STT worker transcribes fixture WAVs (generated once via SAPI and committed, short) with WER threshold; TTS produces audio; barge-in stops playback (simulated); `live_audio` manual: PTT round-trip latency (S6 target ≤ 8 s) and wake word false-accept check over 30 min idle recorded in `tests/manual/phase09.md`.

## 15. Acceptance criteria
FR-VOI-001…010 with evidence; NFR-PERF-009 and S6 measured; SC-09 voice part passes (vision part after Phase 10).

## 16. Documentation
`docs/06` voice measurements, `docs/07` exact packages/voice licenses, `docs/18` wake-word limits, status files, checklist, `NEXT_STEP.md` → Phase 10.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.

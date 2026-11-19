# Phase 13 — Audio and Video Processing

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Practical media capabilities with FFmpeg and the existing STT/TTS: probe, convert, trim, extract audio, thumbnails, concatenate, compress, normalise audio, transcribe files, generate SRT/VTT subtitles (optional burn-in), summarise audio/video via transcripts, and synthesise speech to files. Generative video/music are presented honestly as unsupported on this hardware.

## 2. Documentation to read
`docs/06` §3.7–3.8, `09` M13, `14` §6 (FFmpeg progress), §8, `12` §2, `02` SC-14, SC-16, checklist MED.

## 3. Preconditions
- [ ] Phases 1–5 and 9 (STT worker, Piper) *Completed*; tests pass.
- [ ] FFmpeg installed by owner (`winget install --id Gyan.FFmpeg -e`) or path configured; if absent, tools report `E_UNAVAILABLE` with install guidance.

## 4. Dependencies
None in Python (FFmpeg/ffprobe subprocess). Reuse faster-whisper worker and Piper.

## 5. Files
```
src/jarvis/integrations/ffmpeg.py          (locate, version, build argv safely, run with -progress pipe:1, parse)
src/jarvis/media/{av,subtitles,transcribe,summarize}.py
src/jarvis/tools/builtin/media.py          (media.probe/convert/trim/extract_audio/thumbnail/concat/compress, audio.normalize, media.transcribe, media.subtitles, media.summarize, tts.to_file)
tests/integration/test_ffmpeg_live.py      (live_ffmpeg; media generated with lavfi testsrc/sine — no downloads)
tests/unit/media/test_srt.py, test_ffmpeg_args.py
```

## 6. Depends on
Phase 9 STT worker + TTS; Phase 4 (summaries via LLM); Phase 5 tools; Phase 1 supervisor/tasks.

## 7. Interfaces
Tools per `docs/09` M13; presets (e.g. `mp4_h264_720p`, `mp3_192k`, `whatsapp_video`) defined in code with validated parameters — the LLM picks presets/time ranges, never raw FFmpeg arguments.

## 8. Implementation requirements
1. Argv builder: whitelisted options per preset; input/output paths validated by PathGuard; output never overwrites (`-n`) unless confirmed; container/codec compatibility checks via ffprobe.
2. Progress: `-progress pipe:1 -nostats`; parse `out_time_ms` vs duration; cancel kills tree and deletes partial output.
3. Transcription: extract 16 kHz mono WAV to temp → STT worker in segments (30 s windows with VAD) → timestamps; resumable by last completed segment (checkpoint).
4. Subtitles: SRT/VTT writer (correct timestamp format, line length ≤ 42 chars, max 2 lines); optional burn-in via `subtitles` filter (font from Windows).
5. Summaries: map-reduce over transcript chunks with timestamps; output Markdown.
6. `tts.to_file`: Piper → WAV, optional MP3 via FFmpeg.
7. Hardware-heavy flags: long transcriptions (> 30 min) warn about duration estimate from benchmark; battery policy respected.
8. Text-to-video / image-to-video / music generation requests → honest "Not supported on this hardware" with reasoning (FR-MED-008).

## 9. UI/UX
Action cards with media metadata (duration, resolution, codec), progress with ETA, output link; transcript viewer with timestamps (click to copy).

## 10. Security
No raw FFmpeg args from LLM; outputs within authorised locations; no network inputs (no URLs as FFmpeg inputs — download via WEB first).

## 11. Error handling
FFmpeg missing; unsupported codec; corrupt file; disk full; very long media; STT worker unavailable.

## 12. Async
All via ProcessSupervisor; `cpu_heavy` class; transcription coordinates with LLM RAM budget; UI responsive.

## 13. Unit tests
argv builder injection resistance (filenames with spaces, quotes, `-` prefixes); SRT formatting; progress parser; preset validation.

## 14. Integration tests
`live_ffmpeg`: generate test video/audio → convert/trim/extract/thumbnail/concat; transcribe a TTS-generated clip and check WER; subtitles valid; SC-14; SC-16 cancel < 3 s.

## 15. Acceptance criteria
FR-MED-001…008 with evidence; transcription speed (× real time) measured into `docs/06`.

## 16. Documentation
`docs/06`, `docs/16` FFmpeg install verified, status files, checklist, `NEXT_STEP.md` → Phase 14.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.

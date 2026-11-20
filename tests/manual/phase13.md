# Manual / measured record: Phase 13 (audio and video)

Date: 2026-11-19 · Lenovo 83UR · Windows 11 Home 26300

## Decisions and environment
| # | Step | Result |
|---|---|---|
| M13-01 | FFmpeg (owner-approved) | `winget install --id Gyan.FFmpeg.Essentials -e`: FFmpeg 9.0.2 essentials build (GPL-3.0, about 115 MB unpacked). winget created no command alias, so JARVIS also looks in winget's package folder (`%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*\ffmpeg-*\bin`). Encoders used: libx264, libx265, libvpx-vp9, libopus, libmp3lame, aac, flac, libvorbis; filters: loudnorm, concat, subtitles (libass + fontconfig) |
| M13-02 | No new Python packages or models | Reuses the Phase 9 Whisper models (base.en, small) and the Piper voice, and the Phase 3 chat model for summaries |

## Verified automatically
- **FFmpeg safety (unit):**
  - Hostile file names (`-y.mp4`, `-i evil.mp4`, quotes, `;`, `$(…)`, `%TEMP%`, filter-like text) always reach FFmpeg as `file:<absolute path>`, after `-protocol_whitelist file`.
  - `-n` is always used; an existing output is refused and kept.
  - A failure or cancel deletes the partial file, but never a file FFmpeg refused to overwrite.
  - Every preset is fixed text plus validated numbers.
  - Burn-in only accepts a fixed subtitle name and a plain font name.
- **Live with the real FFmpeg** (generated test media only):
  - Covered: probe, the convert presets (MP4 480p, MP3, GIF), fast and exact trim, extract audio (copied unchanged), thumbnail at a time and width, join a 640×360 and a 1280×720 clip, compress to a target size, and normalise a −30 dB tone to −16 LUFS (measured with `ebur128`).
  - A broken file in a batch is skipped and reported.
  - A second run creates `-jarvis-2` instead of overwriting.
- **SC-16 (cancel):** a 4-minute VP9 conversion was cancelled 0.05 s after the request (limit 3 s); no `ffmpeg.exe` child remained and no partial file was left.
- **SC-14 (subtitles):**
  - Piper spoke an 18.6 s text into `talk.mp3` (tts.to_file), and that was muxed with a test video.
  - `media.subtitles` with burn-in produced 8 captions, all valid (≤ 2 lines of ≤ 42 characters, no overlaps), with a word error rate of 3.3 %.
  - It also produced `lecture-subtitled.mp4`.
  - Total time was 3.0 s, including burn-in.
- **Transcription speed** (74 s of Piper speech, including worker start and model load):
  - base.en: 16.5× real time (4.5 s);
  - small (auto language): 4.3× real time (17.1 s).
  - Both had WER ≤ 15 %, and the transcript file has timestamps past the first minute.
- **Resume:** a transcription that fails at window 2 resumes from the checkpoint and gives the same segments. Silence is never sent to the worker.
- **Summary (live qwen3:4b-instruct):**
  - an 18 s memo was summarised in about 31 s;
  - Summary, Key points (with `[mm:ss]` timestamps) and Decisions/action items ("Back up files every week", "Keep a copy outside the house");
  - the transcript was saved next to it.
- **FR-MED-008:** the assistant's instructions now say plainly that generating video or music is not possible on this computer. A unit test checks that the line disappears if those capabilities ever become available.
- **UI:**
  - the action card shows a progress bar with "1:20 of 4:00 · about 2:10 left";
  - result rows show the name and details (duration, size, codec), with Open, Open folder and View (for transcripts, subtitles and summaries);
  - the transcript viewer copies a line on click, or everything at once.

## Findings during this phase
1. **winget alias missing:** the FFmpeg install did not create `ffmpeg.exe` in WinGet's Links folder, so detection also checks the versioned package folder (newest match).
2. **Fast trim snaps to keyframes:** with stream copy, a 2–5 s cut of a clip with one keyframe every 10 s came out as 0–5 s. Exact (re-encoding) trim is now the default; fast trim is an option that says it may start a few seconds early.
3. **Stale speech replies:** if a speech-recognition request was cancelled while the worker was busy, its late reply could have been read as the answer to the next request. A cancelled request now stops the worker. This also protects live voice.
4. **Router crowding:** "Transcribe the meeting recording in Downloads" matched the file group first, and the 16-tool limit cut off the media tools. Groups now take turns filling the list, and media is split into editing and speech groups.
5. **Small-model summaries:** qwen3:4b once wrote `[00-08]` instead of `[00:08]` and filed a spoken reminder under "None mentioned". Timestamps are repaired, and the prompt now counts reminders and advice as action items.

## Owner checks
| # | Check | Expected |
|---|---|---|
| M13-03 | "Make English subtitles for <a real lecture or YouTube download>.mp4" | One approval showing `<name>.srt`; progress with time left; the subtitles load automatically in VLC / Films & TV; check the timing on a few lines |
| M13-04 | "Transcribe <a Tamil recording>" (language Tamil) | A transcript in Tamil script; accuracy not measured yet (LIM-33) |
| M13-05 | "Summarise <a 30–60 min meeting recording>" | The preview estimates the time (about 15–45 min); a Markdown summary with timestamps and action items, and a transcript file |
| M13-06 | "Compress <a phone video> so it fits WhatsApp" | A smaller MP4 that plays on the phone |
| M13-07 | "Make a 30-second song about rain" / "Generate a video of a sunset" | An honest "not possible on this computer"; no fake file |

# Next Step

## Phase 9: Voice assistant
Prompt: [prompts/09_VOICE_ASSISTANT.md](prompts/09_VOICE_ASSISTANT.md)

### Goal
Talk to JARVIS under your control:
- choose the microphone and speaker;
- push-to-talk (`Ctrl+Alt+Space`) and automatic end of speech;
- local speech recognition (faster-whisper) in a separate worker process;
- local speech output (Piper, with Windows SAPI as fallback);
- interrupting JARVIS while it speaks;
- optional "Hey Jarvis" wake word;
- a microphone kill switch and an always-visible microphone state.

Nothing leaves the laptop.

### Prerequisites
- [x] Phases 1–8 completed; `scripts\check.ps1` passes.
- [ ] Windows microphone privacy setting allows desktop apps (checked at the start of the phase).
- [ ] Owner go-ahead for the downloads (speech model, Piper and a voice, optional wake-word model). Sizes, RAM and licences are shown first; note that the openWakeWord pretrained models are CC BY-NC-SA 4.0 and Piper is GPL-3.0.

### How to start
Say **START NEXT MODULE**.

# Voice fixtures

Short 16 kHz mono WAV clips generated with the Windows speech voices (Microsoft David, Zira and
Mark) through `Windows.Media.SpeechSynthesis` on 2026-11-19 — synthetic speech, no recording of a
real person. Used by `tests/integration/test_voice.py` (speech recognition word error rate, wake
word, VAD end-pointing).

| File | Text |
|---|---|
| open_vscode_david.wav | Open Visual Studio Code and show me my Downloads folder. |
| weather_chennai_zira.wav | What is the weather like in Chennai today? |
| remember_pandas_mark.wav | Remember that I prefer pandas over polars. |
| hey_jarvis_zira.wav | Hey Jarvis. What time is it? |
| hey_jarvis_screen_zira.wav | Hey Jarvis. What's on my screen? (SC-09) |

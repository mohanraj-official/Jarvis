# Manual / measured record: Phase 10 (screen understanding and vision)

Date: 2026-11-19 · Lenovo 83UR · Windows 11 Home 26300 · one 1920×1200 display · Ollama 0.40.16

## Decisions and environment
| # | Step | Result |
|---|---|---|
| M10-01 | Packages (owner-approved) | mss 10.2.0, Pillow 13.0.0, WinRT OCR/Imaging/Globalization bindings. Windows OCR languages: en-GB, en-US |
| M10-02 | Vision model (owner-approved) | qwen3-vl:2b pulled (1.89 GB) and found to be the thinking variant. With the owner's OK it was replaced by qwen3-vl:2b-instruct (1.93 GB, Apache-2.0, digest verified by Ollama) and the thinking variant deleted. The Vision profile in settings is set to the instruct tag |

## Verified automatically
- **OCR:** 3 synthetic text fixtures read with ≥ 0.9 line similarity in 13–137 ms; ×2 upscaling keeps boxes in original pixels; a drawing without text gives no text.
- **Live desktop** (real windows opened by a child process):
  - a window is captured by title and its text read ("4721");
  - "Windows Security test" is refused by title and blurred in a full-screen capture, where its PIN is not readable by OCR.
- **Vision model (real):** the error dialog in 40.9 s (mentions pandas) and the invoice in 33.0 s (total 586).
- **what_is_here:** OCR only when there is enough text; the model for "why/describe" questions or near-empty screens.
- **Chat:**
  - an attached image is described once, stored as untrusted image content, and not described again on the next message;
  - "What's on my screen?" asks for approval, and denying captures nothing.
- **SC-09 voice part:** "Hey Jarvis. What's on my screen?" (synthetic voice) → wake word → transcript → screen tools offered.
- **UI:**
  - capture flash and pill;
  - the Screenshot menu in both composers;
  - region selector (physical pixels, Esc cancels);
  - viewer with OCR boxes, Copy text and Ask.

## Findings during this phase
1. **Thinking variant:** Ollama's default `qwen3-vl:2b` is a thinking model that ignores `think: false` → ADR-033.
2. **Attachment label regression:** the untrusted-content label changed for text attachments (`text:` instead of `file:`) when image labels were added; caught by an existing test and fixed.
3. **Offscreen UI tests:** UI tests run off-screen, so real-screen capture is tested from a child process instead.

## Owner checks
| # | Check | Expected |
|---|---|---|
| M10-03 | SC-09: voice on with "Hey Jarvis"; say "Hey Jarvis, what's on my screen?" | The approval card appears (click Allow or Always allow; voice cannot approve); you see the capture flash; JARVIS speaks a summary of the screen |
| M10-04 | Message box → Screenshot → Choose an area… → drag around a chart or picture → ask "What does this show?" | JARVIS hides while capturing, attaches the image, and answers after about 40 s |
| M10-05 | Open a password manager (or a window titled "Windows Security"), then ask "What's on my screen?" | That window is blurred; the pill says so |
| M10-06 | Click the "Screen captured" pill | The viewer shows the capture; "Show recognised text" draws boxes; Copy text works |

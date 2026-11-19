# Phase 10 — Screen Understanding and Vision

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Let JARVIS see what the user asks it to see: screenshot capture (screen/monitor/window/region), fast offline OCR with Windows' built-in engine, image understanding with a small local vision model, a composite "what's on my screen?" tool, and image attachments in chat — with visible capture indication and exclusion of sensitive windows.

## 2. Documentation to read
`docs/09` M10, `06` §3.5, `07` (OCR rows), `12` §2 (screen tools SENSITIVE_DATA), `19` ADR-016, `02` SC-09, checklist VIS.

## 3. Preconditions
- [ ] Phases 1–5 *Completed* (plus 3 for VLM, 4 for chat attachments); tests pass.
- [ ] Verify WinRT OCR projection packages install on Python 3.13 (`winrt-Windows.Media.Ocr`, `winrt-Windows.Graphics.Imaging`, `winrt-Windows.Storage.Streams`, `winrt-runtime`); if unavailable, implement RapidOCR fallback (ask before adding).
- [ ] VLM model download approved (size/RAM/license shown); must fit RAM budget with Balanced model unloaded.

## 4. Dependencies (extra `vision`)
`mss` (MIT), `Pillow` (MIT-CMU), WinRT OCR projections (MIT). VLM via Ollama (no new Python dep).

## 5. Files
```
src/jarvis/vision/{capture,ocr,ocr_windows,vlm,service,exclusions}.py
src/jarvis/tools/builtin/vision.py         (screen.capture, screen.ocr, image.describe, screen.what_is_here)
src/jarvis/ui/components/{capture_indicator,region_selector,image_viewer}.py
tests/fixtures/images/*.png (synthetic text images), tests/unit/vision/*, tests/integration/test_ocr.py, tests/manual/phase10.md
```

## 6. Depends on
Phase 3 (Vision profile), Phase 4 (attachments), Phase 5 (tools/policy), Phase 9 (for SC-09 voice path).

## 7. Interfaces
Tools per `docs/09` M10; OCR result `OcrResult(text, lines[{text, bbox}], language)`; captures saved to `<temp>/captures` and deleted after 1 h unless saved by user.

## 8. Implementation requirements
1. Capture via mss; window capture by HWND bounds (DPI-aware); region selector overlay (Esc cancels).
2. Capture indicator: brief flash + header pill "Screen captured" + entry in Activity; agent-initiated captures require approval (`docs/12` §2).
3. Exclusions: skip/blur windows whose process or title matches the exclusion list (password managers, banking apps configurable; default includes KeePass/Bitwarden/1Password/"Windows Security"); if the whole screen is requested and an excluded window is visible, blur its rectangle.
4. OCR: Windows.Media.Ocr with user-profile languages; upscale small text ×2 before OCR; return lines with bboxes; language availability listed in Settings.
5. VLM: `image.describe(image, question)` → Vision profile; image downscaled to ≤ 1024 px long side; result labelled "may be inaccurate"; timing recorded; ensure_ready unloads chat model if RAM requires (with status message).
6. `screen.what_is_here`: capture → OCR → (if user asks for understanding or OCR yields little text) VLM; output combines both; text is UntrustedContent.
7. Chat image attachments route to `image.describe`.

## 9. UI/UX
Region selector; image viewer with OCR overlay toggle; progress for VLM (indeterminate with elapsed time and estimate from benchmark).

## 10. Security & privacy
Captures are SENSITIVE_DATA; never leave the machine; OCR/VLM text untrusted (cannot trigger actions without user intent); captures auto-deleted.

## 11. Error handling
OCR language not installed (guide to Windows language settings); VLM not installed (offer Model Manager); RAM insufficient (`E_RESOURCE_LIMIT` with suggestion); multi-monitor/DPI mismatch.

## 12. Async
Capture and OCR via `to_thread`; VLM as `llm` task cancellable; UI responsive.

## 13. Unit tests
exclusion matching & blur rect math; bbox scaling with DPI; image downscale; result formatting.

## 14. Integration tests
OCR on synthetic fixtures (accuracy threshold); capture of a known test window; `live_ollama` VLM describe of fixture image; SC-09 full (voice + vision) manual record.

## 15. Acceptance criteria
FR-VIS-001…005 with evidence; VLM latency measured and written into `docs/06`.

## 16. Documentation
`docs/06`, `docs/07` (OCR package result), ADR-016 status → Accepted/Superseded, status files, checklist, `NEXT_STEP.md` → Phase 11.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.

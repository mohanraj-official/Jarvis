# Phase 12 — Image Processing and (Experimental) Generation

> Paste `prompts/00_MASTER_ORCHESTRATION.md` first, then this prompt.

## 1. Objective
Deliver practical image tools (convert, resize, crop, rotate, compress, strip metadata, enhance, background removal, optional 2× upscale) as batch-capable background tasks, plus an **experimental**, clearly labelled small-model text-to-image path benchmarked on this laptop, and an optional connector to a user-installed ComfyUI. Image understanding stays in Vision (Phase 10) — no duplicate implementation.

## 2. Documentation to read
`docs/06` §3.6, `07` (image rows, OpenVINO), `09` M12, `12` §2 (image tools), `14` (cpu_heavy), `02` SC-13, SC-20, checklist IMG.

## 3. Preconditions
- [ ] Phases 1–5 *Completed* (10 recommended); tests pass.
- [ ] Owner approval before downloading: background-removal ONNX model (size/license), and separately — only if they want the experiment — OpenVINO packages + a distilled 512 px model (size, RAM ≈ 4–6 GB, license).

## 4. Dependencies (extra `media`; `imagegen` separate)
`Pillow` (MIT-CMU), `onnxruntime` (MIT), `numpy`. Experimental `imagegen`: `openvino`, `openvino-genai` (Apache-2.0). No PyTorch.

## 5. Files
```
src/jarvis/media/{image,bg_removal,upscale,imagegen}.py
src/jarvis/integrations/comfyui.py          (detect localhost ComfyUI; submit workflow JSON; poll; optional)
src/jarvis/tools/builtin/image.py
config/model_catalog.toml                   (add image models with license/size)
(no new page by default — results appear as Assistant action cards and Task outputs; add a page only if justified, registered via PageRegistry)
tests/fixtures/images/*, tests/unit/media/test_image_*.py, tests/integration/test_bg_removal.py
```

## 6. Depends on
Phase 5 (tools/policy), Phase 1 tasks (`cpu_heavy`), Phase 3 ModelManager (RAM budget & catalog), Phase 10 (vision for understanding).

## 7. Interfaces
Tools per `docs/09` M12; outputs never overwrite originals: `<name>-jarvis.<ext>` or chosen output folder; results list output paths.

## 8. Implementation requirements
1. Pillow ops with EXIF orientation handling, color profile preservation where possible, format-specific quality options; batch up to 500 with progress & cancel.
2. Background removal: ONNX segmentation model (U²-Net/ISNet class; verify license), session reuse, threads capped (4), alpha matte refinement; output PNG/WebP.
3. Enhancement (classic): auto-contrast, sharpen, denoise (median/bilateral via Pillow filters); before/after preview.
4. Upscale 2× (P2): small Real-ESRGAN-class ONNX model only if license and speed acceptable; else record as deferred.
5. Experimental text-to-image (P2): OpenVINO GenAI `Text2ImagePipeline` with a distilled model (LCM/Turbo class), device auto (CPU / GPU / NPU tested individually), 512×512, 1–4 steps; feature flag `experimental.imagegen`; UI shows measured time per image and "Experimental" chip; refuses if available RAM < model need.
6. ComfyUI connector (P2): detect `http://127.0.0.1:8188`; only used if user runs ComfyUI themselves; shows "Not detected" honestly.
7. Category D requests (large image models, video) answered with honest explanation (SC-20).

## 9. UI/UX
Action cards with thumbnails, before/after slider for enhance/bg removal, output folder link; experimental chip; estimated time.

## 10. Security
Inputs/outputs within authorised locations; never overwrite; image metadata strip option for privacy; generated images saved locally only.

## 11. Error handling
Unsupported format; corrupted image; huge images (> 50 MP → refuse or downscale with consent); model missing; RAM insufficient; OpenVINO device unavailable.

## 12. Async
All processing in `to_thread` per image (chunked by image) or ONNX sessions in worker threads; `cpu_heavy` resource class ensures not concurrent with LLM if RAM tight; UI responsive.

## 13. Unit tests
output naming/no-overwrite; EXIF orientation; batch progress/cancel; RAM guard.

## 14. Integration tests
bg removal on fixtures (alpha present, foreground mask IoU threshold vs reference); SC-13 with 10 fixture images; experimental gen benchmark (if installed) recorded in `docs/06`.

## 15. Acceptance criteria
FR-IMG-001, 002, 003, 007 with evidence; 004/005/006 status recorded honestly (Experimental/Deferred).

## 16. Documentation
`docs/06` measurements, `docs/07` model licenses, status files, checklist, `NEXT_STEP.md` → Phase 13.

## 17. Completion report
Per `prompts/00_MASTER_ORCHESTRATION.md` §7.

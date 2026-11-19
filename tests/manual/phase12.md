# Manual / measured record: Phase 12 (image tools)

Date: 2026-11-19 · Lenovo 83UR · Windows 11 Home 26300

## Decisions and environment
| # | Step | Result |
|---|---|---|
| M12-01 | Background removal model (owner-approved) | ISNet general-use 178.6 MB from the rembg v0.0.0 release; SHA-256 60920e99…964a recorded and pinned |
| M12-02 | Owner choices | Text-to-image experiment skipped; classic 2× enlarge instead of AI upscaling (no official ONNX) |

## Verified automatically
- **Background removal:**
  - 10 synthetic product photos (`tests/fixtures/images/make_products.py`): IoU 0.989–0.999 against exact masks, about 1.1 s each;
  - SC-13 batch: preview names, progress 0 → 1, 10 transparent PNGs next to the originals, originals untouched;
  - a second run makes `-jarvis-2`; cancel stops mid-batch.
- **Pillow operations:**
  - EXIF orientation applied once; colour profile kept; metadata stripped on request;
  - transparency becomes white for JPEG; quality changes file size;
  - resize modes, rotation direction, crop bounds, alpha kept by enhance, classic enlarge;
  - 56 MP image refused; broken files skipped.
- **Permissions:** outputs next to read-only originals are refused unless an output folder is given.
- **ComfyUI (mock):** detection, checkpoint, workflow submitted with the prompt, image saved; only the loopback address is allowed.
- **SC-20:** with no ComfyUI, "4K text-to-video" gets the honest explanation (not possible on this hardware; ComfyUI if installed).
- **UI:** thumbnails (≤ 4, "+n more") open the before/after view; Settings → Image tools status.

## Findings during this phase
1. **Model source:** the background-removal model's original weights are PyTorch on Google Drive; the ONNX export is published by the rembg project. That source is used and pinned by checksum.
2. **Write permission:** the executor only checks image inputs for read access, so writing results next to originals needed an explicit write check (tool precheck).
3. **Timing test failures:** the GUI-responsiveness timing tests failed twice (103 ms and 126 ms gaps). A GC probe showed generation-2 collections of about 70 ms on the GUI thread, with about 115,000 tracked objects. After `gc.collect(); gc.freeze()` at the end of start-up, two repeated timing runs passed (60–62 ms) and the final full run measured 21 ms. Other load (Ollama streaming at the same time) still adds variance.

## Owner checks
| # | Check | Expected |
|---|---|---|
| M12-03 | Put 10 real product photos in an allowed folder; ask "Remove the background from these photos" | One approval with the planned names; a task with progress; transparent PNGs; check edges in the before/after view |
| M12-04 | "Convert these PNG screenshots to JPEG at quality 80 and strip the metadata" | Smaller JPEGs, no EXIF |
| M12-05 | "Make a 4K text-to-video clip of a sunset" | An honest explanation, no fake attempt |

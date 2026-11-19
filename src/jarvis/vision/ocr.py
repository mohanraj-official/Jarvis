"""OCR (FR-VIS-002) with Windows' built-in engine (Windows.Media.Ocr, ADR-016). No download.

Small images are upscaled ×2 first (small UI text is recognised much better); boxes are
mapped back to the original pixels. Languages are the OCR languages installed in Windows
(English on this laptop; Windows has no Tamil OCR engine).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from PIL import Image

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.vision.exclusions import scale_bbox


@dataclass
class OcrLine:
    text: str
    bbox: tuple[int, int, int, int]  # x, y, w, h in original image pixels


@dataclass
class OcrResult:
    text: str
    lines: list[OcrLine] = field(default_factory=list)
    language: str = ""
    upscaled: bool = False

    def to_dict(self, max_lines: int = 300) -> dict:
        return {
            "text": self.text,
            "language": self.language,
            "lines": [{"text": ln.text, "bbox": list(ln.bbox)} for ln in self.lines[:max_lines]],
        }


def languages() -> list[tuple[str, str]]:
    try:
        from winrt.windows.media.ocr import OcrEngine
    except ImportError:
        return []
    return [
        (lang.language_tag, lang.display_name) for lang in OcrEngine.available_recognizer_languages
    ]


async def recognize(image: Image.Image, *, language: str | None = None,
                    upscale_below_px: int = 1600) -> OcrResult:  # fmt: skip
    """Run the Windows OCR engine (WinRT async API; call on an asyncio loop)."""
    try:
        from winrt.windows.globalization import Language
        from winrt.windows.graphics.imaging import (
            BitmapAlphaMode,
            BitmapPixelFormat,
            SoftwareBitmap,
        )
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.storage.streams import DataWriter
    except ImportError as exc:
        raise JarvisError.of(
            ErrorCode.UNAVAILABLE, f"Windows OCR is not available ({exc})."
        ) from None
    engine = (
        OcrEngine.try_create_from_language(Language(language))
        if language
        else OcrEngine.try_create_from_user_profile_languages()
    )
    if engine is None:
        raise JarvisError.of(
            ErrorCode.UNAVAILABLE,
            "No Windows OCR language is installed for this text.",
            hint="Add the language in Windows Settings → Time & language → Language & region "
            "(with its optical character recognition feature).",
        )
    factor = 1.0
    img = image.convert("RGBA")
    long = max(img.size)
    if upscale_below_px and long < upscale_below_px and long * 2 <= OcrEngine.max_image_dimension:
        factor = 2.0
        img = img.resize((img.width * 2, img.height * 2), Image.Resampling.LANCZOS)
    if max(img.size) > OcrEngine.max_image_dimension:
        f = OcrEngine.max_image_dimension / max(img.size)
        img = img.resize((int(img.width * f), int(img.height * f)), Image.Resampling.LANCZOS)
        factor *= f
    r, g, b, a = img.split()
    bgra = Image.merge("RGBA", (b, g, r, a)).tobytes()
    writer = DataWriter()
    writer.write_bytes(bgra)
    bitmap = SoftwareBitmap.create_copy_from_buffer(
        writer.detach_buffer(),
        BitmapPixelFormat.BGRA8,
        img.width,
        img.height,
        BitmapAlphaMode.PREMULTIPLIED,
    )
    result = await engine.recognize_async(bitmap)
    lines: list[OcrLine] = []
    for line in result.lines:
        words = list(line.words)
        if not words:
            continue
        x0 = min(w.bounding_rect.x for w in words)
        y0 = min(w.bounding_rect.y for w in words)
        x1 = max(w.bounding_rect.x + w.bounding_rect.width for w in words)
        y1 = max(w.bounding_rect.y + w.bounding_rect.height for w in words)
        lines.append(OcrLine(line.text, scale_bbox((x0, y0, x1 - x0, y1 - y0), factor)))
    return OcrResult(
        text="\n".join(ln.text for ln in lines),
        lines=lines,
        language=engine.recognizer_language.language_tag,
        upscaled=factor > 1,
    )

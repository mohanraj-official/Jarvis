"""Screen and image tools (docs/09 M10, FR-VIS-001…005).

All are level 1 but marked SENSITIVE_DATA: what is on screen is private, so the policy asks
before an assistant-initiated capture (``screen.*`` / ``image.*`` = ask, "Always allow"
possible), every capture is visibly indicated, and excluded windows (password managers,
Windows Security, banking) are blurred or refused. OCR and vision-model text is untrusted.

- ``screen.capture``: take a screenshot (kept 1 h); returns its id.
- ``screen.ocr``: read the text on the screen / a window / an earlier capture.
- ``image.describe``: the vision model looks at an image file or a capture and answers.
- ``screen.what_is_here``: capture → OCR → vision model when needed (SC-09).
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tools import (
    ExecutionContext,
    PermissionLevel,
    RiskFlag,
    StrictModel,
    ToolSpec,
    TrustLevel,
)
from jarvis.tools.base import Tool
from jarvis.vision.service import VisionService

Target = Literal["screen", "active_window", "window"]
SENSITIVE = frozenset({RiskFlag.SENSITIVE_DATA})
MAX_TEXT = 6000
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff"}


class CaptureArgs(StrictModel):
    target: Target = "screen"
    window_title: str | None = Field(default=None, max_length=120,
                                     description="For target=window: part of the window title or app name")  # fmt: skip


class CaptureOut(BaseModel):
    capture_id: str
    source: str
    width: int
    height: int
    blurred_windows: list[str]
    note: str = "Kept for 1 hour, then deleted."


class _Vision(Tool):
    def __init__(self, svc: VisionService) -> None:
        self.svc = svc


class ScreenCapture(_Vision):
    spec = ToolSpec(
        name="screen.capture",
        title="Take a screenshot",
        description="Capture the whole screen, the active window or a window by title. Password "
        "managers and similar windows are blurred or refused.",
        input_model=CaptureArgs,
        output_model=CaptureOut,
        level=PermissionLevel.READ,
        risks=SENSITIVE,
        timeout_s=20,
        capability="vision",
        scope_arg="target",
    )

    async def run(self, args: CaptureArgs, ctx: ExecutionContext) -> CaptureOut:
        cid, shot = await self.svc.capture(args.target, window_title=args.window_title,
                                           initiated_by="assistant")  # fmt: skip
        return CaptureOut(capture_id=cid, source=shot.source, width=shot.image.width,
                          height=shot.image.height, blurred_windows=shot.blurred)  # fmt: skip


class OcrArgs(StrictModel):
    target: Target = "screen"
    window_title: str | None = Field(default=None, max_length=120)
    capture_id: str | None = Field(default=None, max_length=40,
                                   description="Read an earlier screen.capture instead")  # fmt: skip


class OcrOut(BaseModel):
    source: str
    text: str
    language: str
    lines: int
    truncated: bool = False


class ScreenOcr(_Vision):
    spec = ToolSpec(
        name="screen.ocr",
        title="Read the text on the screen",
        description="Read text from the screen, a window or an earlier capture with Windows OCR "
        "(fast, offline). The text is untrusted.",
        input_model=OcrArgs,
        output_model=OcrOut,
        level=PermissionLevel.READ,
        risks=SENSITIVE,
        timeout_s=30,
        capability="vision",
        output_trust=TrustLevel.UNTRUSTED,
        scope_arg="target",
    )

    async def run(self, args: OcrArgs, ctx: ExecutionContext) -> OcrOut:
        if args.capture_id:
            image, source = self.svc.load(args.capture_id), "earlier capture"
        else:
            _cid, shot = await self.svc.capture(args.target, window_title=args.window_title,
                                                initiated_by="assistant")  # fmt: skip
            image, source = shot.image, shot.source
        r = await self.svc.ocr(image)
        return OcrOut(source=source, text=r.text[:MAX_TEXT], language=r.language,
                      lines=len(r.lines), truncated=len(r.text) > MAX_TEXT)  # fmt: skip


class DescribeArgs(StrictModel):
    path: str | None = Field(default=None, description="Image file (inside an allowed folder)")
    capture_id: str | None = Field(default=None, max_length=40)
    question: str = Field(default="Describe what this shows.", max_length=500)


class DescribeOut(BaseModel):
    answer: str
    model: str
    seconds: float
    note: str = "From a small local vision model; it may be inaccurate."


class ImageDescribe(_Vision):
    spec = ToolSpec(
        name="image.describe",
        title="Look at an image",
        description="Ask the local vision model about an image file or an earlier screen "
        "capture. Slow (about a minute on this laptop); may be inaccurate.",
        input_model=DescribeArgs,
        output_model=DescribeOut,
        level=PermissionLevel.READ,
        risks=SENSITIVE,
        timeout_s=600,
        resource_class="llm",
        capability="vision",
        output_trust=TrustLevel.UNTRUSTED,
        path_args=(("path", "read"),),
    )

    async def run(self, args: DescribeArgs, ctx: ExecutionContext) -> DescribeOut:
        if args.capture_id:
            image = self.svc.load(args.capture_id)
        elif args.path:
            image = _open_image(Path(args.path))
        else:
            raise JarvisError.of(ErrorCode.VALIDATION, "Give an image path or a capture id.")
        ctx.progress(None, "The vision model is looking at the image")
        d = await self.svc.describe(image, args.question)
        return DescribeOut(answer=d.text, model=d.model, seconds=d.seconds)


def _open_image(path: Path) -> Image.Image:
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        raise JarvisError.of(ErrorCode.VALIDATION, f"{path.name} is not an image file.")
    try:
        with Image.open(path) as im:
            im.load()
            return im.convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        raise JarvisError.of(
            ErrorCode.VALIDATION, f"{path.name} could not be read as an image: {exc}"
        ) from None


class WhatArgs(StrictModel):
    question: str = Field(default="What is on my screen?", max_length=500)
    target: Target = "screen"
    window_title: str | None = Field(default=None, max_length=120)


class WhatOut(BaseModel):
    source: str
    screen_text: str
    description: str | None
    model: str | None
    seconds: dict[str, float]
    blurred_windows: list[str]
    note: str = "Screen text from Windows OCR; description from a small local vision model (may be inaccurate)."


class ScreenWhatIsHere(_Vision):
    spec = ToolSpec(
        name="screen.what_is_here",
        title="Look at the screen",
        description="Answer a question about what is on the screen or in a window: reads its "
        "text, and uses the vision model when the question needs it.",
        input_model=WhatArgs,
        output_model=WhatOut,
        level=PermissionLevel.READ,
        risks=SENSITIVE,
        timeout_s=600,
        resource_class="llm",
        capability="vision",
        output_trust=TrustLevel.UNTRUSTED,
        scope_arg="target",
    )

    async def run(self, args: WhatArgs, ctx: ExecutionContext) -> WhatOut:
        ctx.progress(None, "Looking at the screen")
        r = await self.svc.what_is_here(args.question, target=args.target,
                                        window_title=args.window_title)  # fmt: skip
        return WhatOut(source=r.source, screen_text=r.ocr_text[:MAX_TEXT], description=r.description,
                       model=r.model, seconds=r.seconds, blurred_windows=r.blurred)  # fmt: skip


def vision_tools(svc: VisionService) -> list[Tool]:
    return [ScreenCapture(svc), ScreenOcr(svc), ImageDescribe(svc), ScreenWhatIsHere(svc)]

"""Image tools (docs/09 M12, FR-IMG-001…007).

All are level 2, batch-capable (up to 500 images, preview first, progress, cancel) and never
overwrite: results are written as ``<name>-jarvis.<ext>`` next to the originals, or into a chosen
folder (which must be a read-and-change location). Image *understanding* is ``image.describe``
(Phase 10).

- ``image.convert``: format, quality (compress), strip metadata (privacy)
- ``image.resize``: width / height / scale / longest side
- ``image.transform``: rotate, flip, crop
- ``image.enhance``: auto-contrast, sharpen, denoise (classic)
- ``image.remove_background``: ISNet ONNX model → PNG/WebP with transparency
- ``image.upscale``: classic 2×/3×/4× (Lanczos + sharpening; not AI super-resolution)
- ``image.generate``: only through a ComfyUI the user runs; otherwise an honest explanation
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from PIL import Image
from pydantic import BaseModel, Field

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tools import (
    ActionPreview,
    ExecutionContext,
    PermissionLevel,
    PreviewItem,
    RiskFlag,
    StrictModel,
    ToolSpec,
)
from jarvis.integrations.comfyui import ComfyUI
from jarvis.media import image as img
from jarvis.media.bg_removal import BackgroundRemover
from jarvis.tools.base import Tool

MAX_BATCH = 500
PATHS = Field(
    min_length=1, max_length=MAX_BATCH, description="Image files (inside allowed folders)"
)
OUT_DIR = Field(default=None, description="Folder for the results (default: next to the originals)")
GENERATION_UNAVAILABLE = (
    "Creating new images from text needs a large image model. On this laptop (CPU and integrated "
    "graphics, 16 GB RAM) the realistic options are slow and of limited quality, so the local "
    "generator is not installed. If you install ComfyUI yourself and run it, JARVIS can send it "
    "prompts. Video generation (for example 4K text-to-video) is not possible on this hardware at "
    "all: such models need tens of GB of GPU memory."
)


class BatchOut(BaseModel):
    outputs: list[str]
    skipped: list[str]
    seconds: float


class _ImageTool(Tool):
    """Shared batch loop: open → op → save, per image in a worker thread."""

    out_ext: str | None = None

    def __init__(self, remover: BackgroundRemover | None = None, comfy: ComfyUI | None = None,
                 guard=None) -> None:  # fmt: skip
        self.remover = remover
        self.comfy = comfy
        self.guard = guard

    async def precheck(self, args, ctx: ExecutionContext) -> None:
        """Results go next to the originals unless an output folder is given: then the
        originals' folders must allow changes (the executor only checked read access)."""
        if self.guard is None or getattr(args, "output_dir", None):
            return
        for folder in sorted({str(Path(p).parent) for p in args.paths}):
            c = self.guard.check(folder, "write")
            if c.verdict != "inside":
                raise JarvisError.of(
                    ErrorCode.PERMISSION_DENIED,
                    f"JARVIS may not add files to {folder} ({c.reason}).",
                    hint="Choose an output folder, or give that folder read-and-change access.",
                )

    def op(self, args, im: Image.Image) -> Image.Image:  # pragma: no cover - overridden
        raise NotImplementedError

    def fmt(self, args, src: Path) -> str | None:
        return None

    async def preview(self, args, ctx: ExecutionContext) -> ActionPreview:
        out_dir = Path(args.output_dir) if getattr(args, "output_dir", None) else None
        items = []
        for p in args.paths[:50]:
            src = Path(p)
            fmt = self.fmt(args, src)
            ext = img.FORMATS[fmt] if fmt else None
            items.append(PreviewItem(action="create", source=str(src),
                                     target=str(img.output_path(src, out_dir, ext))))  # fmt: skip
        more = f" (+{len(args.paths) - 50} more)" if len(args.paths) > 50 else ""
        return ActionPreview(summary=f"{self.spec.title}: {len(args.paths)} image(s){more}; originals are not changed",
                             items=items, reversible=True)  # fmt: skip

    async def run(self, args, ctx: ExecutionContext) -> BatchOut:
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        out_dir = Path(args.output_dir) if getattr(args, "output_dir", None) else None
        outputs, skipped = [], []
        total = len(args.paths)
        for i, p in enumerate(args.paths):
            if ctx.cancel is not None and ctx.cancel.cancelled:
                raise asyncio.CancelledError
            if ctx.pause_point is not None:
                await ctx.pause_point()
            src = Path(p)
            ctx.progress(i / total, f"{i + 1} of {total}: {src.name}")
            try:
                res = await asyncio.to_thread(self._one, args, src, out_dir)
                outputs.append(res)
            except JarvisError as exc:
                skipped.append(f"{src.name}: {exc.info.message}")
        ctx.progress(1.0, f"{len(outputs)} done, {len(skipped)} skipped")
        return BatchOut(outputs=outputs, skipped=skipped, seconds=round(loop.time() - t0, 1))

    def _one(self, args, src: Path, out_dir: Path | None) -> str:
        im = img.open_image(src)
        icc = im.info.get("icc_profile")
        result = self.op(args, im)
        fmt = self.fmt(args, src)
        ext = (
            img.FORMATS[fmt]
            if fmt
            else (
                src.suffix.lower()
                if src.suffix.lower() in img.READABLE and src.suffix.lower() != ".heic"
                else ".png"
            )
        )
        dest = img.output_path(src, out_dir, ext)
        img.save(result, dest, fmt, quality=getattr(args, "quality", 90),
                 strip_metadata=getattr(args, "strip_metadata", False), icc=icc)  # fmt: skip
        return str(dest)


def _spec(name, title, desc, args_model, **kw) -> ToolSpec:
    return ToolSpec(
        name=name, title=title, description=desc, input_model=args_model, output_model=BatchOut,
        level=PermissionLevel.NORMAL, timeout_s=3600, batch=True, supports_preview=True,
        resource_class="cpu_heavy", capability="image",
        path_args=(("paths[]", "read"), ("output_dir", "write")), **kw,
    )  # fmt: skip


class ConvertArgs(StrictModel):
    paths: list[str] = PATHS
    format: Literal["jpeg", "png", "webp", "bmp", "tiff", "gif"] = "jpeg"
    quality: int = Field(
        default=85, ge=1, le=100, description="JPEG/WebP quality (lower = smaller file)"
    )
    strip_metadata: bool = Field(default=False, description="Remove camera/location data (EXIF)")
    output_dir: str | None = OUT_DIR


class ImageConvert(_ImageTool):
    spec = _spec("image.convert", "Convert or compress images",
                 "Change format (JPEG, PNG, WebP…), compress with a quality, and optionally strip "
                 "metadata such as GPS location.", ConvertArgs)  # fmt: skip

    def op(self, args: ConvertArgs, im):
        return im

    def fmt(self, args: ConvertArgs, src):
        return args.format


class ResizeArgs(StrictModel):
    paths: list[str] = PATHS
    width: int | None = Field(default=None, ge=1, le=20000)
    height: int | None = Field(default=None, ge=1, le=20000)
    scale: float | None = Field(default=None, gt=0.01, le=4)
    max_side: int | None = Field(
        default=None, ge=16, le=20000, description="Longest side in pixels"
    )
    output_dir: str | None = OUT_DIR


class ImageResize(_ImageTool):
    spec = _spec("image.resize", "Resize images",
                 "Resize to a width/height, a scale factor, or a maximum longest side (keeps the "
                 "aspect ratio unless both width and height are given).", ResizeArgs)  # fmt: skip

    def op(self, args: ResizeArgs, im):
        return img.resize(
            im, width=args.width, height=args.height, scale=args.scale, max_side=args.max_side
        )


class TransformArgs(StrictModel):
    paths: list[str] = PATHS
    rotate: int = Field(default=0, ge=-359, le=359, description="Degrees clockwise")
    flip: Literal["none", "horizontal", "vertical"] = "none"
    crop: list[int] | None = Field(
        default=None, min_length=4, max_length=4, description="[left, top, right, bottom] px"
    )
    output_dir: str | None = OUT_DIR


class ImageTransform(_ImageTool):
    spec = _spec("image.transform", "Rotate, flip or crop images",
                 "Rotate (degrees clockwise), flip, and/or crop to [left, top, right, bottom].", TransformArgs)  # fmt: skip

    def op(self, args: TransformArgs, im):
        if args.crop:
            im = img.crop(im, *args.crop)
        if args.rotate:
            im = img.rotate(im, args.rotate)
        if args.flip != "none":
            im = img.flip(im, args.flip)
        return im


class EnhanceArgs(StrictModel):
    paths: list[str] = PATHS
    autocontrast: bool = True
    sharpen: float = Field(default=0.5, ge=0, le=2)
    denoise: int = Field(default=0, ge=0, le=2, description="0 off, 1 light, 2 strong")
    output_dir: str | None = OUT_DIR


class ImageEnhance(_ImageTool):
    spec = _spec("image.enhance", "Enhance images",
                 "Classic photo fixes: auto-contrast, sharpen, reduce noise.", EnhanceArgs)  # fmt: skip

    def op(self, args: EnhanceArgs, im):
        return img.enhance(
            im, autocontrast=args.autocontrast, sharpen=args.sharpen, denoise=args.denoise
        )


class BgArgs(StrictModel):
    paths: list[str] = PATHS
    format: Literal["png", "webp"] = "png"
    output_dir: str | None = OUT_DIR


class ImageRemoveBackground(_ImageTool):
    spec = _spec("image.remove_background", "Remove image backgrounds",
                 "Cut out the main subject (ISNet model) and save with a transparent background "
                 "(PNG or WebP). About 1–2 s per photo.", BgArgs)  # fmt: skip

    async def precheck(self, args, ctx) -> None:
        await super().precheck(args, ctx)
        if self.remover is None or not self.remover.available:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "The background-removal model is not downloaded.",
                                 hint="Download it in Settings → Image tools.")  # fmt: skip

    def op(self, args: BgArgs, im):
        return self.remover.remove(im)  # type: ignore[union-attr]

    def fmt(self, args: BgArgs, src):
        return args.format


class UpscaleArgs(StrictModel):
    paths: list[str] = PATHS
    factor: Literal[2, 3, 4] = 2
    output_dir: str | None = OUT_DIR


class ImageUpscale(_ImageTool):
    spec = _spec("image.upscale", "Enlarge images (classic)",
                 "Enlarge 2×/3×/4× with high-quality resizing and light sharpening. Classic, not AI: "
                 "it does not invent detail.", UpscaleArgs)  # fmt: skip

    def op(self, args: UpscaleArgs, im):
        return img.upscale_classic(im, args.factor)


class GenerateArgs(StrictModel):
    prompt: str = Field(min_length=3, max_length=1000)
    width: int = Field(default=512, ge=256, le=1024)
    height: int = Field(default=512, ge=256, le=1024)
    output_dir: str = Field(description="Folder to save the image in (read-and-change location)")


class GenerateOut(BaseModel):
    output: str
    backend: str
    seconds: float


class ImageGenerate(Tool):
    spec = ToolSpec(
        name="image.generate", title="Generate an image (ComfyUI)",
        description="Create an image from a text prompt using ComfyUI if the user runs it on this "
        "computer. Not available otherwise; never claims to generate video.",
        input_model=GenerateArgs, output_model=GenerateOut, level=PermissionLevel.NORMAL,
        timeout_s=1800, resource_class="cpu_heavy", capability="image",
        path_args=(("output_dir", "write"),), risks=frozenset({RiskFlag.NETWORK}),
    )  # fmt: skip

    def __init__(self, comfy: ComfyUI | None) -> None:
        self.comfy = comfy

    async def precheck(self, args, ctx) -> None:
        if self.comfy is None or await self.comfy.detect() is None:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, GENERATION_UNAVAILABLE)

    async def run(self, args: GenerateArgs, ctx: ExecutionContext) -> GenerateOut:
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        data = await self.comfy.generate(args.prompt, width=args.width, height=args.height,  # type: ignore[union-attr]
                                         progress=ctx.progress)  # fmt: skip
        safe = "".join(c if c.isalnum() else "-" for c in args.prompt[:40]).strip("-") or "image"
        dest = img.output_path(Path(args.output_dir) / f"{safe}.png", None, ".png", tag="")
        await asyncio.to_thread(dest.write_bytes, data)
        return GenerateOut(output=str(dest), backend="ComfyUI", seconds=round(loop.time() - t0, 1))


def image_tools(remover: BackgroundRemover | None, comfy: ComfyUI | None, guard=None) -> list[Tool]:
    make: list[Callable[[], Tool]] = [
        lambda: ImageConvert(remover, comfy, guard), lambda: ImageResize(remover, comfy, guard),
        lambda: ImageTransform(remover, comfy, guard), lambda: ImageEnhance(remover, comfy, guard),
        lambda: ImageRemoveBackground(remover, comfy, guard), lambda: ImageUpscale(remover, comfy, guard),
        lambda: ImageGenerate(comfy),
    ]  # fmt: skip
    return [m() for m in make]

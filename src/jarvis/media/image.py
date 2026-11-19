"""Image operations (FR-IMG-001/003/004) with Pillow. Pure functions, run in worker threads.

- Photos are turned upright from their EXIF orientation first; the ICC colour profile is kept
  unless metadata is stripped.
- Outputs never overwrite anything: ``<name>-jarvis.<ext>`` next to the original (or in a chosen
  folder), then ``-jarvis-2`` … if that exists.
- Images over ``MAX_PIXELS`` (50 MP) are refused (decompression-bomb protection as well).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError

from jarvis.contracts.errors import ErrorCode, JarvisError

MAX_PIXELS = 50_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS * 2  # Pillow's own bomb check stays on, above our limit
FORMATS = {
    "jpeg": ".jpg",
    "png": ".png",
    "webp": ".webp",
    "bmp": ".bmp",
    "tiff": ".tif",
    "gif": ".gif",
}
READABLE = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".jfif", ".heic"}
SUFFIX = "-jarvis"


@dataclass
class Result:
    source: str
    output: str
    width: int
    height: int
    bytes: int


def output_path(src: Path, out_dir: Path | None, ext: str | None = None, tag: str = SUFFIX) -> Path:
    """A new, unused path: never an existing file."""
    folder = out_dir or src.parent
    ext = ext or src.suffix.lower()
    base = folder / f"{src.stem}{tag}{ext}"
    n = 2
    while base.exists():
        base = folder / f"{src.stem}{tag}-{n}{ext}"
        n += 1
    return base


def open_image(path: Path) -> Image.Image:
    if path.suffix.lower() not in READABLE:
        raise JarvisError.of(ErrorCode.VALIDATION, f"{path.name}: not a supported image type.")
    try:
        im = Image.open(path)
        if im.width * im.height > MAX_PIXELS:
            raise JarvisError.of(
                ErrorCode.RESOURCE_LIMIT,
                f"{path.name} is {im.width}×{im.height} ({im.width * im.height / 1e6:.0f} MP); "
                f"the limit is {MAX_PIXELS // 1_000_000} MP.",
                hint="Resize it first in another program, or crop it.",
            )
        im.load()
    except JarvisError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise JarvisError.of(
            ErrorCode.VALIDATION,
            f"{path.name} could not be read as an image ({type(exc).__name__}).",
        ) from None
    upright = ImageOps.exif_transpose(im)
    upright.info.setdefault("icc_profile", im.info.get("icc_profile"))
    return upright


def save(im: Image.Image, dest: Path, fmt: str | None = None, *, quality: int = 90,
         strip_metadata: bool = False, icc: bytes | None = None) -> Result:  # fmt: skip
    """Save with format-appropriate options. Writes to a temporary name then renames, so a
    half-written file is never left under the final name."""
    fmt = (
        (fmt or dest.suffix.lstrip("."))
        .lower()
        .replace("jpg", "jpeg")
        .replace("tif", "tiff")
        .replace("tifff", "tiff")
    )
    if fmt not in FORMATS:
        raise JarvisError.of(ErrorCode.VALIDATION, f"Unsupported output format {fmt}.")
    img = im
    if fmt in ("jpeg", "bmp") and img.mode in ("RGBA", "LA", "P"):
        bg = Image.new("RGB", img.size, (255, 255, 255))
        rgba = img.convert("RGBA")
        bg.paste(rgba, mask=rgba.split()[3])
        img = bg
    elif fmt == "jpeg" and img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    kw: dict = {}
    if fmt == "jpeg":
        kw.update(quality=max(1, min(95, quality)), optimize=True, progressive=True)
    elif fmt == "webp":
        kw.update(quality=max(1, min(100, quality)), method=4)
    elif fmt == "png":
        kw.update(optimize=True)
    if not strip_metadata:
        profile = icc if icc is not None else im.info.get("icc_profile")
        if profile and fmt in ("jpeg", "png", "webp", "tiff"):
            kw["icc_profile"] = profile
        exif = im.info.get("exif")
        if exif and fmt in ("jpeg", "webp", "png", "tiff"):
            kw["exif"] = _without_orientation(im)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.jarvis-tmp")
    img.save(tmp, format=fmt.upper(), **kw)
    tmp.replace(dest)
    return Result("", str(dest), img.width, img.height, dest.stat().st_size)


def _without_orientation(im: Image.Image) -> bytes:
    """EXIF of an image that is already upright: orientation reset to 1."""
    exif = im.getexif()
    exif[0x0112] = 1
    return exif.tobytes()


# -- operations (each returns a new image) ----------------------------------------------------------
def resize(im: Image.Image, *, width: int | None = None, height: int | None = None,
           scale: float | None = None, max_side: int | None = None) -> Image.Image:  # fmt: skip
    w, h = im.size
    if scale:
        nw, nh = round(w * scale), round(h * scale)
    elif max_side:
        f = min(1.0, max_side / max(w, h))
        nw, nh = round(w * f), round(h * f)
    elif width and height:
        nw, nh = width, height
    elif width:
        nw, nh = width, round(h * width / w)
    elif height:
        nw, nh = round(w * height / h), height
    else:
        raise JarvisError.of(ErrorCode.VALIDATION, "Give a width, height, scale or maximum side.")
    if nw < 1 or nh < 1 or nw * nh > MAX_PIXELS:
        raise JarvisError.of(ErrorCode.VALIDATION, f"{nw}×{nh} is not a sensible size.")
    out = im.resize((nw, nh), Image.Resampling.LANCZOS)
    out.info = dict(im.info)
    return out


def rotate(im: Image.Image, degrees: int) -> Image.Image:
    if degrees % 90:
        out = im.rotate(-degrees, expand=True, resample=Image.Resampling.BICUBIC, fillcolor=None)
    else:
        out = im.rotate(-degrees, expand=True)
    out.info = dict(im.info)
    return out


def flip(im: Image.Image, direction: str) -> Image.Image:
    out = ImageOps.mirror(im) if direction == "horizontal" else ImageOps.flip(im)
    out.info = dict(im.info)
    return out


def crop(im: Image.Image, left: int, top: int, right: int, bottom: int) -> Image.Image:
    if not (0 <= left < right <= im.width and 0 <= top < bottom <= im.height):
        raise JarvisError.of(
            ErrorCode.VALIDATION, f"The crop box is outside the {im.width}×{im.height} image."
        )
    out = im.crop((left, top, right, bottom))
    out.info = dict(im.info)
    return out


def enhance(im: Image.Image, *, autocontrast: bool = True, sharpen: float = 0.0,
            denoise: int = 0) -> Image.Image:  # fmt: skip
    """Classic enhancement: auto-contrast (1 % cut-off), unsharp mask, median denoise."""
    info = dict(im.info)
    alpha = im.getchannel("A") if im.mode == "RGBA" else None
    out = im.convert("RGB") if im.mode not in ("RGB", "L") else im
    if denoise:
        out = out.filter(ImageFilter.MedianFilter(size=3 if denoise == 1 else 5))
    if autocontrast:
        out = ImageOps.autocontrast(out, cutoff=1, preserve_tone=True)
    if sharpen > 0:
        out = out.filter(
            ImageFilter.UnsharpMask(radius=2, percent=int(min(300, sharpen * 150)), threshold=3)
        )
    if alpha is not None:
        out = out.convert("RGBA")
        out.putalpha(alpha)
    out.info = info
    return out


def upscale_classic(im: Image.Image, factor: int = 2) -> Image.Image:
    """2× (or 3×/4×) Lanczos resize plus light sharpening. Not AI super-resolution: it makes an
    image bigger and crisper, it does not invent detail."""
    if factor not in (2, 3, 4):
        raise JarvisError.of(ErrorCode.VALIDATION, "Upscale factor must be 2, 3 or 4.")
    if im.width * im.height * factor * factor > MAX_PIXELS:
        raise JarvisError.of(ErrorCode.RESOURCE_LIMIT, "The result would be larger than 50 MP.")
    big = im.resize((im.width * factor, im.height * factor), Image.Resampling.LANCZOS)
    alpha = big.getchannel("A") if big.mode == "RGBA" else None
    sharp = big.convert("RGB").filter(ImageFilter.UnsharpMask(radius=1.5, percent=80, threshold=2))
    if alpha is not None:
        sharp = sharp.convert("RGBA")
        sharp.putalpha(alpha)
    sharp.info = dict(im.info)
    return sharp

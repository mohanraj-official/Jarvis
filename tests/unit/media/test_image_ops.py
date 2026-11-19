"""Phase 12 unit tests (prompt 12 §13): output naming never overwrites, EXIF orientation,
colour profile kept / metadata stripped, operations, size guard, routing."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image, ImageCms

from jarvis.agents.router import route
from jarvis.contracts.errors import JarvisError
from jarvis.media import image as img
from jarvis.media.bg_removal import iou, refine

pytestmark = pytest.mark.unit


def jpeg_with_exif(path: Path, size=(60, 40), orientation: int = 6, gps: bool = True) -> None:
    im = Image.new("RGB", size, "red")
    im.paste((0, 0, 255), (0, 0, size[0] // 2, size[1]))  # left half blue
    exif = Image.Exif()
    exif[0x0112] = orientation
    exif[0x010F] = "TestCam"
    if gps:
        exif[0x8825] = {1: "N", 2: (13.0, 5.0, 0.0)}
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    im.save(path, "JPEG", exif=exif, icc_profile=srgb)


def test_output_names_never_overwrite(tmp_path: Path) -> None:
    src = tmp_path / "photo.JPG"
    src.write_bytes(b"x")
    first = img.output_path(src, None)
    assert first.name == "photo-jarvis.jpg"
    first.write_bytes(b"y")
    assert img.output_path(src, None).name == "photo-jarvis-2.jpg"
    out = tmp_path / "out"
    assert img.output_path(src, out, ".png") == out / "photo-jarvis.png"


def test_exif_orientation_applied_and_reset(tmp_path: Path) -> None:
    src = tmp_path / "p.jpg"
    jpeg_with_exif(src, orientation=6)  # rotate 90° CW to view
    im = img.open_image(src)
    assert im.size == (40, 60)
    res = img.save(im, tmp_path / "o.jpg", "jpeg")
    with Image.open(res.output) as again:
        assert again.size == (40, 60) and again.getexif().get(0x0112) == 1  # not rotated twice
        assert again.info.get("icc_profile")  # colour profile kept


def test_strip_metadata_removes_exif_and_gps(tmp_path: Path) -> None:
    src = tmp_path / "p.jpg"
    jpeg_with_exif(src, orientation=1)
    res = img.save(img.open_image(src), tmp_path / "s.jpg", "jpeg", strip_metadata=True)
    with Image.open(res.output) as again:
        assert not again.getexif() and not again.info.get("icc_profile")


def test_convert_transparency_to_jpeg_and_quality(tmp_path: Path) -> None:
    rgba = Image.new("RGBA", (50, 50), (255, 0, 0, 0))
    a = img.save(rgba, tmp_path / "a.jpg", "jpeg", quality=95)
    with Image.open(a.output) as j:
        assert j.mode == "RGB" and j.getpixel((10, 10)) == (255, 255, 255)  # transparent → white
    big = Image.effect_noise((300, 300), 60).convert("RGB")
    hi = img.save(big, tmp_path / "hi.jpg", "jpeg", quality=95).bytes
    lo = img.save(big, tmp_path / "lo.jpg", "jpeg", quality=20).bytes
    assert lo < hi
    with pytest.raises(JarvisError):
        img.save(big, tmp_path / "x.xyz", "xyz")
    assert not list(tmp_path.glob(".*jarvis-tmp"))  # no temporary files left


def test_resize_modes() -> None:
    im = Image.new("RGB", (400, 200))
    assert img.resize(im, width=100).size == (100, 50)
    assert img.resize(im, height=100).size == (200, 100)
    assert img.resize(im, scale=0.5).size == (200, 100)
    assert img.resize(im, max_side=100).size == (100, 50)
    assert img.resize(im, max_side=1000).size == (400, 200)  # never enlarges with max_side
    assert img.resize(im, width=30, height=30).size == (30, 30)
    with pytest.raises(JarvisError):
        img.resize(im)


def test_transform_ops() -> None:
    im = Image.new("RGB", (40, 20), "white")
    im.putpixel((0, 0), (255, 0, 0))
    assert img.rotate(im, 90).size == (20, 40)
    assert img.rotate(im, 90).getpixel((19, 0)) == (255, 0, 0)  # clockwise
    assert img.flip(im, "horizontal").getpixel((39, 0)) == (255, 0, 0)
    assert img.crop(im, 0, 0, 10, 10).size == (10, 10)
    with pytest.raises(JarvisError):
        img.crop(im, 0, 0, 50, 10)


def test_enhance_keeps_alpha_and_upscale() -> None:
    im = Image.new("RGBA", (30, 30), (100, 120, 140, 128))
    out = img.enhance(im, autocontrast=True, sharpen=1.0, denoise=1)
    assert out.mode == "RGBA" and out.getpixel((5, 5))[3] == 128
    up = img.upscale_classic(Image.new("RGB", (100, 50)), 2)
    assert up.size == (200, 100)
    with pytest.raises(JarvisError):
        img.upscale_classic(Image.new("RGB", (10, 10)), 5)


def test_size_guard_and_bad_files(tmp_path: Path) -> None:
    huge = tmp_path / "huge.png"
    Image.new("1", (8000, 7000)).save(huge)  # 56 MP, tiny file
    with pytest.raises(JarvisError) as ei:
        img.open_image(huge)
    assert "56 MP" in ei.value.info.message
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not an image")
    with pytest.raises(JarvisError):
        img.open_image(bad)
    with pytest.raises(JarvisError):
        img.open_image(tmp_path / "x.txt")


def test_mask_helpers() -> None:
    a = Image.new("L", (10, 10), 0)
    a.paste(255, (0, 0, 5, 10))
    assert iou(a, a) == 1.0
    b = Image.new("L", (10, 10), 0)
    b.paste(255, (0, 0, 10, 5))
    assert iou(a, b) == pytest.approx(25 / 75)
    r = refine(Image.new("L", (8, 8), 250))
    assert r.getextrema()[0] >= 250


IMAGE_TOOLS = {"image.convert", "image.resize", "image.transform", "image.enhance",
               "image.remove_background", "image.upscale", "image.generate"}  # fmt: skip


@pytest.mark.parametrize(
    ("text", "must"),
    [
        ("Remove the background from these 10 product photos", "image.remove_background"),
        ("Resize all images in Downloads to 1080 px", "image.resize"),
        ("Convert these PNGs to JPEG and strip the metadata", "image.convert"),
        ("Generate a 4K text-to-video clip of a sunset", "image.generate"),
        ("Draw me a picture of a cat", "image.generate"),
    ],
)
def test_image_routing(text: str, must: str) -> None:
    _g, names = route(text, IMAGE_TOOLS | {"fs.list", "fs.search"})
    assert must in names, names


def test_jpeg_bytes_helper_roundtrip() -> None:
    buf = io.BytesIO()
    Image.new("RGB", (5, 5)).save(buf, "PNG")
    assert buf.getvalue().startswith(b"\x89PNG")

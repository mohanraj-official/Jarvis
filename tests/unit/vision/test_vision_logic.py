"""Phase 10 unit tests (prompt 10 §13): exclusion matching and blur-rectangle maths, OCR box
scaling, image downscale, when the vision model is used, result formatting, and routing."""

from __future__ import annotations

import base64
import io
from pathlib import Path

import pytest
from PIL import Image

from jarvis.agents.router import route
from jarvis.core.config import SettingsStore
from jarvis.vision.capture import blur
from jarvis.vision.exclusions import (
    WindowInfo,
    blur_regions,
    fit_within,
    intersect,
    is_excluded,
    scale_bbox,
    to_image_rect,
)
from jarvis.vision.ocr import OcrLine, OcrResult
from jarvis.vision.service import VisionService

pytestmark = pytest.mark.unit
PROCS = ["keepass.exe", "bitwarden.exe"]
TITLES = ["Windows Security", "Net Banking"]


def win(title: str, process: str = "app.exe", rect=(0, 0, 100, 100), minimized=False) -> WindowInfo:
    return WindowInfo(1, title, process, rect, minimized)


@pytest.mark.parametrize(
    ("w", "excluded"),
    [
        (win("Passwords.kdbx - KeePass", "KeePass.exe"), True),  # process, case-insensitive
        (win("Vault", "bitwarden.exe"), True),
        (win("Windows Security", "SecHealthUI.exe"), True),
        (win("SBI Net Banking - Google Chrome", "chrome.exe"), True),  # title contains
        (win("notes.txt - Notepad", "notepad.exe"), False),
        (win("KeePass tips (blog) - Chrome", "chrome.exe"), False),  # "KeePass" not in TITLES
    ],
)
def test_exclusion_matching(w: WindowInfo, excluded: bool) -> None:
    assert is_excluded(w, PROCS, TITLES) is excluded


def test_empty_title_rules_match_nothing() -> None:
    assert not is_excluded(win("anything"), [], ["", "  "])


def test_rect_maths() -> None:
    assert intersect((0, 0, 10, 10), (5, 5, 20, 20)) == (5, 5, 10, 10)
    assert intersect((0, 0, 10, 10), (10, 0, 20, 10)) is None  # touching edges: no overlap
    # capture of the second monitor at x=1920: a window straddling both monitors
    assert to_image_rect((1800, 100, 2100, 400), (1920, 0, 3840, 1080)) == (0, 100, 180, 400)
    assert to_image_rect((0, 0, 50, 50), (1920, 0, 3840, 1080)) is None
    assert to_image_rect((100, 100, 300, 200), (0, 0, 1000, 1000), scale=0.5) == (50, 50, 150, 100)
    # negative coordinates (monitor left of the primary)
    assert to_image_rect((-500, 0, -100, 300), (-1920, 0, 0, 1080)) == (1420, 0, 1820, 300)


def test_blur_regions_skip_minimized_and_outside() -> None:
    windows = [
        win("Vault", "bitwarden.exe", (100, 100, 400, 300)),
        win("Vault 2", "bitwarden.exe", (100, 100, 400, 300), minimized=True),
        win("Far away", "keepass.exe", (5000, 0, 5100, 100)),
        win("Editor", "code.exe", (0, 0, 800, 600)),
    ]
    assert blur_regions(windows, (0, 0, 1920, 1080), PROCS, TITLES) == [
        ("Vault", (100, 100, 400, 300))
    ]


def test_blur_hides_the_pixels() -> None:
    img = Image.new("RGB", (200, 100), "white")
    for x in range(20, 80, 4):  # stripes: lots of detail
        for y in range(10, 90):
            img.putpixel((x, y), (0, 0, 0))
    before = img.crop((20, 10, 80, 90)).tobytes()
    blur(img, [(20, 10, 80, 90), (150, 0, 400, 400)])  # second rect is clipped to the image
    after = img.crop((20, 10, 80, 90))
    assert after.tobytes() != before
    lo, hi = after.convert("L").getextrema()
    assert hi - lo < 160  # stripes are gone (no pure black/white contrast left)
    assert img.getpixel((5, 5)) == (255, 255, 255)  # outside untouched


def test_scale_and_fit() -> None:
    assert scale_bbox((20, 40, 200, 30), 2.0) == (10, 20, 100, 15)
    assert fit_within(1920, 1080, 1024) == (1024, 576)
    assert fit_within(800, 600, 1024) == (800, 600)
    assert fit_within(1000, 4000, 1024) == (256, 1024)


def test_encode_downscales_to_max_side(paths) -> None:
    store = SettingsStore(paths.settings_file)
    store.load()
    svc = VisionService(
        models=None, bus=None, store=store, capabilities=None, captures_dir=paths.temp
    )  # type: ignore[arg-type]
    b64 = svc.encode(Image.new("RGB", (2400, 1350), "blue"))
    with Image.open(io.BytesIO(base64.b64decode(b64))) as im:
        assert im.size == (1024, 576) and im.format == "PNG"


@pytest.mark.parametrize(
    ("question", "ocr_text", "use_model"),
    [
        ("What is on my screen?", "x" * 500, False),  # plenty of text: OCR answers
        ("What is on my screen?", "Hi", True),  # little text: look with the model
        ("Describe this picture", "x" * 500, True),
        ("Why is this error happening?", "x" * 500, True),
        (None, "x" * 500, False),
    ],
)
def test_needs_understanding(question, ocr_text, use_model) -> None:
    assert VisionService.needs_understanding(question, ocr_text) is use_model


def test_ocr_result_format() -> None:
    r = OcrResult("a\nb", [OcrLine("a", (1, 2, 3, 4)), OcrLine("b", (5, 6, 7, 8))], "en-US", True)
    d = r.to_dict(max_lines=1)
    assert d == {
        "text": "a\nb",
        "language": "en-US",
        "lines": [{"text": "a", "bbox": [1, 2, 3, 4]}],
    }


def test_capture_ids_cannot_escape_the_folder(paths) -> None:
    from jarvis.contracts.errors import JarvisError

    store = SettingsStore(paths.settings_file)
    store.load()
    svc = VisionService(None, None, store, None, paths.temp / "captures")  # type: ignore[arg-type]
    for bad in ("../settings", "a/b", "..", "x.png"):
        with pytest.raises(JarvisError):
            svc.path_of(bad)


def test_purge_deletes_old_captures(paths) -> None:
    import os
    import time

    store = SettingsStore(paths.settings_file)
    store.load()
    d = paths.temp / "captures"
    d.mkdir(parents=True)
    svc = VisionService(None, None, store, None, d)  # type: ignore[arg-type]
    old, new = d / "old.png", d / "new.png"
    old.write_bytes(b"x")
    new.write_bytes(b"y")
    os.utime(old, (time.time() - 2 * 3600,) * 2)
    assert svc.purge() == 1 and not old.exists() and new.exists()


SCREEN_TOOLS = {"screen.what_is_here", "screen.ocr", "screen.capture", "image.describe"}


@pytest.mark.parametrize(
    "text",
    ["What's on my screen?", "Read the error message on this window", "Describe this picture",
     "Take a screenshot", "What does this image show?"],
)  # fmt: skip
def test_screen_requests_get_screen_tools(text: str) -> None:
    _g, names = route(text, SCREEN_TOOLS)
    assert set(names) >= SCREEN_TOOLS, names


def test_plain_chat_gets_no_screen_tools() -> None:
    assert route("What is the capital of France?", SCREEN_TOOLS) == ([], [])


def test_fixture_images_exist() -> None:
    folder = Path(__file__).resolve().parents[2] / "fixtures" / "images"
    assert {p.name for p in folder.glob("*.png")} >= {
        "error_dialog.png", "invoice.png", "tiny_text.png", "house_drawing.png"
    }  # fmt: skip

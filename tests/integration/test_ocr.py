"""Phase 10 integration tests (prompt 10 §14): Windows OCR accuracy on synthetic fixtures, the
vision service (capture → OCR → vision model) with the capture replaced by a fixture image,
and the real vision model on fixture images (live_ollama)."""

from __future__ import annotations

import asyncio
import difflib
from pathlib import Path

import pytest
from PIL import Image

from jarvis.core.capabilities import CapabilityRegistry
from jarvis.core.config import SettingsStore
from jarvis.core.events import EventBus
from jarvis.vision import capture as cap_mod
from jarvis.vision import ocr
from jarvis.vision.service import Described, VisionService

pytestmark = pytest.mark.integration
FIX = Path(__file__).resolve().parents[1] / "fixtures" / "images"
needs_ocr = pytest.mark.skipif(not ocr.languages(), reason="no Windows OCR language installed")

EXPECTED = {
    "error_dialog.png": "Visual Studio Code\nError\nModuleNotFoundError: No module named 'pandas'\nRun: pip install pandas",
    "invoice.png": "INVOICE 2026-0417\nBilled to: Mohan Stores, Chennai\nDate: 19 November 2026\nTotal due: 586.00 INR\nPay within 15 days.",
    "tiny_text.png": "Battery saver is on until 20%\nWi-Fi: JARVIS-Home (connected)\nUpdates available: 3",
}


def similarity(expected: str, got: str) -> float:
    """Share of expected lines found (fuzzily) in the OCR text."""
    lines = [ln for ln in expected.splitlines() if ln.strip()]
    got_lines = got.splitlines()
    score = 0.0
    for ln in lines:
        score += max((difflib.SequenceMatcher(None, ln, g).ratio() for g in got_lines), default=0)
    return score / len(lines)


@needs_ocr
@pytest.mark.parametrize("name", list(EXPECTED))
async def test_ocr_accuracy_on_fixtures(name: str) -> None:
    r = await ocr.recognize(Image.open(FIX / name))
    assert similarity(EXPECTED[name], r.text) >= 0.9, r.text
    assert r.language.startswith("en")
    for ln in r.lines:  # boxes are in original image pixels
        x, y, w, _h = ln.bbox
        assert x >= 0 and y >= 0 and x + w <= Image.open(FIX / name).width + 2


@needs_ocr
async def test_ocr_finds_nothing_in_a_picture_without_text() -> None:
    r = await ocr.recognize(Image.open(FIX / "house_drawing.png"))
    assert r.text.strip() == ""


@needs_ocr
async def test_upscaling_keeps_boxes_in_original_pixels() -> None:
    img = Image.open(FIX / "tiny_text.png")
    up = await ocr.recognize(img, upscale_below_px=1600)
    plain = await ocr.recognize(img, upscale_below_px=0)
    assert up.upscaled and not plain.upscaled
    a, b = up.lines[0].bbox, plain.lines[0].bbox
    assert abs(a[0] - b[0]) <= 3 and abs(a[1] - b[1]) <= 3 and abs(a[2] - b[2]) <= 6


# -- service with a fixture instead of the real screen ------------------------------------------------
class FakeModels:
    class settings:
        class profiles:
            vision = "fake-vl"

    def __init__(self) -> None:
        self.calls = 0


@pytest.fixture
def svc(paths, monkeypatch):
    bus = EventBus()
    store = SettingsStore(paths.settings_file)
    store.load()
    s = VisionService(FakeModels(), bus, store, CapabilityRegistry(bus), paths.temp / "captures")  # type: ignore[arg-type]
    s.events = []
    bus.subscribe("screen.captured", lambda ev: s.events.append(ev.payload))

    def fake_capture(target, **kw):
        name = "house_drawing.png" if kw.get("window_title") == "drawing" else "error_dialog.png"
        return cap_mod.Capture(Image.open(FIX / name).convert("RGB"), (0, 0, 900, 520),
                               f"window: {kw.get('window_title')}" if target == "window" else "screen", [])  # fmt: skip

    monkeypatch.setattr(cap_mod, "capture", fake_capture)

    async def fake_describe(image, question=None):
        s.models.calls += 1
        return Described("A drawing of a house.", "fake-vl", 1.0, 100)

    s.describe = fake_describe  # type: ignore[method-assign]
    return s


@needs_ocr
async def test_what_is_here_uses_ocr_and_the_model_only_when_needed(svc) -> None:
    bus_loop = asyncio.get_running_loop()
    svc.bus.attach_loop(bus_loop)
    r = await svc.what_is_here("What is on my screen?")
    assert "pandas" in r.ocr_text and r.description is None  # enough text: no model call
    assert svc.models.calls == 0 and set(r.seconds) == {"capture", "ocr"}
    r2 = await svc.what_is_here("What is on my screen?", target="window", window_title="drawing")
    assert r2.ocr_text == "" and r2.description == "A drawing of a house."
    assert svc.models.calls == 1
    r3 = await svc.what_is_here("Why is this error happening?")
    assert r3.description and svc.models.calls == 2
    await asyncio.sleep(0.05)
    assert len(svc.events) == 3 and svc.events[0]["initiated_by"] == "assistant"
    assert (svc.dir / f"{r.capture_id}.png").is_file()  # kept for an hour


# -- real vision model ------------------------------------------------------------------------------------
@pytest.mark.live_ollama
@pytest.mark.slow
async def test_live_vision_model_reads_fixture_images(paths) -> None:
    from jarvis.brain.catalog import load_catalog
    from jarvis.brain.model_manager import ModelManager
    from jarvis.brain.providers.fake import FakeRuntime
    from jarvis.brain.providers.ollama import OllamaProvider
    from jarvis.data.db import Database
    from jarvis.data.migrate import migrate
    from jarvis.data.repos.models import ModelRepository
    from jarvis.tasks.manager import TaskManager

    provider = OllamaProvider()
    health = await provider.health()
    names = {m.name for m in await provider.list_models()} if health.status == "running" else set()
    if "qwen3-vl:2b-instruct" not in names:
        await provider.aclose()
        pytest.skip("Ollama is not running or qwen3-vl:2b-instruct is not installed")
    bus = EventBus()
    bus.attach_loop(asyncio.get_running_loop())
    store = SettingsStore(paths.settings_file)
    store.load()
    store.update({"models": {"profiles": {"vision": "qwen3-vl:2b-instruct"}}})
    migrate(paths.database_file, paths.backups)
    db = Database(paths.database_file)
    await db.open()
    caps = CapabilityRegistry(bus)
    tasks = TaskManager(bus, None)
    catalog = load_catalog(Path(__file__).resolve().parents[2] / "config" / "model_catalog.toml")
    mm = ModelManager(provider, FakeRuntime("running"), catalog, ModelRepository(db), tasks, store,
                      caps, bus, paths.models)  # fmt: skip
    await mm.refresh()
    svc = VisionService(mm, bus, store, caps, paths.temp / "captures")
    try:
        d = await svc.describe(
            Image.open(FIX / "error_dialog.png"), "What error is shown and how do I fix it?"
        )
        print(f"\nvision model: error dialog in {d.seconds} s ({d.prompt_tokens} prompt tokens)")
        assert "pandas" in d.text.lower()
        d2 = await svc.describe(Image.open(FIX / "invoice.png"), "What is the total due?")
        print(f"vision model: invoice in {d2.seconds} s")
        assert "586" in d2.text
        await svc.sync_capability()
        assert caps.get("vision").status.value == "available"
    finally:
        await provider.aclose()
        await db.close()

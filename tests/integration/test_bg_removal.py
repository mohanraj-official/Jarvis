"""Phase 12 integration tests (prompt 12 §14): background removal quality on the synthetic
product fixtures (IoU vs. the exact masks), SC-13 (10 photos as one batch: progress, outputs next
to the originals with the -jarvis suffix, cancel), the write-permission precheck, the ComfyUI
connector against a mock server, and SC-20 (honest "not on this hardware")."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

import httpx
import pytest
from PIL import Image

from jarvis.contracts.errors import ErrorCode, JarvisError
from jarvis.contracts.tools import ExecutionContext
from jarvis.core.paths import resolve_paths
from jarvis.integrations.comfyui import ComfyUI
from jarvis.media.bg_removal import BackgroundRemover, iou
from jarvis.tasks.cancel import CancelToken
from jarvis.tools.builtin.image import (
    BgArgs,
    ConvertArgs,
    GenerateArgs,
    ImageConvert,
    ImageGenerate,
    ImageRemoveBackground,
)

pytestmark = pytest.mark.integration
FIX = Path(__file__).resolve().parents[1] / "fixtures" / "images" / "products"
MODEL = resolve_paths().models / "image" / "bg" / "isnet-general-use.onnx"
needs_model = pytest.mark.skipif(
    not MODEL.is_file(), reason="background-removal model not downloaded"
)


@pytest.fixture(scope="module")
def remover():
    return BackgroundRemover(MODEL)


@pytest.fixture
def photos(tmp_path: Path) -> list[Path]:
    out = []
    for i in range(10):
        src = FIX / f"product_{i:02d}.jpg"
        dst = tmp_path / src.name
        shutil.copy(src, dst)
        out.append(dst)
    return out


@needs_model
def test_mask_quality_on_fixtures(remover) -> None:
    scores = [iou(remover.mask(Image.open(FIX / f"product_{i:02d}.jpg")), Image.open(FIX / f"product_{i:02d}_mask.png"))
              for i in range(10)]  # fmt: skip
    assert min(scores) >= 0.95, scores


class Progress:
    def __init__(self) -> None:
        self.events: list[tuple] = []

    def __call__(self, frac, msg) -> None:
        self.events.append((frac, msg))


@needs_model
async def test_sc13_ten_photos_batch(remover, photos) -> None:
    tool = ImageRemoveBackground(remover)
    prog = Progress()
    ctx = ExecutionContext(progress=prog)
    args = BgArgs(paths=[str(p) for p in photos], format="png")
    preview = await tool.preview(args, ctx)
    assert len(preview.items) == 10 and preview.items[0].target.endswith("product_00-jarvis.png")
    out = await tool.run(args, ctx)
    assert len(out.outputs) == 10 and not out.skipped
    for src, res in zip(photos, out.outputs, strict=True):
        assert res == str(src.with_name(src.stem + "-jarvis.png"))
        with Image.open(res) as im:
            assert im.mode == "RGBA" and im.getchannel("A").getextrema() == (0, 255)
        assert src.exists()  # original untouched
    fracs = [f for f, _ in prog.events if f is not None]
    assert fracs[0] == 0 and fracs[-1] == 1.0 and fracs == sorted(fracs)
    again = await tool.run(args, ctx)  # second run never overwrites
    assert again.outputs[0].endswith("product_00-jarvis-2.png")


@needs_model
async def test_batch_can_be_cancelled(remover, photos) -> None:
    tool = ImageRemoveBackground(remover)
    token = CancelToken()
    seen = []

    def progress(frac, msg) -> None:
        seen.append(msg)
        if len(seen) == 3:
            token.cancel()

    with pytest.raises(asyncio.CancelledError):
        await tool.run(
            BgArgs(paths=[str(p) for p in photos]),
            ExecutionContext(progress=progress, cancel=token),
        )
    made = list(photos[0].parent.glob("*-jarvis.png"))
    assert 1 <= len(made) <= 3


async def test_outputs_next_to_originals_need_write_access(tmp_path, photos) -> None:
    class Guard:
        def check(self, raw, access):
            class C:
                verdict = "outside" if access == "write" else "inside"
                reason = "read-only location"

            return C()

    tool = ImageConvert(None, None, Guard())
    with pytest.raises(JarvisError) as ei:
        await tool.precheck(ConvertArgs(paths=[str(photos[0])]), ExecutionContext())
    assert ei.value.info.code == ErrorCode.PERMISSION_DENIED
    await tool.precheck(
        ConvertArgs(paths=[str(photos[0])], output_dir=str(tmp_path / "out")), ExecutionContext()
    )


async def test_convert_batch_skips_broken_files(tmp_path, photos) -> None:
    bad = tmp_path / "broken.jpg"
    bad.write_bytes(b"nope")
    out = await ImageConvert().run(ConvertArgs(paths=[str(photos[0]), str(bad)], format="webp", quality=60),
                                   ExecutionContext())  # fmt: skip
    assert (
        len(out.outputs) == 1
        and out.outputs[0].endswith(".webp")
        and "broken.jpg" in out.skipped[0]
    )


# -- generation: ComfyUI (mock) and SC-20 -------------------------------------------------------------
def comfy_server(state: dict):
    png = Image.new("RGB", (8, 8), "purple")
    import io

    buf = io.BytesIO()
    png.save(buf, "PNG")

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.host == "127.0.0.1"
        p = req.url.path
        if p == "/system_stats":
            return httpx.Response(200, json={"system": {"os": "nt"}})
        if p == "/object_info/CheckpointLoaderSimple":
            return httpx.Response(
                200,
                json={
                    "CheckpointLoaderSimple": {
                        "input": {"required": {"ckpt_name": [["sd15.safetensors"]]}}
                    }
                },
            )
        if p == "/prompt":
            state["graph"] = __import__("json").loads(req.content)["prompt"]
            return httpx.Response(200, json={"prompt_id": "p1"})
        if p == "/history/p1":
            state["polls"] = state.get("polls", 0) + 1
            if state["polls"] < 2:
                return httpx.Response(200, json={})
            return httpx.Response(
                200,
                json={
                    "p1": {
                        "outputs": {
                            "9": {
                                "images": [
                                    {"filename": "jarvis_1.png", "subfolder": "", "type": "output"}
                                ]
                            }
                        }
                    }
                },
            )
        if p == "/view":
            return httpx.Response(200, content=buf.getvalue())
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def test_comfyui_generate_with_mock(tmp_path) -> None:
    state: dict = {}
    comfy = ComfyUI(transport=comfy_server(state))
    tool = ImageGenerate(comfy)
    args = GenerateArgs(prompt="a purple square", output_dir=str(tmp_path))
    await tool.precheck(args, ExecutionContext())
    out = await tool.run(args, ExecutionContext())
    assert Path(out.output).read_bytes().startswith(b"\x89PNG") and out.backend == "ComfyUI"
    assert state["graph"]["4"]["inputs"]["ckpt_name"] == "sd15.safetensors"
    assert state["graph"]["6"]["inputs"]["text"] == "a purple square"
    with pytest.raises(ValueError):
        ComfyUI("http://example.com:8188")  # only this computer


async def test_sc20_generation_unavailable_is_honest() -> None:
    def down(req):
        raise httpx.ConnectError("refused")

    tool = ImageGenerate(ComfyUI(transport=httpx.MockTransport(down)))
    with pytest.raises(JarvisError) as ei:
        await tool.precheck(
            GenerateArgs(prompt="4K text-to-video of a sunset", output_dir="C:/x"),
            ExecutionContext(),
        )
    msg = ei.value.info.message
    assert ei.value.info.code == ErrorCode.UNAVAILABLE
    assert "video" in msg and "not possible on this hardware" in msg and "ComfyUI" in msg

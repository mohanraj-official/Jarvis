"""Optional ComfyUI connector (FR-IMG-006). JARVIS never installs or starts ComfyUI: if the user
runs it themselves on ``http://127.0.0.1:8188``, ``image.generate`` can submit a basic
text-to-image workflow to it and save the result locally. Otherwise it says honestly that it is
not detected. Only the loopback address is ever contacted.
"""

from __future__ import annotations

import asyncio
import random
from typing import Any

import httpx

from jarvis.contracts.errors import ErrorCode, JarvisError

URL = "http://127.0.0.1:8188"


def workflow(
    checkpoint: str, prompt: str, negative: str, width: int, height: int, steps: int, seed: int
) -> dict:
    """ComfyUI's standard text-to-image graph (API format)."""
    return {
        "3": {"class_type": "KSampler", "inputs": {"seed": seed, "steps": steps, "cfg": 7.0, "sampler_name": "euler",
              "scheduler": "normal", "denoise": 1.0, "model": ["4", 0], "positive": ["6", 0],
              "negative": ["7", 0], "latent_image": ["5", 0]}},
        "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}},
        "5": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["4", 1]}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
        "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "jarvis", "images": ["8", 0]}},
    }  # fmt: skip


class ComfyUI:
    def __init__(self, url: str = URL, transport: httpx.AsyncBaseTransport | None = None) -> None:
        if not url.startswith(("http://127.0.0.1:", "http://localhost:")):
            raise ValueError("ComfyUI is only contacted on this computer (loopback).")
        self.url = url
        self._transport = transport

    def _client(self, timeout: float = 10) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.url, timeout=timeout, transport=self._transport)

    async def detect(self) -> dict[str, Any] | None:
        try:
            async with self._client(3) as c:
                r = await c.get("/system_stats")
            if r.status_code == 200:
                return r.json()
        except (httpx.HTTPError, ValueError):
            pass
        return None

    async def checkpoints(self) -> list[str]:
        async with self._client() as c:
            r = await c.get("/object_info/CheckpointLoaderSimple")
        r.raise_for_status()
        info = r.json()["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]
        return list(info)

    async def generate(self, prompt: str, *, width: int = 512, height: int = 512, steps: int = 20,
                       negative: str = "blurry, low quality", timeout_s: float = 900, progress=None) -> bytes:  # fmt: skip
        if await self.detect() is None:
            raise JarvisError.of(ErrorCode.UNAVAILABLE, "ComfyUI is not running on this computer.")
        ckpts = await self.checkpoints()
        if not ckpts:
            raise JarvisError.of(
                ErrorCode.UNAVAILABLE, "ComfyUI has no checkpoint (model) installed."
            )
        graph = workflow(
            ckpts[0],
            prompt,
            negative,
            width,
            height,
            steps,
            random.randint(0, 2**31 - 1),  # noqa: S311 (image seed)
        )
        async with self._client(30) as c:
            r = await c.post("/prompt", json={"prompt": graph, "client_id": "jarvis"})
            if r.status_code != 200:
                raise JarvisError.of(
                    ErrorCode.EXTERNAL, f"ComfyUI refused the job ({r.status_code})."
                )
            pid = r.json()["prompt_id"]
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout_s
            while loop.time() < deadline:
                h = (await c.get(f"/history/{pid}")).json()
                if pid in h:
                    outs = h[pid].get("outputs", {})
                    for node in outs.values():
                        for img in node.get("images", []):
                            v = await c.get("/view", params={"filename": img["filename"],
                                                             "subfolder": img.get("subfolder", ""),
                                                             "type": img.get("type", "output")})  # fmt: skip
                            v.raise_for_status()
                            return v.content
                    raise JarvisError.of(ErrorCode.EXTERNAL, "ComfyUI finished without an image.")
                if progress:
                    progress(None, f"ComfyUI is generating with {ckpts[0]}")
                await asyncio.sleep(1.0)
        raise JarvisError.of(ErrorCode.TIMEOUT, "ComfyUI did not finish in time.")

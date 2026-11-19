"""Generates the synthetic "product photo" fixtures for background-removal tests (SC-13):
an object with shading and a soft shadow on a varied background, plus its exact mask.
Run: uv run python tests/fixtures/images/make_products.py  (deterministic)."""

from __future__ import annotations

import math
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parent / "products"
W, H = 640, 480


def background(rng: random.Random) -> Image.Image:
    a = tuple(rng.randint(170, 250) for _ in range(3))
    b = tuple(rng.randint(120, 220) for _ in range(3))
    bg = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(bg)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(a[i] * (1 - t) + b[i] * t) for i in range(3)))
    return bg


def shape(kind: int, rng: random.Random) -> list[tuple[float, float]]:
    cx, cy = W / 2 + rng.randint(-60, 60), H / 2 + rng.randint(-30, 30)
    if kind == 0:  # bottle
        return [
            (cx - 50, cy + 150),
            (cx + 50, cy + 150),
            (cx + 50, cy - 40),
            (cx + 18, cy - 90),
            (cx + 18, cy - 150),
            (cx - 18, cy - 150),
            (cx - 18, cy - 90),
            (cx - 50, cy - 40),
        ]
    if kind == 1:  # mug body (handle drawn separately)
        return [(cx - 80, cy - 100), (cx + 60, cy - 100), (cx + 60, cy + 110), (cx - 80, cy + 110)]
    if kind == 2:  # shoe-like
        return [
            (cx - 170, cy + 60),
            (cx + 170, cy + 60),
            (cx + 170, cy + 20),
            (cx + 40, cy - 10),
            (cx - 20, cy - 80),
            (cx - 120, cy - 80),
            (cx - 170, cy - 10),
        ]
    n = 7 + kind  # a blob
    r = 140
    return [
        (
            cx + r * (0.8 + 0.2 * math.sin(i * 3)) * math.cos(2 * math.pi * i / n),
            cy + r * (0.8 + 0.2 * math.cos(i * 2)) * math.sin(2 * math.pi * i / n),
        )
        for i in range(n)
    ]


def make(i: int) -> None:
    rng = random.Random(1000 + i)
    kind = i % 5
    bg = background(rng)
    pts = shape(kind, rng)
    mask = Image.new("L", (W, H), 0)
    md = ImageDraw.Draw(mask)
    md.polygon(pts, fill=255)
    if kind == 1:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        md.ellipse(
            [
                max(xs) - 20,
                (min(ys) + max(ys)) / 2 - 60,
                max(xs) + 60,
                (min(ys) + max(ys)) / 2 + 60,
            ],
            outline=255,
            width=22,
        )
    shadow = mask.filter(ImageFilter.GaussianBlur(14)).point(lambda v: int(v * 0.35))
    off = Image.new("L", (W, H), 0)
    off.paste(shadow, (14, 18))
    dark = Image.new("RGB", (W, H), (40, 40, 40))
    bg = Image.composite(dark, bg, off)
    color = tuple(rng.randint(20, 200) for _ in range(3))
    obj = Image.new("RGB", (W, H), color)
    od = ImageDraw.Draw(obj)
    for x in range(W):  # cylindrical shading
        f = 0.6 + 0.6 * math.sin(math.pi * x / W)
        od.line([(x, 0), (x, H)], fill=tuple(min(255, int(c * f)) for c in color))
    photo = Image.composite(obj, bg, mask)
    OUT.mkdir(parents=True, exist_ok=True)
    photo.save(OUT / f"product_{i:02d}.jpg", quality=92)
    mask.save(OUT / f"product_{i:02d}_mask.png")


if __name__ == "__main__":
    for i in range(10):
        make(i)
    print("10 fixtures written to", OUT)

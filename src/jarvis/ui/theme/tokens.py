"""Design tokens (docs/13 §2). Every colour, size and duration used by the UI comes from here."""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Literal

ThemeName = Literal["dark", "light"]


@dataclass(frozen=True)
class Palette:
    name: str
    bg_app: str
    bg_surface: str
    bg_elevated: str
    bg_hover: str
    bg_pressed: str
    bg_input: str
    border_subtle: str
    border_strong: str
    text_primary: str
    text_secondary: str
    text_muted: str
    text_disabled: str
    accent: str
    accent_fill: str
    accent_hover: str
    accent_pressed: str
    accent_fg: str
    accent_soft: str
    success: str
    warning: str
    danger: str
    info: str
    success_soft: str
    warning_soft: str
    danger_soft: str
    info_soft: str
    listening: str
    focus_ring: str
    scrim: str

    def as_dict(self) -> dict[str, str]:
        return {f.name: getattr(self, f.name) for f in fields(self) if f.name != "name"}


DARK = Palette(
    name="dark",
    bg_app="#0E1013",
    bg_surface="#15181D",
    bg_elevated="#1C2027",
    bg_hover="#232833",
    bg_pressed="#2A303C",
    bg_input="#111418",
    border_subtle="#262B34",
    border_strong="#3A414E",
    text_primary="#E8EAED",
    text_secondary="#A3A9B4",
    text_muted="#8A919C",
    text_disabled="#5A606B",
    accent="#4C8DFF",
    accent_fill="#2F6FE4",
    accent_hover="#3366D6",
    accent_pressed="#2A58BD",
    accent_fg="#FFFFFF",
    accent_soft="#1B2A45",
    success="#3FB97A",
    warning="#E3A33B",
    danger="#F06A62",
    info="#58A6FF",
    success_soft="#16301F",
    warning_soft="#33280F",
    danger_soft="#3A1A19",
    info_soft="#14273F",
    listening="#F06A62",
    focus_ring="#6AA0FF",
    scrim="#000000",
)

LIGHT = Palette(
    name="light",
    bg_app="#F6F7F9",
    bg_surface="#FFFFFF",
    bg_elevated="#FFFFFF",
    bg_hover="#EEF0F4",
    bg_pressed="#E3E6EC",
    bg_input="#FFFFFF",
    border_subtle="#E2E5EA",
    border_strong="#C9CED6",
    text_primary="#16181C",
    text_secondary="#4E5562",
    text_muted="#666D7A",
    text_disabled="#A2A8B2",
    accent="#2A64D2",
    accent_fill="#2A64D2",
    accent_hover="#2357BC",
    accent_pressed="#1D4BA3",
    accent_fg="#FFFFFF",
    accent_soft="#E5EEFD",
    success="#17744A",
    warning="#8A5A10",
    danger="#B3302C",
    info="#255FCC",
    success_soft="#E3F4EA",
    warning_soft="#FBF0DC",
    danger_soft="#FBE6E5",
    info_soft="#E5EEFD",
    listening="#B3302C",
    focus_ring="#2A64D2",
    scrim="#000000",
)

PALETTES: dict[str, Palette] = {"dark": DARK, "light": LIGHT}


def palette(name: str) -> Palette:
    return PALETTES.get(name, DARK)


# Spacing scale (px, before DPI scaling — Qt applies device pixel ratio itself)
SPACE_1, SPACE_2, SPACE_3, SPACE_4, SPACE_5, SPACE_6, SPACE_8, SPACE_10 = (4, 8, 12, 16, 20, 24, 32, 40)  # noqa: E501  # fmt: skip

RADIUS_CONTROL = 6
RADIUS_CARD = 10
RADIUS_FLOATING = 14
RADIUS_PILL = 999

FONT_FAMILY = ["Segoe UI Variable Text", "Segoe UI", "Arial"]
FONT_FAMILY_DISPLAY = ["Segoe UI Variable Display", "Segoe UI", "Arial"]
FONT_MONO = ["Cascadia Mono", "Consolas", "Courier New"]
FONT_XS, FONT_SM, FONT_BODY, FONT_MD, FONT_LG, FONT_XL, FONT_XXL = 11, 12, 13, 15, 18, 22, 28

MOTION_FAST_MS = 120
MOTION_PANEL_MS = 180
MOTION_WINDOW_MS = 240

SIDEBAR_WIDTH = 220
SIDEBAR_COLLAPSED_WIDTH = 60
HEADER_HEIGHT = 56
MAIN_DEFAULT_SIZE = (1200, 780)
MAIN_MIN_SIZE = (900, 600)
FLOATING_DEFAULT_SIZE = (420, 560)
FLOATING_MIN_SIZE = (360, 420)
CONTENT_MAX_WIDTH = 920

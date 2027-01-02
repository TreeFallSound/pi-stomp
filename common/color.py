# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of pi-stomp.
#
# pi-stomp is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# pi-stomp is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with pi-stomp.  If not, see <https://www.gnu.org/licenses/>.

"""Color types shared across the codebase."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from uilib.paint import ColorLike

ColorRGB = tuple[int, int, int]

SELECT_COLOR: ColorRGB = (255, 255, 0)

# Background of a Bypass or Mute button while it is on.
BUTTON_ON_COLOR: ColorRGB = (173, 62, 0)

# ── Plugin category colors ─────────────────────────────────────────────
# One map for each surface. The accent map drives dialog borders and tinting,
# where no category should look much brighter than another; the tile map
# drives on-screen plugin tiles (brighter for the 320x240 LCD); the LED map
# drives the strip.

ACCENT_DEFAULT_COLOR: ColorRGB = (80, 80, 80)

ACCENT_UNKNOWN_COLOR: ColorRGB = (107, 107, 107)

ACCENT_CATEGORY_COLORS: dict[str, ColorRGB] = {
    "Delay": (199, 21, 133),
    "Distortion": (0, 176, 0),
    "Dynamics": (200, 80, 0),
    "Filter": (170, 140, 0),
    "Generator": (130, 72, 200),
    "Midiutility": (149, 149, 149),
    "Modulator": (63, 82, 255),
    "NAM": (187, 144, 0),
    "Reverb": (20, 140, 180),
    "Simulator": (160, 86, 38),
    "Spacial": (128, 128, 128),
    "Spectral": (230, 0, 0),
    "Utility": (149, 149, 149),
}

# Where the LED strip needs a purer or stronger color than the LCD's accent.
LED_CATEGORY_COLORS: dict[str, ColorRGB] = ACCENT_CATEGORY_COLORS | {
    "Generator": (75, 0, 130),
    "Midiutility": (200, 200, 200),
    "Modulator": (50, 50, 255),
    "NAM": (224, 179, 0),
    "Simulator": (139, 69, 19),
    "Utility": (200, 200, 200),
}

TILE_DEFAULT_COLOR: ColorRGB = (192, 192, 192)  # "Silver"

TILE_CATEGORY_COLORS: dict[str, ColorRGB] = {
    "Delay": (199, 21, 133),
    "Distortion": (0, 255, 0),
    "Dynamics": (255, 69, 0),
    "Filter": (205, 133, 40),
    "Generator": (75, 0, 130),
    "Midiutility": (128, 128, 128),
    "Modulator": (50, 50, 255),
    "NAM": (224, 179, 0),
    "Reverb": (20, 160, 255),
    "Simulator": (139, 69, 19),
    "Spacial": (128, 128, 128),
    "Spectral": (255, 0, 0),
    "Utility": (128, 128, 128),
}


def accent_color_for(category: str | None) -> ColorRGB:
    """Dialog-accent color for *category*. Without one, the dimmer color of an unassigned control."""
    if category is None:
        return ACCENT_DEFAULT_COLOR
    return ACCENT_CATEGORY_COLORS.get(category, ACCENT_UNKNOWN_COLOR)


def led_color_for(category: str | None) -> ColorRGB:
    """LED-strip color for *category*, falling back to ACCENT_DEFAULT_COLOR."""
    if category is None:
        return ACCENT_DEFAULT_COLOR
    return LED_CATEGORY_COLORS.get(category, ACCENT_DEFAULT_COLOR)


def tile_color_for(category: str | None) -> ColorRGB:
    """LCD tile-fill color for *category*, falling back to TILE_DEFAULT_COLOR."""
    if category is None:
        return TILE_DEFAULT_COLOR
    return TILE_CATEGORY_COLORS.get(category, TILE_DEFAULT_COLOR)


@dataclass(frozen=True)
class RectBorder:
    """Per-side border colors.

    Each side is optional. A ``None`` side is omitted from the rendered
    border. Corner arcs take the color of the meeting horizontal edge —
    top for the top corners, bottom for the bottom corners — falling back
    to the vertical edge if the horizontal is unset.

    Colors are typed as ``ColorLike`` so callers can pass through 4-tuples
    (RGBA) when targeting alpha-aware surfaces; the actual renderer only
    consumes RGB but accepts the wider type for symmetry with paint.py.
    """

    top: "ColorLike | None" = None
    right: "ColorLike | None" = None
    bottom: "ColorLike | None" = None
    left: "ColorLike | None" = None

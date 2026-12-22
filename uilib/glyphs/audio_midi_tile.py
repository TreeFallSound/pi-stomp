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

"""Procedural toolbar-tile glyphs for the Audio & MIDI menu.

Three states of the toolbar tile that opens the Audio & MIDI menu. A
4-bar EQ silhouette (each bar 2px wide with a 2px gap; bar heights
6/14/16/8 px from left so the nominal glyph reads as the familiar EQ
icon) and the muted/rolling states are its visible mutations:

- ``nominal``   — blue EQ bars (idle, transport stopped).
- ``muted``     — red bars with a diagonal slash — the universal mute glyph.
- ``rolling``   — blue bars with a play-triangle overlay — transport is rolling.
- ``metronome`` — blue trapezoid body with a pendulum arm — metronome is enabled
                  and transport is rolling (replaces the EQ-bar silhouette entirely
                  so the icon is instantly recognisable as a click source).

The play-triangle and metronome body are analytically anti-aliased with a 1.5px
black outline, mirroring ``paint_circle_handle``'s eraser/fill construction
(coloured fill pasted first, black band pasted on top — the exposed rim reads as
the outline). Other primitives use the jaggie pixel look to stay close to the
original ``eq_blue.png`` silhouette.

Rendered at 16×16 with ``pygame.SRCALPHA`` and cached per state. The LCD's
``update_audio_midi_tile()`` swaps these into ``w_eq`` based on the handler's
``jack_mute`` / ``transport_rolling`` / ``metronome.enabled`` state.
``draw_tools()`` seeds the tile with the nominal glyph so the procedural
pipeline owns the surface from t=0.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

import numpy as np
import pygame

from uilib.glyphs.polygon import polygon_masks as _polygon_masks


State = Literal["nominal", "muted", "rolling", "metronome"]

_SIZE = 16
# Same blue as the toolbar image; same red as a footswitch-toggled mute.
_NOMINAL_COLOR = (90, 160, 230)
_MUTED_COLOR = (210, 60, 40)
_TRIANGLE_FILL_WHITE = (235, 235, 235)
_ERASER_COLOR = (0, 0, 0)

# Bar geometry — four equal-width columns, each 2px wide with 2px gap, centred
# horizontally. Bar heights (top-down) trace the familiar EQ-bar silhouette so the
# nominal glyph remains visually identical to the shipped PNG.
_BAR_W = 2
_BAR_GAP = 2
_BAR_HEIGHTS = (6, 14, 16, 8)
_BAR_BASELINE = 16

# Play-triangle in the upper-right corner — conventional "transport rolling" mark.
# Sized so the 1.5px black outline still leaves a clearly-triangular fill — a
# smaller triangle collapses to a "flag" once the eraser dilation eats both edges.
_PLAY_VERTICES: tuple[tuple[float, float], tuple[float, float], tuple[float, float]] = (
    (8.5, 0.5),
    (15.5, 6.0),
    (8.5, 11.5),
)

# Metronome body — isosceles trapezoid rendered as a plain filled polygon
# (no AA outline; dilated edge-to-edge to compensate).  The body occupies
# y=4..15, full-canvas-width at the base tapering to 6px at the top.
_METRONOME_BODY_PTS: tuple[tuple[int, int], ...] = (
    (0, 15),   # bottom-left  (full canvas width at base)
    (15, 15),  # bottom-right
    (11, 4),   # top-right    (6px wide at top, centred on x=8)
    (5, 4),    # top-left
)
# Pendulum arm — represented as a thin 2px-wide rectangle so the same
# _polygon_masks AA+outline construction as the play-triangle applies.
# Fulcrum at (8, 13): x-centre of the tile, ~80% down the body height
# (body spans y=4..15 → 80% = y≈13), 2px above the base.
# Tip at (12, 1): arm swings right at ~18° from vertical.
#
# Perpendicular half-width 1.0px → 2px total arm thickness.
# dx=4, dy=-12, len=√160≈12.649  →  perp unit = (12/len, 4/len)
_PENDULUM_VERTICES: tuple[tuple[float, float], ...] = (
    (8.949, 13.316),   # fulcrum + perp
    (12.949,  1.316),  # tip    + perp
    (11.051,  0.684),  # tip    - perp
    ( 7.051, 12.684),  # fulcrum - perp
)


def _bar_x(i: int) -> int:
    # Centre the 4-bar block (4*2 + 3*2 = 14 px) within the 16-wide glyph.
    return 1 + i * (_BAR_W + _BAR_GAP)


def _draw_bars(surf: pygame.Surface, color: tuple[int, int, int]) -> None:
    for i, h in enumerate(_BAR_HEIGHTS):
        x = _bar_x(i)
        y = _BAR_BASELINE - h
        surf.fill(color, rect=pygame.Rect(x, y, _BAR_W, h))


def _draw_slash(surf: pygame.Surface, color: tuple[int, int, int]) -> None:
    # Diagonal slash corner-to-corner, 2px thick (drawn as two offset lines).
    for off in range(2):
        pygame.draw.line(surf, color, (1 + off, 1), (_SIZE - 2, _SIZE - 2 - off), width=1)
        pygame.draw.line(surf, color, (1, 1 + off), (_SIZE - 2 - off, _SIZE - 2), width=1)




def _draw_play_triangle(surf: pygame.Surface, color: tuple[int, int, int]) -> None:
    # white fill covers bars inside the triangle
    # black outline lands in the 1.5px rim around the fill
    cov_inner, band, ox, oy = _polygon_masks(_PLAY_VERTICES)

    def _paste(cov: np.ndarray, rgb: tuple[int, int, int]) -> None:
        alpha = (cov * 255).astype(np.uint8)
        # ``tint_mask`` keys on surface identity — build a fresh surface per
        # band so the alpha array matches the size we're pasting into.
        h, w = alpha.shape
        tmp = pygame.Surface((w, h), pygame.SRCALPHA)
        pixels = pygame.surfarray.pixels3d(tmp)
        pixels[:] = rgb
        del pixels
        pa = pygame.surfarray.pixels_alpha(tmp)
        pa[:] = alpha.T
        del pa
        surf.blit(tmp, (ox, oy))

    _paste(cov_inner, color)  # white fill over bars
    _paste(band, _ERASER_COLOR)  # 1.5px black rim over fill's edge


def _draw_metronome(surf: pygame.Surface, body_color: tuple[int, int, int]) -> None:
    """Plain-fill trapezoid body + AA-outlined pendulum arm.

    Body uses ``pygame.draw.polygon`` (no outline, dilated to compensate).
    Arm uses the same ``_polygon_masks`` AA+outline construction as the play-
    triangle: white fill pasted first, 1.5px black rim pasted on top.
    """
    # Body first so the arm renders on top at the fulcrum overlap
    pygame.draw.polygon(surf, body_color, _METRONOME_BODY_PTS)

    cov_inner, band, ox, oy = _polygon_masks(_PENDULUM_VERTICES)

    def _paste(cov: np.ndarray, rgb: tuple[int, int, int]) -> None:
        alpha = (cov * 255).astype(np.uint8)
        h, w = alpha.shape
        tmp = pygame.Surface((w, h), pygame.SRCALPHA)
        pixels = pygame.surfarray.pixels3d(tmp)
        pixels[:] = rgb
        del pixels
        pa = pygame.surfarray.pixels_alpha(tmp)
        pa[:] = alpha.T
        del pa
        surf.blit(tmp, (ox, oy))

    _paste(cov_inner, _TRIANGLE_FILL_WHITE)  # white arm fill over body
    _paste(band, _ERASER_COLOR)              # 1.5px black rim


@lru_cache(maxsize=4)
def _render(state: State) -> pygame.Surface:
    surf = pygame.Surface((_SIZE, _SIZE), pygame.SRCALPHA)
    if state == "muted":
        _draw_bars(surf, _MUTED_COLOR)
        _draw_slash(surf, _TRIANGLE_FILL_WHITE)
    elif state == "rolling":
        _draw_bars(surf, _NOMINAL_COLOR)
        _draw_play_triangle(surf, _TRIANGLE_FILL_WHITE)
    elif state == "metronome":
        _draw_metronome(surf, _NOMINAL_COLOR)
    else:
        _draw_bars(surf, _NOMINAL_COLOR)
    return surf


def audio_midi_tile_glyph(state: State) -> pygame.Surface:
    """Return the cached 16×16 ``SRCALPHA`` Surface for ``state``."""
    return _render(state).copy()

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


"""Outlined stompbox and arrow, drawn with the footswitch ring's stroke.

Both render white alpha masks; tint them with uilib.glyphs.tint.tint_mask.
"""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
import pygame

_HALF = 0.75  # stroke half-width, as RingGlyph
_CORNER = 7
_DASH_PERIOD = 10.0
_DASH_RATIO = 0.6


def _mask(coverage: np.ndarray) -> pygame.Surface:
    h, w = coverage.shape
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    surf.fill((255, 255, 255, 0))
    alpha = pygame.surfarray.pixels_alpha(surf)
    alpha[:] = (np.clip(coverage, 0.0, 1.0) * 255).round().astype(np.uint8).T
    del alpha  # release the surface lock before returning
    return surf


def _rounded_rect_stroke(X: np.ndarray, Y: np.ndarray, box: tuple[float, float, float, float], r: float) -> np.ndarray:
    """Coverage of a stroke centred 1 px inside `box` (x, y, w, h)."""
    x, y, w, h = box
    qx = np.abs(X - x - w / 2) - w / 2 + r
    qy = np.abs(Y - y - h / 2) - h / 2 + r
    sdf = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r
    return np.clip(_HALF + 0.5 - np.abs(sdf + 1.0), 0.0, 1.0)


def _distance_along(X: np.ndarray, Y: np.ndarray, w: int, h: int, r: float) -> tuple[np.ndarray, float]:
    """Each pixel's distance along a rounded rect's edge, clockwise from its top left, and the whole length."""
    arc, sw, sh = r * math.pi / 2, w - 2 * r, h - 2 * r

    def corner(cx: float, cy: float, start: float) -> np.ndarray:
        return r * ((np.arctan2(Y - cy, X - cx) - start) % (2 * math.pi))

    left, right, top, bottom = X < r, X > w - r, Y < r, Y > h - r
    along = np.select(
        [top & ~left & ~right, top & right, right & ~bottom, bottom & right, bottom & ~left, bottom & left, left & ~top],
        [
            X - r,
            sw + corner(w - r, r, -math.pi / 2),
            sw + arc + Y - r,
            sw + arc + sh + corner(w - r, h - r, 0),
            sw + 2 * arc + sh + (w - r - X),
            2 * sw + 2 * arc + sh + corner(r, h - r, math.pi / 2),
            2 * sw + 3 * arc + sh + (h - r - Y),
        ],
        2 * (sw + sh) + 3 * arc + corner(r, r, math.pi),
    )
    return along, 2 * (sw + sh) + 4 * arc


@lru_cache(maxsize=4)
def stompbox(width: int, height: int, *, dashed: bool = False) -> pygame.Surface:
    """Two knobs over a footswitch, or an empty dashed outline."""
    X, Y = np.meshgrid(np.arange(width) + 0.5, np.arange(height) + 0.5)
    outline = _rounded_rect_stroke(X, Y, (0, 0, width, height), _CORNER)
    if dashed:
        along, length = _distance_along(X, Y, width, height, _CORNER)
        # A whole number of dashes, one centred on the top edge, so the outline closes without a seam.
        period = length / round(length / _DASH_PERIOD)
        dash = _DASH_RATIO * period
        phase = (along + dash / 2 - (width / 2 - _CORNER)) % period
        return _mask(outline * np.clip(0.5 + np.minimum(phase, dash - phase), 0.0, 1.0))

    parts = [outline]
    knob_y = 19.5
    for knob_x in (15.5, width - 15.5):
        ring = np.clip(_HALF + 0.5 - np.abs(np.hypot(X - knob_x, Y - knob_y) - 6), 0.0, 1.0)
        pointer = np.clip(_HALF + 0.5 - np.abs(X - knob_x), 0.0, 1.0) * np.clip(
            2.5 - np.abs(Y - (knob_y - 2)), 0.0, 1.0
        )
        parts += [ring, pointer]
    # Rounded squares: an even width has no centre pixel to put a ring on.
    for r in (10, 5):
        parts.append(_rounded_rect_stroke(X, Y, (width / 2 - r, 64 - r, 2 * r, 2 * r), r))
    return _mask(np.maximum.reduce(parts))


@lru_cache(maxsize=4)
def arrow(length: int) -> pygame.Surface:
    """Points right, 13 px tall."""
    head = length - 9
    X, Y = np.meshgrid(np.arange(length + 1), np.arange(13))
    dy = np.abs(Y - 6)
    shaft = np.clip(1.5 - dy, 0.0, 1.0) * np.clip(head + 0.5 - X, 0.0, 1.0)
    slope = 5 / 9
    edge = ((length - X) * slope - dy) / math.hypot(1, slope)
    point = np.clip(edge + 0.5, 0.0, 1.0) * np.clip(X - head + 0.5, 0.0, 1.0)
    return _mask(np.maximum(shaft, point))

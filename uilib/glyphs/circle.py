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

"""Filled and ring circle glyphs with analytic anti-aliasing.

Both render as **alpha masks**: white RGB with coverage in the alpha channel.
Callers tint at blit time (see `uilib.icon.Icon._draw` for the
BLEND_RGBA_MULT pattern). This keeps the glyph cache keyed only on geometry,
not colour, and produces genuinely smooth circle edges at small sizes —
`gfxdraw.filled_circle`/`draw.circle` are jaggy or discontinuous at the
6-10px radii the footswitch dots use.

Coverage falls off linearly about each analytic boundary, over ``fade`` px.

CircleGlyph — filled disc of radius r:
  Surface (2r+1)×(2r+1), centre at (r, r).
  Blit at (cx - r, cy - r).

RingGlyph — centered-stroke ring, matching the KnobGlyph aesthetic:
  Surface just large enough for the stroke; ring at distance r from its centre.
  Blit at (cx - half_size, cy - half_size).
"""

import math
from functools import lru_cache

import numpy as np
import pygame

from uilib.coverage import edge_coverage


def _reach(edge: float, fade: float) -> int:
    """The furthest whole px from the centre that an outline at ``edge`` still touches."""
    return math.ceil(edge + fade / 2) - 1


@lru_cache(maxsize=64)
def _circle_surface(radius: float, half: int, fade: float) -> pygame.Surface:
    """Cached filled-circle alpha mask of size (2*half+1)x(2*half+1).

    White RGB, coverage in alpha. The circle is centred at (half, half) with
    analytic radius r, sampled at pixel corners.
    """
    size = 2 * half + 1
    xs = np.arange(size)
    ys = np.arange(size)
    X, Y = np.meshgrid(xs, ys)
    d = np.sqrt((X - half) ** 2 + (Y - half) ** 2)
    cov = edge_coverage(radius - d, fade)
    alpha = (cov * 255).astype(np.uint8)

    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    # surfarray uses (W, H) ordering; our arrays are (H, W) so transpose.
    pixels = pygame.surfarray.pixels3d(surf)
    pixels[:, :, 0] = 255
    pixels[:, :, 1] = 255
    pixels[:, :, 2] = 255
    del pixels
    pa = pygame.surfarray.pixels_alpha(surf)
    pa[:] = alpha.T
    del pa  # release the surface lock before returning
    return surf


@lru_cache(maxsize=64)
def _ring_surface(radius: float, ring_half: float, half: int, fade: float) -> pygame.Surface:
    """Cached ring alpha mask of size (2*half+1)x(2*half+1), centred at (half, half).

    Centered stroke of half-width ring_half at distance r from the centre.
    """
    size = 2 * half + 1
    xs = np.arange(size)
    ys = np.arange(size)
    X, Y = np.meshgrid(xs, ys)
    d = np.sqrt((X - half) ** 2 + (Y - half) ** 2)
    cov = edge_coverage(ring_half - np.abs(d - radius), fade)
    alpha = (cov * 255).astype(np.uint8)

    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    pixels = pygame.surfarray.pixels3d(surf)
    pixels[:, :, 0] = 255
    pixels[:, :, 1] = 255
    pixels[:, :, 2] = 255
    del pixels
    pa = pygame.surfarray.pixels_alpha(surf)
    pa[:] = alpha.T
    del pa
    return surf


class CircleGlyph:
    """Filled circle with analytic anti-aliased edges.

    `render()` returns a square RGBA **alpha mask** (white RGB, coverage in
    alpha), `2 * half_size + 1` px a side. Callers tint at blit time via
    BLEND_RGBA_MULT. Blit at (cx - half_size, cy - half_size) to centre on
    (cx, cy). For a whole-pixel radius, half_size is the radius.
    """

    def __init__(self, radius: float, fade: float = 1.0) -> None:
        self._radius = radius
        self._fade = fade

    @property
    def half_size(self) -> int:
        return _reach(self._radius, self._fade)

    @property
    def width(self) -> int:
        return 2 * self.half_size + 1

    @property
    def height(self) -> int:
        return 2 * self.half_size + 1

    def render(self) -> pygame.Surface:
        return _circle_surface(self._radius, self.half_size, self._fade)


class RingGlyph:
    """Centered-stroke ring matching the KnobGlyph aesthetic.

    Stroke of half-width `ring_half` (default 0.75 → 1.5px visual, same as
    KnobGlyph) centred at `radius` pixels from the surface centre.

    `render()` returns a square RGBA **alpha mask**, `2 * half_size + 1` px a side.
    Callers tint at blit time via BLEND_RGBA_MULT.
    Blit at (cx - half_size, cy - half_size) to centre on (cx, cy).
    """

    def __init__(self, radius: float, ring_half: float = 0.75, fade: float = 1.0) -> None:
        self._radius = radius
        self._ring_half = ring_half
        self._fade = fade

    @property
    def radius(self) -> float:
        return self._radius

    @property
    def half_size(self) -> int:
        return _reach(self._radius + self._ring_half, self._fade)

    @property
    def width(self) -> int:
        return 2 * self.half_size + 1

    @property
    def height(self) -> int:
        return 2 * self.half_size + 1

    def render(self) -> pygame.Surface:
        return _ring_surface(self._radius, self._ring_half, self.half_size, self._fade)

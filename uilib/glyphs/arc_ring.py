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

"""Arc-ring glyph with analytic anti-aliasing.

A thick ring arc from 7-o'clock clockwise (210° → 5-o'clock, 300° travel),
split at value position t ∈ [0, 1] between a filled colour and an empty
colour. A small tip dot marks the current position.

With ``flip_v=True`` the rendered image is reflected vertically so the gap
sits at the **top** (12-o'clock): ``t=0`` fills from upper-left, ``t=1`` from
upper-right — the intuitive min-left/max-right direction, leaving the top gap
free for a label.

The glyph renders to an SRCALPHA surface. Blit at (cx - half_size, cy -
half_size) to centre on (cx, cy). Geometry is precomputed in __init__ over the
ink band only; render() is cached.
"""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
import pygame

from common.color import ColorRGB
from uilib.coverage import SOFT_EDGE, edge_coverage, ink_alpha

_START_DEG = 210.0  # arc start — 7-o'clock
_SWEEP_DEG = 300.0  # total arc travel

# Selection sandwich: an inset border tracing the filled sector's outer contour
# (outer edge + caps), so a selected dial reads in the same visual language as
# every other value marker. From the fill inward it stacks black then yellow at
# the value handle's own weights — the arc's edge becomes a distance field:
# original colour, black rim, yellow rim.
_SEL_BLACK = 2.33   # black band width, matching the handle's eraser annulus
_SEL_YELLOW = 1.33  # yellow band width, matching the handle's halo stroke

__all__ = ["ArcRingGlyph", "ColorRGB"]


class ArcRingGlyph:
    """Rotary-parameter arc ring with analytic AA.

    Blit render() at (cx - half_size, cy - half_size) to centre on (cx, cy).
    """

    def __init__(
        self, radius: int, ring_half: float = 4.5, flip_v: bool = False
    ) -> None:
        self._r = int(radius)
        self._ring_half = float(ring_half)
        self._flip_v = bool(flip_v)
        margin = math.ceil(ring_half) + 1
        self._half = self._r + margin
        size = 2 * self._half + 1
        self._size = size

        xs = np.arange(size, dtype=np.float32)
        X, Y = np.meshgrid(xs, xs)
        dx = X - self._half
        dy = Y - self._half
        d = np.sqrt(dx ** 2 + dy ** 2)

        ring_cov = edge_coverage(ring_half - np.abs(d - self._r), SOFT_EDGE)
        # Clockwise from the arc's start, negative just before it.
        angle = (np.degrees(np.arctan2(dx, -dy)) - _START_DEG) % 360.0
        angle[angle > (360.0 + _SWEEP_DEG) / 2] -= 360.0

        # Keep only the annulus the ring stroke can reach — a third of the
        # grid — so render() works on a ~2k vector, not size². Pixels outside
        # it are transparent under the full-grid formula anyway.
        reach = ring_half + 1.0
        rows, cols = np.nonzero(np.abs(d - self._r) <= reach)
        # Everything below is in px, so an edge is equally soft at any radius.
        self._d: np.ndarray = d[rows, cols]
        self._along: np.ndarray = np.radians(angle[rows, cols]) * self._d
        to_end = math.radians(_SWEEP_DEG) * self._d - self._along
        outer = ring_half - (d - self._r)[rows, cols]
        self._inset: np.ndarray = np.minimum(outer, np.minimum(self._along, to_end))

        # Row-major destination index, with flip_v folded in so the reflection is
        # free at render time. Packing bytes for image.frombuffer beats scattering
        # into a locked surfarray view by ~3x.
        iy = (size - 1 - rows) if self._flip_v else rows
        self._lin: np.ndarray = iy.astype(np.intp) * size + cols.astype(np.intp)
        # Never cleared: the index set is fixed and every render rewrites its colours.
        self._rgba: np.ndarray = np.zeros((size * size, 4), dtype=np.uint8)
        # The ring's outline is the same at every value, so its alpha is set once.
        ends = edge_coverage(np.minimum(self._along, to_end), SOFT_EDGE)
        self._rgba[self._lin, 3] = ink_alpha(ring_cov[rows, cols] * ends, np.array((255, 255, 255))) * 255 + 0.5

    @property
    def half_size(self) -> int:
        return self._half

    @property
    def ring_half(self) -> float:
        return self._ring_half

    @property
    def size(self) -> int:
        return self._size

    def tip_center(self, t: float) -> tuple[float, float]:
        """(x, y) of the value position on the ring for parameter ``t``.

        Honors ``flip_v`` so consumers computing incremental dirty rects don't
        have to re-derive the arc geometry.
        """
        t = max(0.0, min(1.0, t))
        rad = math.radians(_START_DEG + t * _SWEEP_DEG)
        x = self._half + self._r * math.sin(rad)
        cos = self._r * math.cos(rad)
        y = self._half + cos if self._flip_v else self._half - cos
        return (x, y)

    # Keyed on the glyph too, so it pins self — fine, glyphs outlive their panel.
    # A dial repaints far more often than its value changes (any sibling cell going
    # dirty repaints the whole column), so most calls re-ask for the same t.
    @lru_cache(maxsize=64)
    def render(
        self,
        t: float,
        filled_color: ColorRGB,
        empty_color: ColorRGB,
        highlight: ColorRGB | None = None,
    ) -> pygame.Surface:
        """Arc in two colours, on an SRCALPHA surface. The value marker (bubble)
        is composed by the caller at the tip position — see ``tip_center``.

        ``highlight`` marks the filled arc as selected: from its outer edge and
        ends inwards, a rim of that colour, then a black one.

        The surface is shared — blit it, never mutate it.
        """
        # At either end the seam sits off the arc, so the cap is all one colour.
        tip = -math.inf if t <= 0.0 else math.inf if t >= 1.0 else math.radians(t * _SWEEP_DEG)
        to_tip = tip * self._d - self._along
        share = edge_coverage(to_tip, SOFT_EDGE)[:, None]
        # Squares, because light adds up and raw pixel values do not.
        filled, empty = np.square(np.array((filled_color, empty_color), dtype=np.float32))
        if highlight is not None:
            inset = np.minimum(self._inset, to_tip)[:, None]
            rim = edge_coverage(_SEL_YELLOW - inset, SOFT_EDGE)
            rims = edge_coverage(_SEL_YELLOW + _SEL_BLACK - inset, SOFT_EDGE)
            filled = filled * (1.0 - rims) + np.square(np.array(highlight, dtype=np.float32)) * rim
        rgba = self._rgba
        rgba[self._lin, :3] = np.sqrt(empty + (filled - empty) * share) + 0.5
        return pygame.image.frombuffer(rgba.tobytes(), (self._size, self._size), "RGBA")

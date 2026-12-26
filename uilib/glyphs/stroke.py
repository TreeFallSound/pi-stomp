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

from functools import lru_cache

import numpy as np
import pygame

_Polyline = tuple[tuple[float, float], ...]


@lru_cache(maxsize=16)
def _stroke_surface(width: int, height: int, lines: tuple[_Polyline, ...], half: float) -> pygame.Surface:
    """White alpha mask of round-capped polylines; points are pixel centres."""
    X, Y = np.meshgrid(np.arange(width), np.arange(height), indexing="ij")
    dist = np.full((width, height), np.inf)
    for line in lines:
        for (ax, ay), (bx, by) in zip(line, line[1:]):
            dx, dy = bx - ax, by - ay
            t = np.clip(((X - ax) * dx + (Y - ay) * dy) / (dx * dx + dy * dy), 0.0, 1.0)
            dist = np.minimum(dist, np.hypot(X - ax - t * dx, Y - ay - t * dy))
    surf = pygame.Surface((width, height), pygame.SRCALPHA)
    surf.fill((255, 255, 255, 0))
    alpha = pygame.surfarray.pixels_alpha(surf)
    alpha[:] = (np.clip(half + 0.5 - dist, 0.0, 1.0) * 255).astype(np.uint8)
    del alpha  # release the surface lock
    return surf


class UpArrowGlyph:
    """An arrow that runs left, then bends up: go to the parent folder."""

    width = 13
    height = 13

    def render(self) -> pygame.Surface:
        return _stroke_surface(
            self.width, self.height, (((11, 11), (4, 11), (4, 1)), ((0.5, 4.5), (4, 1), (7.5, 4.5))), 0.75
        )


class ChevronGlyph:
    """Points right: this row opens."""

    width = 7
    height = 11

    def render(self) -> pygame.Surface:
        return _stroke_surface(self.width, self.height, (((1, 1), (5, 5), (1, 9)),), 0.75)

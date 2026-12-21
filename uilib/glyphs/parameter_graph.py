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

"""Cached fixed-width parameter graph envelopes."""

import math
from functools import lru_cache

import pygame

BAR_WIDTH = 4


@lru_cache(maxsize=128)
def render_parameter_bars(count: int, ratio: float | None, color: tuple[int, int, int]) -> pygame.Surface:
    """Render a shared bar envelope with fractional logarithmic tops."""
    surface = pygame.Surface((count * BAR_WIDTH, count + 1), pygame.SRCALPHA)
    for i in range(count):
        p = (i + 1) / count
        height = float(i + 1)
        if ratio is not None:
            height = 3 + (count - 3) * math.expm1(p * math.log(ratio)) / (ratio - 1)
        whole = int(height)
        x = i * BAR_WIDTH
        if whole:
            pygame.draw.rect(surface, color, (x, count - whole, BAR_WIDTH, whole), 1)
        if ratio is not None:
            fraction = height - whole
            if fraction:
                # Coverage is alpha, not dark RGB: SDL composites onto the actual backdrop.
                alpha = round(255 * fraction)
                pygame.draw.line(surface, (*color, alpha), (x, count - whole - 1), (x + BAR_WIDTH - 1, count - whole - 1))
                if whole:
                    pygame.draw.line(surface, (*color, 255 - alpha), (x + 1, count - whole), (x + BAR_WIDTH - 2, count - whole))
    return surface

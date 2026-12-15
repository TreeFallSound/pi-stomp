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

"""A soft six-spoke asterisk with round, slightly bulbous ends.

Drawn 8x oversized, blurred, then smoothscaled down. Cached per colour."""

import math
from functools import lru_cache

import pygame

SIZE = 20
_RADIUS = 6.0
_SPOKE = 2.2
_END = 1.5
_SS = 8
_SOFTNESS = 0.8


@lru_cache(maxsize=None)
def asterisk_glyph(color: tuple[int, int, int]) -> pygame.Surface:
    big = pygame.Surface((SIZE * _SS, SIZE * _SS), pygame.SRCALPHA)
    c = SIZE * _SS / 2
    hw = _SPOKE * _SS / 2
    for i in range(6):
        a = math.radians(60 * i)
        dx, dy = math.sin(a), -math.cos(a)
        px, py = -dy * hw, dx * hw
        ex, ey = c + dx * _RADIUS * _SS, c + dy * _RADIUS * _SS
        pygame.draw.polygon(big, color, [(c + px, c + py), (ex + px, ey + py), (ex - px, ey - py), (c - px, c - py)])
        pygame.draw.circle(big, color, (ex, ey), hw * _END)
    pygame.draw.circle(big, color, (c, c), hw * 1.2)
    big = pygame.transform.gaussian_blur(big, max(1, int(_SOFTNESS * _SS * 0.5)))
    return pygame.transform.smoothscale(big, (SIZE, SIZE))

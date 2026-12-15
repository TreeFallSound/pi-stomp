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

Drawn 8x oversized as a mask, blurred, box-scaled down, then tinted. Cached per colour."""

import math
from functools import lru_cache

import pygame
from PIL import Image, ImageDraw, ImageFilter

SIZE = 20
_RADIUS = 6.0
_SPOKE = 2.2
_END = 1.5
_SS = 8
_BLUR = 1.5


@lru_cache(maxsize=None)
def asterisk_glyph(color: tuple[int, int, int]) -> pygame.Surface:
    # All in Pillow: pygame's draw, gaussian_blur and smoothscale each round differently per platform.
    mask = Image.new("L", (SIZE * _SS, SIZE * _SS), 0)
    draw = ImageDraw.Draw(mask)

    def disc(x: float, y: float, r: float) -> None:
        draw.ellipse((x - r + 0.5, y - r + 0.5, x + r - 0.5, y + r - 0.5), fill=255)

    c = SIZE * _SS / 2
    hw = _SPOKE * _SS / 2
    for i in range(6):
        a = math.radians(60 * i)
        dx, dy = math.sin(a), -math.cos(a)
        px, py = -dy * hw, dx * hw
        ex, ey = c + dx * _RADIUS * _SS, c + dy * _RADIUS * _SS
        draw.polygon([(c + px, c + py), (ex + px, ey + py), (ex - px, ey - py), (c - px, c - py)], fill=255)
        disc(ex, ey, hw * _END)
    disc(c, c, hw * 1.2)
    mask = mask.filter(ImageFilter.GaussianBlur(_BLUR)).resize((SIZE, SIZE), Image.Resampling.BOX)
    img = Image.new("RGBA", (SIZE, SIZE), color)
    img.putalpha(mask)
    return pygame.image.frombytes(img.tobytes(), (SIZE, SIZE), "RGBA")

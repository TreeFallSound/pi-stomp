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
from __future__ import annotations

from functools import lru_cache

import numpy as np
import pygame

from common.color import ColorRGB

# The LCD's 5-6-5 levels are this far apart.
_STEPS = (8, 4, 8)
# Each channel reads the noise from elsewhere, so that they don't all step at the same pixels.
_NOISE_AT = ((0, 0), (47, 17), (101, 71))
_CURVE = 1.6


@lru_cache(maxsize=1)
def _noise(width: int, height: int) -> np.ndarray:
    """[y, x] interleaved gradient noise, 0..255: as even as an ordered pattern, without its grid."""
    x = np.arange(width) * 0.06711056
    y = np.arange(height) * 0.00583715
    return (np.mod(52.9829189 * np.mod(x + y[:, None], 1.0), 1.0) * 256).astype(np.uint8)


def fade_color(height: int, peak: tuple[float, float, float], y: int) -> ColorRGB:
    """The colour ``render_fade`` averages on row ``y``, for what is drawn over it."""
    r, g, b = (round(level * (1.0 - y / (height - 1)) ** _CURVE) for level in peak)
    return r, g, b


@lru_cache(maxsize=4)
def render_fade(width: int, height: int, peak: tuple[float, float, float]) -> pygame.Surface:
    """``peak`` at the top edge, fading to black at the bottom, dithered to the LCD's colours."""
    noise = _noise(width + _NOISE_AT[-1][0], height + _NOISE_AT[-1][1])
    fade = np.linspace(1.0, 0.0, height) ** _CURVE
    surf = pygame.Surface((width, height), depth=32, masks=(0xFF0000, 0xFF00, 0xFF, 0))
    pixels = pygame.surfarray.pixels3d(surf)
    for i, (level, step, (dx, dy)) in enumerate(zip(peak, _STEPS, _NOISE_AT)):
        value = level * fade
        below = value // step * step
        # The share of pixels one level up that gives off the right light, which goes by squares.
        share = (value**2 - below**2) / ((below + step) ** 2 - below**2)
        limit = np.minimum(np.ceil(share * 256), 255).astype(np.uint8)
        up = noise[dy : dy + height, dx : dx + width] < limit[:, None]
        # Bytes, and in the order they lie in memory: this runs as a dialog opens.
        pixels[:, :, i].T[:] = up.view(np.uint8) * np.uint8(step) + below.astype(np.uint8)[:, None]
    del pixels  # release the surface lock
    return surf

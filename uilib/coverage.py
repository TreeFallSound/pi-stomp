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

import numpy as np
import pygame

from common.color import ColorRGB

# How many px the edges of dials and value handles fade over.
SOFT_EDGE = 1.3

_LUMA = np.array((0.299, 0.587, 0.114), dtype=np.float32) / 255.0


def edge_coverage(depth: np.ndarray, fade: float = 1.0) -> np.ndarray:
    """Coverage of pixels whose centres are ``depth`` px inside an edge that fades over ``fade`` px."""
    return np.clip(depth / fade + 0.5, 0.0, 1.0)


def level(color: ColorRGB | np.ndarray) -> np.ndarray:
    """How bright a raw colour, or one per pixel, is on the 0..1 scale SDL mixes in."""
    return np.asarray(color, dtype=np.float32) @ _LUMA


def ink_alpha(coverage: np.ndarray, ink: np.ndarray, ground: np.ndarray | None = None) -> np.ndarray:
    """The alpha at which SDL's blit of ``ink`` over ``ground`` looks ``coverage`` covered.

    SDL mixes raw pixel values, but the eye adds up light, roughly their squares. Mixed raw, a
    half-covered white pixel on black gives off a fifth of the light it should.

    ``ink`` is one RGB or one per pixel. Without a ``ground``, black ink is exact on anything and
    any other ink is exact on black, which is nearly all this UI draws.
    """
    top = level(ink)
    if ground is None:
        if top.ndim == 0:
            return np.sqrt(coverage) if top > 0.0 else 1.0 - np.sqrt(1.0 - coverage)
        return np.where(top > 0.0, np.sqrt(coverage), 1.0 - np.sqrt(1.0 - coverage))
    base = level(ground)
    contrast = top - base
    # Near-equal levels have no contrast to correct, and dividing by it would blow up.
    flat = np.abs(contrast) < 0.02
    mixed = np.sqrt(np.square(base) + (np.square(top) - np.square(base)) * coverage)
    return np.clip(np.where(flat, coverage, (mixed - base) / np.where(flat, 1.0, contrast)), 0.0, 1.0)


def coverage_to_alpha(
    surface: pygame.Surface, ground: ColorRGB | None = None, *, ink: ColorRGB | None = None
) -> pygame.Surface:
    """Convert a surface whose alpha holds coverage into one to blit, in place.

    Pass ``ink`` when the surface is all one colour: reading it back per pixel is slower.
    """
    alpha = pygame.surfarray.pixels_alpha(surface)
    inks = pygame.surfarray.array3d(surface) if ink is None else np.array(ink)
    alpha[:] = ink_alpha(alpha / np.float32(255), inks, None if ground is None else np.array(ground)) * 255 + 0.5
    del alpha  # release the surface lock
    return surface

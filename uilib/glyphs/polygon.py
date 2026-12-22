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

"""Analytic anti-aliased polygon coverage masks shared by small glyphs."""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

OUTLINE_PX = 1.5


@lru_cache(maxsize=8)
def polygon_masks(
    vertices: tuple[tuple[float, float], ...],
) -> tuple[np.ndarray, np.ndarray, int, int]:
    """Cached analytic coverage + dilation band for ``vertices``.

    Returns ``(coverage, ring_band, paste_x, paste_y)`` where coverage is the
    pixel-wise anti-aliased fill ([0, 1]), ring_band is the 1.5px outline band,
    and paste_x/paste_y is the blit offset.
    """
    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    pad = int(math.ceil(OUTLINE_PX)) + 1
    paste_x = int(math.floor(min(xs))) - pad
    paste_y = int(math.floor(min(ys))) - pad
    maxx = int(math.ceil(max(xs))) + pad
    maxy = int(math.ceil(max(ys))) + pad
    w = maxx - paste_x + 1
    h = maxy - paste_y + 1

    points = np.array(vertices, dtype=np.float64) - np.array([paste_x, paste_y])
    grid_x, grid_y = np.meshgrid(np.arange(w), np.arange(h))
    p = np.stack([grid_x, grid_y], axis=-1).astype(np.float64)

    signed = np.full((h, w), np.inf, dtype=np.float64)
    n = len(points)
    for i in range(n):
        a = points[i]
        b = points[(i + 1) % n]
        d = b - a
        normal = np.array([-d[1], d[0]], dtype=np.float64)
        norm_len = math.hypot(float(normal[0]), float(normal[1]))
        if norm_len == 0:
            continue
        normal = normal / norm_len
        c = points[(i + 2) % n] - a
        if float(np.dot(c, normal)) < 0:
            normal = -normal
        signed_dist = (p - a) @ normal
        signed = np.minimum(signed, signed_dist)

    cov_inner = np.clip(signed + 0.5, 0.0, 1.0)
    cov_outer = np.clip((signed + OUTLINE_PX) + 0.5, 0.0, 1.0)
    band = np.clip(cov_outer - cov_inner, 0.0, 1.0)
    return cov_inner, band, paste_x, paste_y

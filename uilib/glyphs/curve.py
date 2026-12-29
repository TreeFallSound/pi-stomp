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

from uilib.box import Box
from uilib.paint import PaintContext

CURVE_THICKNESS = 1.3

# No pixel further than this from the curve is touched. _distance() looks two
# columns either way, so it can't exceed 2.
_REACH = CURVE_THICKNESS / 2 + 0.5

# How far, in whole pixels, a change to one sample can spread.
CURVE_BLEED = 2


def paint_curve(ctx: PaintContext, ys: np.ndarray, color: tuple[int, int, int]) -> None:
    """Stroke a curve with one sample per widget column.

    ``ys`` are widget-relative rows; an integer is the centre of a pixel row, as for ``draw_line``.
    Always pass the whole curve: a partial repaint needs the samples just outside the dirty rect.
    """
    region = _columns(ctx, ys)
    if region.is_empty():
        return
    all_x = np.arange(len(ys))
    xs = all_x[region.x0 : region.x1]
    reached = np.stack([np.interp(xs + dx, all_x, ys) for dx in (-_REACH, -1, 0, 1, _REACH)])
    col, row, _ = _pixels(region, np.ceil(reached.min(axis=0) - _REACH), np.floor(reached.max(axis=0) + _REACH) + 1)

    coverage = np.clip(_REACH - _distance(ys.astype(np.float32), col, row), 0.0, 1.0)[:, None]
    # Mixing squares approximates mixing light. Mixing the raw values makes the
    # line look thinner wherever it straddles two rows.
    ink = np.square(np.array(color, dtype=np.float32))
    pixels, at = _pixels_at(ctx, col, row)
    under = np.square(pixels[at].astype(np.float32))
    pixels[at] = np.sqrt(under + (ink - under) * coverage) + 0.5


def paint_curve_smear(
    ctx: PaintContext, ys: np.ndarray, base_y: float, max_length: float, colors: np.ndarray, alphas: np.ndarray
) -> None:
    """Tint from the curve towards ``base_y``, fading out there or after ``max_length`` rows.

    ``colors`` (N, 3) and ``alphas`` (N,) are per column; alpha is the strength at the curve.
    """
    region = _columns(ctx, ys)
    if region.is_empty():
        return
    visible = slice(region.x0, region.x1)
    y = ys[visible].astype(np.float32)
    end = smear_end(y, base_y, max_length)
    length = np.abs(end - y)
    shown = (length >= 0.5) & (alphas[visible] > 0.0)
    top = np.floor(np.minimum(y, end) + 0.5)
    col, row, count = _pixels(region, top, np.where(shown, np.ceil(np.maximum(y, end) + 0.5), top))

    # Integrate the linear fade over the part of each pixel it covers.
    direction = np.sign(end - y)
    depth = row.astype(np.float32) * np.repeat(direction, count) - np.repeat(direction * y, count)
    enter = np.maximum(depth - 0.5, 0.0)
    leave = np.minimum(depth + 0.5, np.repeat(length, count))
    fade = np.repeat(0.5 / np.maximum(length, 0.5), count)
    alpha = np.repeat(alphas[visible].astype(np.float32), count) * (leave - enter) * (1.0 - (enter + leave) * fade)

    pixels, at = _pixels_at(ctx, col, row)
    blended = pixels[at].astype(np.float32)
    blended += (np.repeat(colors[visible].astype(np.float32), count, axis=0) - blended) * alpha[:, None]
    pixels[at] = blended + 0.5


def smear_end(ys: np.ndarray, base_y: float, max_length: float) -> np.ndarray:
    return ys + np.clip(base_y - ys, -max_length, max_length)


def _columns(ctx: PaintContext, ys: np.ndarray) -> Box:
    return ctx.dirty_bounds.intersection(Box(0, 0, len(ys), ctx.height))


def _pixels(region: Box, start: np.ndarray, stop: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Column and row of every pixel in per-column spans, and each column's pixel count."""
    first = np.clip(start, region.y0, region.y1).astype(np.intp)
    count = np.maximum(np.clip(stop, region.y0, region.y1).astype(np.intp) - first, 0)
    before = np.cumsum(count) - count
    row = np.arange(count.sum()) + np.repeat(first - before, count)
    return np.repeat(np.arange(region.x0, region.x1), count), row, count


def _pixels_at(ctx: PaintContext, col: np.ndarray, row: np.ndarray) -> tuple[np.ndarray, tuple[np.ndarray, np.ndarray]]:
    """The surface is locked while the first result is alive."""
    ox, oy = ctx._f().topleft
    return pygame.surfarray.pixels3d(ctx.surface), (col + ox, row + oy)


def _distance(ys: np.ndarray, col: np.ndarray, row: np.ndarray) -> np.ndarray:
    """From pixel centres to the polyline through ``ys``."""
    rises = np.diff(ys)
    y = row.astype(np.float32)
    nearest = np.full(len(col), np.inf, dtype=np.float32)
    for step in range(-2, 2):
        i = np.clip(col + step, 0, len(ys) - 2)
        rise = rises[i]
        dx = (col - i).astype(np.float32)
        dy = y - ys[i]
        t = np.clip((dx + dy * rise) / (1.0 + rise * rise), 0.0, 1.0)
        nearest = np.minimum(nearest, (dx - t) ** 2 + (dy - t * rise) ** 2)
    return np.sqrt(nearest)

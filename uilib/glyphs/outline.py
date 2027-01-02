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

"""Corner-tile blitters for rounded-rect outlines and fills.

Renders one small AA rounded-rect per distinct corner radius and slices the
quadrants; the cache key is per (radius, border, color), not per panel size,
so the many dialog sizes share a handful of small tiles instead of each
caching a full-size SRCALPHA mask.
"""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
import pygame

from common.color import ColorRGB, RectBorder
from uilib.coverage import ink_alpha
from uilib.glyphs.rounded_rect import RoundedRectGlyph, _to_rgb
from uilib.paint import ColorLike
from uilib.radius import Radius


def _tile_size(rc: int, border_width: float) -> int:
    """Corner tile extent: the corner radius plus the border width plus 1px AA halo."""
    return max(rc, math.ceil(border_width)) + 1


@lru_cache(maxsize=256)
def _corner_outline_tile(rc: int, border_width: float, color: ColorRGB, corner: str) -> pygame.Surface:
    """One AA corner of a border ring, for blitting at the matching panel corner.

    Renders a ``2(r+w+1)``-square uniform-radius rounded rect and slices the
    quadrant for *corner* (``"tl"``/``"tr"``/``"bl"``/``"br"``): two straight
    edges (abut the edge lines) + one AA arc.
    """
    if rc <= 0 and border_width <= 0:
        return pygame.Surface((1, 1), pygame.SRCALPHA)
    half = _tile_size(rc, border_width)
    full = half * 2
    border = RectBorder(top=color, right=color, bottom=color, left=color)
    glyph = RoundedRectGlyph(full, full, Radius.uniform(rc), fill=None, border=border, border_width=border_width)
    rendered = glyph.render()
    rects = {
        "tl": (0, 0, half, half),
        "tr": (half, 0, half, half),
        "bl": (0, half, half, half),
        "br": (half, half, half, half),
    }
    return rendered.subsurface(rects[corner]).copy()


def render_rounded_outline(
    width: int,
    height: int,
    radius: Radius | int | None,
    color: ColorLike,
    border_width: float,
) -> pygame.Surface:
    """Border-only rounded-rect outline on a transparent SRCALPHA surface. Cached: don't draw on it.

    Interior transparent (children show through); border drawn over them.
    Straight edges are whole rows, plus a fainter inner one for a fraction; corners blit cached AA tiles.
    """
    rgb = _to_rgb(color)
    assert rgb is not None, "render_rounded_outline requires a non-None color"
    return _outline(width, height, Radius._coerce(radius), rgb, border_width)


# Room for a dialog and its focused button: a partial repaint draws both again.
@lru_cache(maxsize=4)
def _outline(width: int, height: int, r: Radius, rgb: ColorRGB, border_width: float) -> pygame.Surface:
    surf = pygame.Surface((width, height), pygame.SRCALPHA)
    if border_width <= 0:
        return surf
    tl_tile = _corner_outline_tile(r.top_left, border_width, rgb, "tl")
    tr_tile = _corner_outline_tile(r.top_right, border_width, rgb, "tr")
    bl_tile = _corner_outline_tile(r.bottom_left, border_width, rgb, "bl")
    br_tile = _corner_outline_tile(r.bottom_right, border_width, rgb, "br")
    surf.blit(tl_tile, (0, 0))
    surf.blit(tr_tile, (width - tr_tile.get_width(), 0))
    surf.blit(bl_tile, (0, height - bl_tile.get_height()))
    surf.blit(br_tile, (width - br_tile.get_width(), height - br_tile.get_height()))
    # Straight spans between corner regions, the faint inner row first.
    part = border_width % 1
    faint = round(float(ink_alpha(np.array(part), np.array(rgb))) * 255)
    for bw, alpha in ((math.ceil(border_width), faint), (int(border_width), 255)):
        color = (*rgb, alpha)
        surf.fill(color, (r.top_left, 0, width - r.top_left - r.top_right, bw))
        surf.fill(color, (r.bottom_left, height - bw, width - r.bottom_left - r.bottom_right, bw))
        surf.fill(color, (0, r.top_left, bw, height - r.top_left - r.bottom_left))
        surf.fill(color, (width - bw, r.top_right, bw, height - r.top_right - r.bottom_right))
    return surf


def render_rounded_fill(
    width: int,
    height: int,
    radius: Radius | int | None,
    color: ColorLike,
) -> pygame.Surface:
    """Opaque rounded-rect fill on a transparent SRCALPHA surface (1px AA falloff)."""
    return RoundedRectGlyph(width, height, Radius._coerce(radius), fill=color, border=None).render()

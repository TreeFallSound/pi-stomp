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

from common.color import SELECT_COLOR, ColorRGB
from uilib.box import Box
from uilib.misc import shade_color
from uilib.paint import PaintContext
from uilib.widget import Widget

TUBES = 44
TUBE_W = 5
PITCH = TUBE_W + 1
GRAPH_W = TUBES * PITCH - 1
GRAPH_H = 50
MIN_TUBE_H = 6  # any shorter and the inside is lost, so a log range's low tubes look solid

# One stop per column inside a tube. More than a knob's 128 steps, so every detent shows.
INNER_W = TUBE_W - 2
STOPS = TUBES * INNER_W

LIT = SELECT_COLOR
UNLIT: ColorRGB = (100, 100, 240)
_FILL = shade_color(LIT, 0.5)
_EMPTY: ColorRGB = (0, 0, 0)


def _mix(ink: ColorRGB, ground: ColorRGB, coverage: float) -> ColorRGB:
    """Mix by light, which is roughly the square of the raw value; see uilib/README.md."""
    r, g, b = (round((under**2 + (over**2 - under**2) * coverage) ** 0.5) for over, under in zip(ink, ground))
    return r, g, b


@lru_cache(maxsize=48)
def _render_tubes(log_ratio: float | None, outline: ColorRGB, fill: ColorRGB) -> pygame.Surface:
    """Every tube in one state. Opaque, so that changing a tube's state needs no erase."""
    sweep = np.arange(TUBES) / (TUBES - 1)
    rise = sweep if log_ratio is None else (log_ratio**sweep - 1.0) / (log_ratio - 1.0)
    surf = pygame.Surface((GRAPH_W, GRAPH_H), depth=32, masks=(0xFF0000, 0xFF00, 0xFF, 0))
    for i, height in enumerate((MIN_TUBE_H + (GRAPH_H - MIN_TUBE_H) * rise).round(3).tolist()):
        whole = int(height)
        x, top = i * PITCH, GRAPH_H - whole
        surf.fill(fill, (x, top, TUBE_W, whole))
        pygame.draw.rect(surf, outline, (x, top, TUBE_W, whole), 1)
        coverage = height - whole
        if coverage > 0.0:
            # The top edge straddles two rows.
            surf.fill(_mix(outline, _EMPTY, coverage), (x, top - 1, TUBE_W, 1))
            surf.fill(_mix(outline, fill, 1.0 - coverage), (x + 1, top, INNER_W, 1))
    return surf


class TubeGraph(Widget):
    """A range as a row of tubes, its taper as their heights. Tubes fill a column at a time up to
    the value, and the one being filled already has a lit outline."""

    def __init__(self, *, x: int, y: int, log_ratio: float | None, parent: Widget) -> None:
        self.stop = 0
        self._full = _render_tubes(log_ratio, LIT, _FILL)
        self._reached = _render_tubes(log_ratio, LIT, _EMPTY)
        self._unlit = _render_tubes(log_ratio, UNLIT, _EMPTY)
        super().__init__(box=Box.xywh(x, y, GRAPH_W, GRAPH_H), parent=parent)

    def set_position(self, position: float) -> None:
        """Show a position in the range, from 0 to 1."""
        stop = round(min(1.0, max(0.0, position)) * STOPS)
        if stop == self.stop:
            return
        first, last = sorted((self.stop // INNER_W, stop // INNER_W))
        self.stop = stop
        assert self.box is not None
        self.refresh(Box(first * PITCH, 0, min((last + 1) * PITCH, GRAPH_W), GRAPH_H).offset(self.box))

    def _draw_erase(self, ctx: PaintContext) -> None:
        pass

    def _draw(self, ctx: PaintContext) -> None:
        tube, columns = divmod(self.stop, INNER_W)
        filled = min(tube * PITCH + 1 + columns, GRAPH_W)
        reached = min((tube + 1) * PITCH, GRAPH_W)
        for image, x0, x1 in ((self._full, 0, filled), (self._reached, filled, reached), (self._unlit, reached, GRAPH_W)):
            if x1 > x0:
                ctx.paste(image.subsurface((x0, 0, x1 - x0, GRAPH_H)), (x0, 0))

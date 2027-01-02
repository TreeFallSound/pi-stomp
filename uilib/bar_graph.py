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
from uilib.coverage import ink_alpha
from uilib.misc import shade_color
from uilib.paint import PaintContext
from uilib.widget import Widget

BARS = 64
BAR_W = 4
GRAPH_W = BARS * BAR_W
GRAPH_H = 64
MIN_BAR_H = 3  # any shorter and a log range's low bars vanish

# A bar changes colour a half at a time: one stop for each of a knob's 128 steps.
STOP_W = BAR_W // 2
STOPS = GRAPH_W // STOP_W

LIT = SELECT_COLOR
UNLIT: ColorRGB = (100, 100, 240)
_EMPTY: ColorRGB = (0, 0, 0)


def _on_black(color: ColorRGB, coverage: float) -> ColorRGB:
    return shade_color(color, float(ink_alpha(np.array(coverage), np.array(color))))


@lru_cache(maxsize=48)
def _render_bars(log_ratio: float | None, color: ColorRGB) -> pygame.Surface:
    """Every bar in one colour; black is keyed out so a recolour spares whatever shares the box."""
    sweep = np.arange(BARS) / (BARS - 1)
    rise = sweep if log_ratio is None else (log_ratio**sweep - 1.0) / (log_ratio - 1.0)
    surf = pygame.Surface((GRAPH_W, GRAPH_H), depth=32, masks=(0xFF0000, 0xFF00, 0xFF, 0))
    for i, height in enumerate((MIN_BAR_H + (GRAPH_H - MIN_BAR_H) * rise).round(3).tolist()):
        whole = int(height)
        x, top = i * BAR_W, GRAPH_H - whole
        pygame.draw.rect(surf, color, (x, top, BAR_W, whole), 1)
        coverage = height - whole
        if coverage > 0.0:
            # The top edge straddles two rows.
            surf.fill(_on_black(color, coverage), (x, top - 1, BAR_W, 1))
            surf.fill(_on_black(color, 1.0 - coverage), (x + 1, top, BAR_W - 2, 1))
    surf.set_colorkey(_EMPTY)
    return surf


class BarGraph(Widget):
    def __init__(self, *, x: int, y: int, log_ratio: float | None, parent: Widget) -> None:
        self.stop = 0
        self._lit = _render_bars(log_ratio, LIT)
        self._unlit = _render_bars(log_ratio, UNLIT)
        super().__init__(box=Box.xywh(x, y, GRAPH_W, GRAPH_H), parent=parent)

    def set_position(self, position: float) -> None:
        stop = round(min(1.0, max(0.0, position)) * STOPS)
        if stop == self.stop:
            return
        first, last = sorted((self.stop * STOP_W, stop * STOP_W))
        self.stop = stop
        assert self.box is not None
        self.refresh(Box(first, 0, last, GRAPH_H).offset(self.box))

    def _draw_erase(self, ctx: PaintContext) -> None:
        pass

    def _draw(self, ctx: PaintContext) -> None:
        cut = self.stop * STOP_W
        for image, x0, x1 in ((self._lit, 0, cut), (self._unlit, cut, GRAPH_W)):
            if x1 > x0:
                ctx.paste(image.subsurface((x0, 0, x1 - x0, GRAPH_H)), (x0, 0))

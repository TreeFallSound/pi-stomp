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

"""Gain-reduction readout: bar, peak tick, and 0.1 dB text."""

from __future__ import annotations

from uilib.box import Box
from uilib.glyphs.bar import TRACK_COLOR
from uilib.misc import INACTIVE_SHADE, get_text_size, shade_color
from uilib.widget import Widget

_GR_MAX_DB = 24.0
_BG = (0, 0, 0)
_LABEL = (130, 130, 130)
_VALUE = (240, 95, 70)
_TRACK = TRACK_COLOR
_PEAK = (255, 255, 255)
_PAD_X = 4
_BAR_H = 4


class GrReadoutWidget(Widget):
    def __init__(self, *, box: Box, font, parent: Widget) -> None:
        super().__init__(box=box, bkgnd_color=_BG, parent=parent, visible=True)
        self._font = font
        self._bypassed = False
        self._gr_db: float | None = None
        self._peak_db: float | None = None

    def set_gr(self, gr_db: float | None, peak_db: float | None) -> None:
        gr = None if gr_db is None else round(max(0.0, min(_GR_MAX_DB, gr_db)), 1)
        if gr == 0.0:
            gr = None
        peak = None if peak_db is None else round(max(0.0, min(_GR_MAX_DB, peak_db)), 1)
        if gr == self._gr_db and peak == self._peak_db:
            return
        self._gr_db = gr
        self._peak_db = peak
        self.refresh()

    def set_bypassed(self, bypassed: bool) -> None:
        if bypassed == self._bypassed:
            return
        self._bypassed = bypassed
        self.refresh()

    def _draw(self, ctx) -> None:
        shade = INACTIVE_SHADE if self._bypassed else 1.0
        bx = ctx.width
        h = ctx.height
        bar_y0 = h - _BAR_H
        bar_y1 = h
        bar_x0 = _PAD_X
        bar_x1 = bx - _PAD_X
        bar_w = max(0, bar_x1 - bar_x0)

        text_y = 5
        ctx.draw_text((_PAD_X, text_y), "GR", fill=shade_color(_LABEL, shade), font=self._font)
        val_text = "--" if self._gr_db is None else f"-{self._gr_db:.1f}dB"
        val_color = shade_color(_VALUE, shade) if self._gr_db is not None else shade_color(_LABEL, shade)
        vw, _ = get_text_size(val_text, self._font)
        ctx.draw_text((bx - _PAD_X - vw, text_y), val_text, fill=val_color, font=self._font)

        track = shade_color(_TRACK, shade)
        ctx.draw_rectangle(Box(bar_x0, bar_y0, bar_x1, bar_y1), fill=track)
        if self._gr_db is not None and self._gr_db > 0.0 and bar_w > 0:
            fill_w = int(round(bar_w * (self._gr_db / _GR_MAX_DB)))
            if fill_w > 0:
                ctx.draw_rectangle(Box(bar_x0, bar_y0, bar_x0 + fill_w, bar_y1), fill=shade_color(_VALUE, shade))
        if self._peak_db is not None and self._peak_db > 0.0 and bar_w > 0 and not self._bypassed:
            px = bar_x0 + int(round(bar_w * (self._peak_db / _GR_MAX_DB)))
            px = max(bar_x0, min(bar_x1 - 1, px))
            ctx.draw_rectangle(Box(px, bar_y0 - 2, px + 1, bar_y1), fill=_PEAK)

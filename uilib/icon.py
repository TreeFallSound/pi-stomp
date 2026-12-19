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

import pygame

from collections.abc import Callable
from typing import TYPE_CHECKING

import common.util as util
from uilib.box import Box
from uilib.glyphs import ExpressionPedalGlyph, KnobGlyph
from uilib.glyphs.tint import tint_mask
from uilib.text import TextWidget

if TYPE_CHECKING:
    from common.parameter import Parameter


class Icon(TextWidget):
    """A simple icon with a text string.

    The icon graphic is a cached `Glyph` (`KnobGlyph` or `ExpressionPedalGlyph`)
    rendered into an RGBA surface and blitted at the left of the widget. Color
    is baked into the glyph at `add_knob()`/`add_pedal()` time (the widget's
    `fgnd_color` at that moment). Text is drawn to the right of the icon, with a
    thin value meter along the bottom edge.
    """

    def __init__(self, box, text="", text_color=None, height=13, outline_width=2, bar_height=3, **kwargs):
        self.height = height
        self.outline_width = outline_width
        self.bar_height = bar_height
        self._glyph = None  # set by add_knob/add_pedal
        self.progress = None  # value 0.0-1.0 for the meter fill
        self._label_unsub: Callable[[], None] | None = None
        self._progress_unsub: Callable[[], None] | None = None

        super(Icon, self).__init__(box, text=text, **kwargs)

        self.text_color = text_color if text_color is not None else self.fgnd_color

    def bind_label(self, param: "Parameter", label_fn: Callable[["Parameter"], str]) -> None:
        """Subscribe the icon's text to a live-value label (transport's
        ♩=120, Playing/Stopped). Unsubscribed in destroy()."""
        self._label_unsub = param.subscribe(lambda _: self.set_text(label_fn(param)))

    def bind_progress(self, param: "Parameter") -> None:
        """Drive the meter from a parameter's live value across its extents.
        Unsubscribed in destroy()."""

        def follow(p: "Parameter") -> None:
            self.set_progress(
                util.to_normalized(p.value, p.minimum, p.maximum, p.is_logarithmic)
            )

        follow(param)
        self._progress_unsub = param.subscribe(follow)

    def destroy(self) -> None:
        if self._label_unsub is not None:
            self._label_unsub()
            self._label_unsub = None
        if self._progress_unsub is not None:
            self._progress_unsub()
            self._progress_unsub = None
        super().destroy()

    def add_knob(self):
        self._glyph = KnobGlyph(self.height)

    def add_pedal(self):
        self._glyph = ExpressionPedalGlyph(self.height)

    def set_progress(self, progress):
        """Set meter value (0.0-1.0) for the fill."""
        new = max(0.0, min(1.0, progress)) if progress is not None else None
        if new == self.progress:
            return
        self.progress = new
        if self.visible and self.parent:
            self.refresh()

    def _draw(self, ctx):
        h_margin, v_margin = self._get_margins()
        extra = self.outline
        hroom = ctx.width - h_margin - extra
        vroom = ctx.height - v_margin - extra
        if hroom < 0 or vroom < 0:
            return

        h_margin = 1
        loc = (h_margin, v_margin - 2)

        # Blit the cached glyph alpha-mask (knob or expression pedal) at the
        # left, vertically centered in the widget, tinted to the icon colour.
        if self._glyph is not None:
            mask = self._glyph.render()
            ox, oy = ctx._f().topleft
            # Vertically center the square glyph in the widget height.
            gy = loc[1] + (ctx.height - mask.get_height()) // 2
            ctx.surface.blit(tint_mask(mask, self.fgnd_color), (loc[0] + ox, gy + oy))

        text_x = loc[0] + self.height + h_margin
        text_y = loc[1]

        ctx.draw_text((text_x, text_y), self.text, fill=self.text_color, font=self.font)

        # Value meter along the bottom edge: dim full-range track + bright fill,
        # ending 1px short of the right edge.
        bar_x0 = h_margin
        bar_x1 = ctx.width - 1
        bar_y0 = ctx.height - self.bar_height
        c = pygame.Color(self.text_color)
        track = (c.r // 4, c.g // 4, c.b // 4)
        ctx.draw_rectangle(Box(bar_x0, bar_y0, bar_x1, ctx.height), fill=track)
        if self.progress is not None and self.progress > 0:
            fill_w = int((bar_x1 - bar_x0) * self.progress)
            if fill_w > 0:
                ctx.draw_rectangle(Box(bar_x0, bar_y0, bar_x0 + fill_w, ctx.height), fill=self.text_color)

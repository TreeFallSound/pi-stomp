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

from uilib.glyphs.badge import BadgeGlyph
from uilib.misc import INACTIVE_SHADE, get_text_size, shade_color
from uilib.widget import Widget

_BG = (0, 0, 0)
_READOUT_COLOR = (200, 200, 200)
_BADGE_GAP = 3
_SEG_GAP = 4

Segment = str | BadgeGlyph


class ReadoutBar(Widget):
    """Overrides `Widget._draw_badge` (not the storage) so the badge tracks
    whatever text is currently shown, drawn beside it rather than in the
    base's fixed left-edge corner. Uses the inherited `_badge`/`set_badge()`
    directly — no shadow field needed now that `_draw_badge` is the one
    call site every widget's override feeds into."""

    def __init__(self, box, font, **kwargs) -> None:
        kwargs.setdefault("bkgnd_color", _BG)
        super().__init__(box=box, **kwargs)
        self._font = font
        self._text = ""
        self._subtitle = ""
        self._left: tuple[Segment, ...] = ()
        self._right: tuple[Segment, ...] = ()
        self._message: str | None = None
        self._bypassed = False

    def set_text(self, text: str) -> None:
        if text == self._text:
            return
        self._text = text
        self.refresh()

    def set_subtitle(self, subtitle: str) -> None:
        if subtitle == self._subtitle:
            return
        self._subtitle = subtitle
        self.refresh()

    def set_content(self, left: tuple[Segment, ...], right: tuple[Segment, ...] = ()) -> None:
        if self._message is None and left == self._left and right == self._right:
            return
        self._left, self._right = left, right
        self._message = None
        self.refresh()

    def set_message(self, message: str) -> None:
        if self._message == message:
            return
        self._message = message
        self.refresh()

    def set_bypassed(self, bypassed: bool) -> None:
        if bypassed == self._bypassed:
            return
        self._bypassed = bypassed
        self.refresh()

    def _draw_erase(self, ctx) -> None:
        ctx.draw_rectangle(ctx.dirty_bounds, fill=_BG)

    def _run_width(self, run: tuple[Segment, ...]) -> int:
        w = 0
        for i, seg in enumerate(run):
            w += _SEG_GAP if i else 0
            w += get_text_size(seg, self._font)[0] if isinstance(seg, str) else seg.width
        return w

    def _draw_run(self, ctx, run: tuple[Segment, ...], x: int, color: tuple[int, int, int]) -> None:
        for i, seg in enumerate(run):
            x += _SEG_GAP if i else 0
            if isinstance(seg, str):
                tw, th = get_text_size(seg, self._font)
                ctx.draw_text((x, (ctx.height - th) // 2), seg, fill=color, font=self._font)
                x += tw
            else:
                ctx.paste(seg.render(), (x, (ctx.height - seg.height) // 2))
                x += seg.width

    def _draw(self, ctx) -> None:
        color = shade_color(_READOUT_COLOR, INACTIVE_SHADE if self._bypassed else 1.0)
        if self._message is not None:
            ctx.draw_text((6, 1), self._message, fill=color, font=self._font)
            return
        if self._left or self._right:
            if self._left:
                self._draw_run(ctx, self._left, 6, color)
            if self._right:
                self._draw_run(ctx, self._right, ctx.width - 6 - self._run_width(self._right), color)
            return
        if self._text:
            text_x = 6
            if self._badge is not None:
                text_x += self._badge.width + _BADGE_GAP
            ctx.draw_text((text_x, 1), self._text, fill=color, font=self._font)
        if self._subtitle:
            sw, _ = get_text_size(self._subtitle, self._font)
            sub_x = ctx.width - sw - 6
            ctx.draw_text((sub_x, 1), self._subtitle, fill=color, font=self._font)

    def _draw_badge(self, ctx) -> None:
        """Encoder-binding badge for the currently displayed text, e.g. which
        tweak encoder edits the selected control (§9 step 6: this is where
        the selection-dependent badge lives, not on the widget it edits)."""
        if self._badge is None or self._message is not None:
            return
        by = (ctx.height - self._badge.height) // 2
        ctx.paste(self._badge.render(), (6, by))

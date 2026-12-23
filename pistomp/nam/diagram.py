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


"""The Out2 → pedal → In2 diagram, one row of widgets measured from the dial's ring."""

from __future__ import annotations

from enum import Enum, auto

from common.color import SELECT_COLOR, ColorRGB
from common.fonts import font_path
from common.param_roles import ParamRole
from uilib.arc_dial import ArcDialWidget, DialVariant
from uilib.box import Box
from uilib.config import Config
from uilib.glyphs.arc_ring import ArcRingGlyph
from uilib.glyphs.badge import BadgeGlyph
from uilib.glyphs.signal_path import arrow, stompbox
from uilib.glyphs.tint import tint_mask
from uilib.paint import PaintContext
from uilib.pygame_init import font as make_font
from uilib.widget import Widget

DIM: ColorRGB = (140, 140, 150)
TEXT: ColorRGB = (215, 215, 222)
GREEN: ColorRGB = (0, 190, 85)
RED: ColorRGB = (235, 75, 65)
_AMBER: ColorRGB = (195, 135, 40)

_RADIUS = 39
_RING_W = 87
_CENTRE_Y = 134
_MARGIN = 10
_GAP = 7
_ARROW_W = 24
_PEDAL_W, _PEDAL_H = 50, 88
_OUT2_X = _MARGIN + _RING_W // 2
_PEDAL_X = 160 - _PEDAL_W // 2
_IN2_X = 320 - _OUT2_X

# A ring with its label above it.
_CELL_W, _CELL_TOP, _CELL_H = 100, 72, 112
_LABEL_Y = _CENTRE_Y - _RING_W // 2 - 10 - _CELL_TOP
_RING_NUDGE = 3  # how far ArcDialWidget draws its ring below _cy()


def _cell(cx: int) -> Box:
    return Box.xywh(cx - _CELL_W // 2, _CELL_TOP, _CELL_W, _CELL_H)


class DriveDial(ArcDialWidget):
    def __init__(self, minimum: float, maximum: float, parent: Widget) -> None:
        super().__init__(
            box=_cell(_OUT2_X),
            label="",
            minimum=minimum,
            maximum=maximum,
            color=_AMBER,
            formatter=lambda v: (f"{v:.1f}", "dB"),
            parent=parent,
            radius=_RADIUS,
            variant=DialVariant.LARGE,
            empty_color=(38, 30, 14),
            value_fg=TEXT,
            unit_fg=DIM,
        )
        self.set_badge(BadgeGlyph("3"))

    def symbol_for(self, role: ParamRole) -> str | None:
        return "MASTER"

    def _cy(self) -> int:
        return _CENTRE_Y - _CELL_TOP - _RING_NUDGE

    def _draw(self, ctx: PaintContext) -> None:
        super()._draw(ctx)
        # ArcDialWidget capitalises its label; this one matches the chassis.
        color = SELECT_COLOR if self.selected else DIM
        ctx.draw_text((_CELL_W // 2, _LABEL_Y), "Out2", fill=color, font=self._label_font, anchor="mm")


class Reading(Enum):
    OK = auto()
    CLIPPED = auto()
    NO_SIGNAL = auto()


class InputRing(Widget):
    """The dial's ring without its handle: a reading, not a control."""

    _RANGE_DB = 40.0
    _FLOOR_DB = -60.0

    def __init__(self, parent: Widget) -> None:
        super().__init__(box=_cell(_IN2_X), bkgnd_color=(0, 0, 0), parent=parent)
        self._glyph = ArcRingGlyph(_RADIUS)
        self._reading = Reading.OK
        self._db: float | None = None
        self._font = Config().get_font("default")
        self._bold = Config().get_font("default_title")
        self._label_font = Config().get_font("arc_label_lg")

    def set(self, reading: Reading, db: float | None) -> None:
        """`db` is relative to clipping; None if there is nothing to show."""
        db = None if db is None or db < self._FLOOR_DB else round(db, 1)
        if (reading, db) == (self._reading, self._db):
            return
        self._reading, self._db = reading, db
        self.refresh()

    def _draw(self, ctx: PaintContext) -> None:
        cx, cy = _CELL_W // 2, _CENTRE_Y - _CELL_TOP
        ctx.draw_text((cx, _LABEL_Y), "In2", fill=DIM, font=self._label_font, anchor="mm")
        if self._reading is not Reading.OK:
            clipped = self._reading is Reading.CLIPPED
            fill, color, empty = 1.0 if clipped else 0.0, RED, (60, 20, 18)
        else:
            fill = 0.0 if self._db is None else max(0.0, min(1.0, 1 + self._db / self._RANGE_DB))
            color, empty = GREEN, (34, 36, 42) if self._db is None else (12, 40, 22)
        half = self._glyph.half_size
        ctx.paste(self._glyph.render(fill, color, empty), (cx - half, cy - half))

        if self._reading is Reading.CLIPPED:
            ctx.draw_text((cx, cy), "CLIP", fill=RED, font=self._bold, anchor="mm")
        elif self._db is None or self._reading is Reading.NO_SIGNAL:
            fg = RED if self._reading is Reading.NO_SIGNAL else DIM
            ctx.draw_text((cx, cy), "--", fill=fg, font=self._font, anchor="mm")
        else:
            ctx.draw_text((cx, cy - 7), f"{self._db:.1f}", fill=TEXT, font=self._font, anchor="mm")
            ctx.draw_text((cx, cy + 10), "dB", fill=DIM, font=self._font, anchor="mm")


class Arrow(Widget):
    def __init__(self, x: int, parent: Widget) -> None:
        super().__init__(box=Box.xywh(x, _CENTRE_Y - 6, _ARROW_W + 1, 13), bkgnd_color=(0, 0, 0), parent=parent)
        self._color: ColorRGB = DIM

    @classmethod
    def before_pedal(cls, parent: Widget) -> Arrow:
        return cls(_PEDAL_X - _GAP - _ARROW_W, parent)

    @classmethod
    def after_pedal(cls, parent: Widget) -> Arrow:
        return cls(_PEDAL_X + _PEDAL_W + _GAP, parent)

    def set_color(self, color: ColorRGB) -> None:
        if color != self._color:
            self._color = color
            self.refresh()

    def _draw(self, ctx: PaintContext) -> None:
        ctx.paste(tint_mask(arrow(_ARROW_W), self._color), (0, 0))


class Pedal(Widget):
    def __init__(self, parent: Widget) -> None:
        super().__init__(
            box=Box.xywh(_PEDAL_X, _CENTRE_Y - _PEDAL_H // 2, _PEDAL_W, _PEDAL_H), bkgnd_color=(0, 0, 0), parent=parent
        )
        self._found = True
        self._font = make_font(font_path("DejaVuSans.ttf"), 33)

    def set_found(self, found: bool) -> None:
        if found != self._found:
            self._found = found
            self.refresh()

    def _draw(self, ctx: PaintContext) -> None:
        ctx.paste(tint_mask(stompbox(_PEDAL_W, _PEDAL_H, dashed=not self._found), DIM), (0, 0))
        if not self._found:
            ctx.draw_text((_PEDAL_W // 2, _PEDAL_H // 2), "?", fill=DIM, font=self._font, anchor="mm")

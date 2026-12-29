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

import time

import pygame

from common.contexts import (
    BindingDecl, ContextKind, ContextRef, ControlClass, ControlRef, EventKind, ParamEffect,
)
from common.parameter import Symbol
from common.parameter_editing import EditContext
from pistomp.input.dispatch import resolve_local, fire
from pistomp.input.event import ControllerEvent, EncoderEvent
from uilib.box import Box
from uilib.config import Config
from uilib.dialog import Dialog
from uilib.glyphs.badge import BadgeGlyph
from uilib.glyphs.parameter_graph import BAR_WIDTH, render_parameter_bars
from uilib.misc import InputEvent, WidgetAlign, get_text_size
from uilib.paint import PaintContext
from uilib.single_value_body import BAR_UNFILLED, WHITE, YELLOW, SingleValueBody
from uilib.text import TextWidget
from uilib.widget import Widget

_MAX_LABEL_X = 220
_LABEL_RIGHT_MARGIN = 6


class _DialogBody(SingleValueBody):
    def refresh(self, box: Box | None = None):
        if self.parent is not None and self.visible:
            assert isinstance(self.parent, Dialog)
            region = box if box is not None else self.box
            assert region is not None
            self.parent.redraw_region(region)


class _LegacyNumericBody(_DialogBody):
    def _bar_count(self, width: int) -> int:
        return 60

    def _bar_origin(self) -> tuple[int, int]:
        return 10, 80

    def _draw_numeric(self, ctx: PaintContext) -> None:
        self._center_text(ctx, self.edit_context.display(self.parameter.value), 23, YELLOW)
        log = self.parameter.is_logarithmic and 0 < self.minimum < self.maximum
        ratio = self.maximum / self.minimum if log else None
        count = self._bar_count(ctx.width)
        left, bottom = self._bar_origin()
        filled = self._filled_bars(self.parameter.value)
        frame = ctx.frame
        assert frame is not None
        for start, end, color in ((0, filled, YELLOW), (filled, count, BAR_UNFILLED)):
            if start < end:
                image = render_parameter_bars(count, ratio, color)
                area = pygame.Rect(start * BAR_WIDTH, 0, (end - start) * BAR_WIDTH, count + 1)
                ctx.surface.blit(image, (frame.x0 + left + area.x, frame.y0 + bottom - count), area)
        font = Config().get_font("default")
        for x, value in ((0, self.minimum), (_MAX_LABEL_X, self.maximum)):
            text = self.edit_context.display(value)
            width, _ = get_text_size(text, font)
            offset = int((int(width * 1.2) - width) / 2)
            left = max(0, min(x + offset, ctx.width - _LABEL_RIGHT_MARGIN - width))
            ctx.draw_text((left, bottom), text, fill=WHITE, font=font)


class Parameterdialog(Dialog):
    """Parameter editing with Close or timeout, independent of plugin chrome."""

    @staticmethod
    def title_for(edit_context: EditContext) -> str:
        parameter = edit_context.parameter
        if parameter.instance_id is None:
            return parameter.name
        return f"{parameter.instance_id}:{parameter.name}"

    def __init__(
        self, stack, edit_context: EditContext, width, height, title: str | None = None,
        title_font=None, timeout=None, *, enum_graph: bool = False, **kwargs,
    ):
        self._init_attrs(Widget.INH_ATTRS, kwargs)
        self.stack = stack
        super().__init__(width, height, title or self.title_for(edit_context), title_font, **kwargs)
        self.edit_context = edit_context
        self.parameter = edit_context.parameter
        self.minimum, self.maximum = edit_context.extents
        self._tweak_id: int | None = None
        self.timeout = timeout
        self.expiry_time = None
        if self.timeout:
            self.reset_timeout()
        if enum_graph:
            self.body = _DialogBody(
                self, Box.xywh(0, 0, width, height - 30), edit_context, kind="enum_graph",
            )
        else:
            self.body = _LegacyNumericBody(
                self, Box.xywh(0, 0, width, height), edit_context, kind="numeric",
            )
        self.steps = self.body.steps
        if self.timeout is None:
            button = TextWidget(
                box=Box.xywh(108, 100, 0, 0), text="Close", parent=self,
                outline=1, sel_width=3, outline_radius=5, align=WidgetAlign.NONE, name="ok_btn",
            )
            button.set_selected(True)

    def _draw_badge(self, ctx) -> None:
        if self._badge is not None:
            ctx.paste(self._badge.render(), (4, 4))

    def set_tweak_binding(self, tweak_id: int | None) -> None:
        """Claim a tweak encoder independently of the visible badge."""
        self._tweak_id = tweak_id

    def set_tweak_badge(self, tweak_id: int | None, badge: BadgeGlyph | None) -> None:
        self.set_tweak_binding(tweak_id)
        self.set_badge(badge)

    def reset_timeout(self):
        if self.timeout is not None:
            self.expiry_time = time.time() + self.timeout

    def tick(self):
        if self.expiry_time and time.time() > self.expiry_time:
            self.pop()

    def update_value(self, new_value: float) -> None:
        self.reset_timeout()
        self.parameter.preview(new_value)

    def parameter_value_change(self, direction, count: int = 1, multiplier: float = 1.0):
        self.reset_timeout()
        self.body.step(direction, count, multiplier)

    def input_event(self, event):
        if event == InputEvent.CLICK:
            self.pop()
        elif event == InputEvent.LEFT:
            self.parameter_value_change(-1)
        elif event == InputEvent.RIGHT:
            self.parameter_value_change(1)
        else:
            return False
        return True

    def input_step(self, direction: int, count: int, multiplier: float = 1.0) -> bool:
        # One update per batch avoids an LCD push per detent on NAV-only hardware.
        self.parameter_value_change(1 if direction > 0 else -1, count, multiplier)
        return True

    def declare_bindings(self) -> tuple[BindingDecl, ...]:
        if self._tweak_id is None:
            return ()
        return (
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=self._tweak_id),
                event_kind=EventKind.ROTATE,
                effects=(ParamEffect(plugin=None, symbol=self.parameter.symbol, commit=False),),
                context=ContextRef(kind=ContextKind.PANEL, name="parameter_dialog"),
            ),
        )

    def on_event(self, event: ControllerEvent) -> bool:
        if not isinstance(event, EncoderEvent):
            return False
        rows = self.declare_bindings()
        control_id = event.controller.id
        for cls in (ControlClass.TWEAK, ControlClass.VOLUME):
            decl = resolve_local(rows, ControlRef(cls=cls, id=control_id), EventKind.ROTATE)
            if decl is not None:
                return fire(decl, self, event)
        if self.pass_to_panel_below(event):
            self.reset_timeout()
            return True
        return False

    def edit_symbol(self, symbol: Symbol, rotations: int, multiplier: float = 1.0) -> bool:
        if symbol != self.parameter.symbol:
            return False
        self.parameter_value_change(1 if rotations > 0 else -1, abs(rotations), multiplier)
        return True

    def pop(self):
        # VU calibration reuses its dialog without destroying it.
        self.body.unsubscribe()
        if self.parent:
            self.stack.pop_panel(self)
        self.expiry_time = None

    def destroy(self):
        self.body.unsubscribe()
        super().destroy()

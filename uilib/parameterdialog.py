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

from collections.abc import Callable
from functools import lru_cache
import time

import pygame
import pygame._freetype
from typing_extensions import override

from common.contexts import (
    BindingDecl,
    ContextKind,
    ContextRef,
    ControlClass,
    ControlRef,
    EventKind,
    ParamEffect,
)
import common.util as util
from common.color import SELECT_COLOR, ColorRGB
from common.parameter import Parameter, Symbol, Type
from common.parameter_editing import EditContext, ParameterSteps, effective_multiplier
from pistomp.input.dispatch import resolve_local, fire
from pistomp.input.event import ControllerEvent, EncoderEvent
from uilib.box import Box
from uilib.config import Config
from uilib.coverage import lightness
from uilib.glyphs.badge import BadgeGlyph
from uilib.glyphs.fade import fade_color, render_fade
from uilib.glyphs.outline import render_rounded_outline
from uilib.glyphs.rounded_rect import render_rounded_mask
from uilib.misc import InputEvent, WidgetAlign, get_line_height, get_text_size, truncate_middle
from uilib.paint import PaintContext
from uilib.panel import RoundedPanel
from uilib.radius import Radius
from uilib.ruler import LABEL_COLOR, Ruler
from uilib.text import Button, TextWidget
from uilib.text_raster import text_extent
from uilib.bar_graph import GRAPH_H, GRAPH_W, LIT, BarGraph
from uilib.widget import Widget

_BORDER = 1.5
_RADIUS = 10
_WIDTH = 288
_TEXT_PAD = 12
_TEXT_W = _WIDTH - 2 * _TEXT_PAD
_INK_INSET = 1  # from the text's box to the ink of its outer letters, on both sides
_PAD = (_WIDTH - GRAPH_W) // 2  # sides of the graph, to match the text's gap from the top border
_HEADER_Y = 13
_GRAPH_Y = 40
_SUBTITLE_Y = 34  # over the graph, where its bars are still short
_SUBTITLE_W = 176
_RULER_Y = _GRAPH_Y + GRAPH_H + 5
_FRAME_H = 149
_CLOSE_FRAME_H = _FRAME_H + 2  # with Close, the ruler needs more room above it
_CLOSE_W = 68
_CLOSE_H = 26
_CLOSE_RADIUS = 4
_CLOSE_X = (_WIDTH - _CLOSE_W) // 2
_CLOSE_Y = _CLOSE_FRAME_H - _CLOSE_H // 2 - 1  # centred on the bottom border
_TITLE_LIFT = 7  # the name row stands in for a title bar, which Dialog centres its body without

_WHITE: ColorRGB = (255, 255, 255)
_TINT_LIGHTNESS = 0.1519  # of the background's top edge, in every plugin's colour
_YELLOW_TINT_LIGHTNESS = 0.184  # a yellow as dark as the others looks black


def _tint(accent: ColorRGB) -> tuple[float, float, float]:
    r, g, b = accent
    yellow = min(r, g) > 0.7 * max(r, g) and b < 0.5 * min(r, g)
    # Lightness goes by the cube root of light, and light by the square of a channel.
    scale = ((_YELLOW_TINT_LIGHTNESS if yellow else _TINT_LIGHTNESS) / lightness(accent)) ** 1.5
    return r * scale, g * scale, b * scale


def _paint_tint(ctx: PaintContext, tint: tuple[float, float, float] | None, x: int = 0, y: int = 0) -> None:
    """Paint what of the dialog's background is behind a widget at ``x``, ``y`` in it."""
    if tint is not None:
        ctx.paste(render_fade(_WIDTH, _FRAME_H, tint), (-x, -y))


def _see_through(color: ColorRGB, ground: ColorRGB) -> ColorRGB:
    """What ``color`` becomes over ``ground``, if on black it is white that lets some of it through."""
    r, g, b = (round(top + (255 - top) * below / 255) for top, below in zip(color, ground))
    return r, g, b


def _left_aligned(text: str, font: pygame._freetype.Font) -> int:
    return round(_INK_INSET - text_extent(text, font).left)


def _right_aligned(text: str, font: pygame._freetype.Font) -> int:
    # Every digit counts as a 0, or a number would shake as it changes.
    last = text_extent("0" if text[-1].isdigit() else text[-1], font)
    return round(_TEXT_W - _INK_INSET - text_extent(text, font).advance + last.advance - last.right)


@lru_cache(maxsize=2)
def _shape(has_close: bool) -> pygame.Surface:
    """The frame, plus the part of the Close button that hangs below it."""
    mask = pygame.Surface((_WIDTH, _CLOSE_Y + _CLOSE_H), pygame.SRCALPHA)
    mask.fill((255, 255, 255, 0))
    frame_h = _CLOSE_FRAME_H if has_close else _FRAME_H
    mask.blit(render_rounded_mask(_WIDTH, frame_h, Radius.uniform(_RADIUS), _WHITE), (0, 0))
    if has_close:
        button = render_rounded_mask(_CLOSE_W, _CLOSE_H, Radius.uniform(_CLOSE_RADIUS), _WHITE)
        mask.blit(button, (_CLOSE_X, _CLOSE_Y), special_flags=pygame.BLEND_RGBA_MAX)
    return mask


class _Source(TextWidget):
    @override
    def _draw_erase(self, ctx: PaintContext) -> None:
        pass


class _Close(Button):
    @override
    def _draw_selection(self, ctx: PaintContext) -> None:
        ring = render_rounded_outline(ctx.width, ctx.height, Radius.uniform(_CLOSE_RADIUS), SELECT_COLOR, _BORDER)
        ctx.paste(ring, (0, 0))


class _Header(Widget):
    _VALUE_GAP = 10
    _BADGE_Y = 3
    _BADGE_GAP = 5
    _LINE_PITCH = _SUBTITLE_Y - _HEADER_Y

    def __init__(
        self,
        *,
        name: str,
        value: str,
        extremes: tuple[str, str],
        wrap: bool,
        tint: tuple[float, float, float] | None,
        parent: Widget,
    ) -> None:
        self.name = name
        self.value = value
        self._wrap = wrap
        self._tint = tint
        self._font = Config().get_font("default")
        # Room for the widest value so far, so the name keeps its length as the value changes.
        self._value_room = max(get_text_size(text, self._font)[0] for text in (value, *extremes))
        height = self._LINE_PITCH + get_line_height(self._font)
        super().__init__(box=Box.xywh(_TEXT_PAD, _HEADER_Y, _TEXT_W, height), parent=parent)

    def set_value(self, value: str) -> None:
        if value == self.value:
            return
        old_w, new_w = (get_text_size(text, self._font)[0] for text in (self.value, value))
        self.value = value
        if new_w > self._value_room:
            self._value_room = new_w
            self._repaint()
            return
        assert self.box is not None
        width = max(old_w, new_w) + 2 * _INK_INSET
        self.refresh(Box.xywh(_TEXT_W - width, 0, width, get_line_height(self._font)).offset(self.box))

    @override
    def set_badge(self, badge: BadgeGlyph | None) -> None:
        if badge != self._badge:
            self._badge = badge
            self._repaint()

    def _repaint(self) -> None:
        # The second line overlaps the graph, so only the whole dialog can redraw it.
        assert self.parent is not None
        self.parent.refresh()

    def _lines(self) -> list[str]:
        badge_room = self._badge.width + self._BADGE_GAP if self._badge is not None else 0
        width = _TEXT_W - self._value_room - self._VALUE_GAP - badge_room
        words = self.name.split()
        n = len(words)
        while self._wrap and n > 1 and get_text_size(" ".join(words[:n]), self._font)[0] > width:
            n -= 1
        lines = [truncate_middle(" ".join(words[:n]), self._font, width)]
        if n < len(words):
            lines.append(truncate_middle(" ".join(words[n:]), self._font, _SUBTITLE_W - badge_room))
        return lines

    @override
    def _draw_erase(self, ctx: PaintContext) -> None:
        super()._draw_erase(ctx)
        _paint_tint(ctx, self._tint, _TEXT_PAD, _HEADER_Y)

    def _draw(self, ctx: PaintContext) -> None:
        for i, line in enumerate(self._lines()):
            ctx.draw_text((_left_aligned(line, self._font), i * self._LINE_PITCH), line, fill=_WHITE, font=self._font)
        ctx.draw_text((_right_aligned(self.value, self._font), 0), self.value, fill=LIT, font=self._font)

    def _draw_badge(self, ctx: PaintContext) -> None:
        if self._badge is not None:
            lines = self._lines()
            x = get_text_size(lines[-1], self._font)[0] + self._BADGE_GAP
            ctx.paste(self._badge.render(), (x, (len(lines) - 1) * self._LINE_PITCH + self._BADGE_Y))


class Parameterdialog(RoundedPanel):
    def __init__(
        self,
        stack,
        edit_context: EditContext,
        *,
        title: str | None = None,
        source_name: str | None = None,
        outline_color: ColorRGB | None = None,
        timeout=None,
        **kwargs,
    ):
        self._has_close = timeout is None
        self._tint = _tint(outline_color) if outline_color is not None else None
        super().__init__(
            radius=_RADIUS,
            # Room for the button even without one, so every dialog sits at the same height.
            box=Box.xywh(0, 0, _WIDTH, _CLOSE_Y + _CLOSE_H),
            align=WidgetAlign.CENTRE,
            outline=2,
            outline_color=outline_color or _WHITE,
            **kwargs,
        )
        self.stack = stack
        self.edit_context = edit_context
        self.parameter = edit_context.parameter
        self.minimum, self.maximum = edit_context.extents
        self._tweak_id: int | None = None
        self.steps = ParameterSteps.for_parameter(self.parameter, (self.minimum, self.maximum))

        self.timeout = timeout
        self.expiry_time = None
        if self.timeout:
            self.reset_timeout()

        logarithmic = self.parameter.is_logarithmic and 0.0 < self.minimum < self.maximum
        extremes = (edit_context.display(self.minimum), edit_context.display(self.maximum))
        self.header = _Header(
            name=title or self.parameter.name,
            value=edit_context.display(self.parameter.value),
            extremes=extremes,
            wrap=source_name is None,
            tint=self._tint,
            parent=self,
        )
        self.graph = BarGraph(
            x=_PAD, y=_GRAPH_Y, log_ratio=self.maximum / self.minimum if logarithmic else None, parent=self
        )
        self.source_label: TextWidget | None = None
        if source_name is not None:
            font = Config().get_font("small")
            text = truncate_middle(source_name, font, _SUBTITLE_W)
            height = get_line_height(font)
            ground = fade_color(_FRAME_H, self._tint, _SUBTITLE_Y + height // 2) if self._tint is not None else (0, 0, 0)
            self.source_label = _Source(
                box=Box.xywh(_TEXT_PAD + _left_aligned(text, font), _SUBTITLE_Y, get_text_size(text, font)[0], height),
                text=text,
                font=font,
                fgnd_color=_see_through(LABEL_COLOR, ground),
                bkgnd_color=ground,
                align=WidgetAlign.NONE,
                parent=self,
            )
        Ruler(
            x=_PAD,
            y=_RULER_Y,
            width=GRAPH_W,
            minimum=self.minimum,
            maximum=self.maximum,
            logarithmic=logarithmic,
            whole=self.parameter.type is Type.INTEGER,
            end_labels=extremes if edit_context.format_value is not None else None,
            parent=self,
        )
        if self._has_close:
            font = Config().get_font("small")
            close = _Close(
                box=Box.xywh(_CLOSE_X, _CLOSE_Y, _CLOSE_W, _CLOSE_H),
                text="Close",
                font=font,
                v_margin=(_CLOSE_H - get_text_size("Close", font)[1]) // 2,
                outline=0,
                outline_radius=_CLOSE_RADIUS,
                parent=self,
                action=lambda _e, _d: self.pop(),
            )
            close.set_selected(True)
        self._show_value()
        self._unsub: Callable[[], None] | None = self.parameter.subscribe(self._on_param_changed)

    @override
    def _shape_mask(self) -> pygame.Surface:
        return _shape(self._has_close)

    @override
    def _draw_erase(self, ctx: PaintContext) -> None:
        super()._draw_erase(ctx)
        _paint_tint(ctx, self._tint)

    @override
    def _draw(self, ctx: PaintContext) -> None:
        # Painted before the children, so the button covers the border it straddles.
        self._paint_outline(ctx, _CLOSE_FRAME_H if self._has_close else _FRAME_H, _BORDER)

    @override
    def _draw_outline(self, ctx: PaintContext) -> None:
        pass

    def _adjust_box(self):
        super()._adjust_box()
        if self.parent is not None and self.box is not None:
            self.box.y0 -= _TITLE_LIFT
            self.box.y1 -= _TITLE_LIFT

    def _on_param_changed(self, param: Parameter) -> None:
        """Every redraw path runs through here: our own detents write
        `parameter.value` and land back on this observer, same as a tweak encoder
        or a MOD-UI echo does."""
        self.steps.set_value(param.value)
        self._show_value()

    def _unsubscribe(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    def _show_value(self) -> None:
        value = self.parameter.value
        self.header.set_value(self.edit_context.display(value))
        # A log position is undefined at or below zero, where a port can sit until it first syncs.
        clamped = min(self.maximum, max(self.minimum, value))
        self.graph.set_position(
            util.to_normalized(clamped, self.minimum, self.maximum, self.parameter.is_logarithmic)
            if self.maximum > self.minimum
            else 0.0
        )

    def set_tweak_badge(self, tweak_id: int | None, badge: BadgeGlyph | None) -> None:
        """Record the badged tweak encoder id and paint its glyph. `tweak_id`
        is the 1/2/3 the binding table keys on; the glyph is purely visual."""
        self._tweak_id = tweak_id
        self.header.set_badge(badge)

    def reset_timeout(self):
        if self.timeout is not None:
            self.expiry_time = time.time() + self.timeout

    def tick(self):
        if self.expiry_time and time.time() > self.expiry_time:
            self.pop()

    def update_value(self, new_value: float) -> None:
        """Update display with new value (controller already calculated it)."""
        self.reset_timeout()
        self.parameter.preview(new_value)

    def parameter_value_change(self, direction, count: int = 1, multiplier: float = 1.0):
        self.reset_timeout()

        delta = int(
            round(effective_multiplier(multiplier, self.parameter, self.minimum, self.maximum) * direction * count)
        )
        if self.edit_context.inverted:
            delta = -delta
        if delta == 0:
            return
        new_value = self.steps.move(delta)
        if new_value == self.parameter.value:
            return

        self.parameter.preview(new_value)
        self.edit_context.commit(self.parameter, new_value)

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
        # A value slider has no intermediate states worth rendering: apply the
        # whole batch at once. On v2 the nav encoder is the only encoder, so
        # this is the sole path into the dialog and a fast spin would otherwise
        # cost one render + LCD push per detent. `multiplier` is the encoder's
        # speed factor, which the nav path otherwise discards.
        self.parameter_value_change(1 if direction > 0 else -1, count, multiplier)
        return True

    # ── table-driven tweak routing ────────────────────────────────────────
    # A tweak turn while this dialog is the top of the stack must edit the
    # dialog's parameter, not the tweak's pedalboard-bound parameter beneath
    # (the leak via Modhandler._handle_encoder — see input/README.md). We
    # declare a PANEL row for the badged tweak so the binding table resolves
    # it here, same shape as PluginPanel/ParameterWindow.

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
        # The dialog edits a single parameter; the ParamEffect carries its
        # symbol. Forward to the same step+commit path NAV uses.
        if symbol != self.parameter.symbol:
            return False
        self.parameter_value_change(1 if rotations > 0 else -1, abs(rotations), multiplier)
        return True

    def pop(self):
        # Also unsubscribed by destroy(), but the VU calibration dialog is
        # auto_destroy=False and would otherwise stay subscribed after dismissal.
        self._unsubscribe()
        if self.parent:
            self.stack.pop_panel(self)
        self.expiry_time = None

    def destroy(self):
        self._unsubscribe()
        super().destroy()

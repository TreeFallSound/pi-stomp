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

import bisect
from collections.abc import Callable
from typing import Literal

import pygame

from common.parameter import Parameter
from common.parameter_editing import EditContext, EnumSteps, ParameterSteps, effective_multiplier
import common.util as util
from uilib.box import Box
from uilib.config import Config
from uilib.glyphs.parameter_graph import BAR_WIDTH, render_parameter_bars
from uilib.glyphs.toggle import TOGGLE_HEIGHT, TOGGLE_WIDTH, paint_toggle
from uilib.misc import WidgetAlign, get_text_size
from uilib.paint import PaintContext
from uilib.widget import Widget

WHITE = (255, 255, 255)
YELLOW = (255, 255, 0)
MUTED = (160, 160, 172)
TRACK = (108, 108, 120)
BAR_UNFILLED = (100, 100, 240)


class SingleValueBody(Widget):
    """Render and edit a parameter independently of its host's chrome."""

    def __init__(
        self, parent: Widget, box: Box, edit_context: EditContext, *,
        kind: Literal["numeric", "enum_graph", "grid", "toggle"], subtitle: str | None = None,
    ) -> None:
        self.edit_context = edit_context
        self.parameter = edit_context.parameter
        self.minimum, self.maximum = edit_context.extents
        self.kind = kind
        self.parameter_subtitle = subtitle
        self.focused = True
        self.choice_focus: int | None = None
        self.choices = tuple((float(p["value"]), p["label"]) for p in self.parameter.enum_values)
        self.steps = (
            EnumSteps(self.choices, self.parameter.value)
            if kind in ("grid", "enum_graph")
            else ParameterSteps.for_parameter(self.parameter, edit_context.extents)
        )
        self._unsub: Callable[[], None] | None = None
        self._displayed_value = self.parameter.value
        self._thresholds: tuple[float, ...] = ()
        if kind == "numeric":
            count = self._bar_count(box.width)
            self._thresholds = tuple(
                util.from_normalized((i * 256 // count) / 255, self.minimum, self.maximum,
                                     self.parameter.is_logarithmic)
                for i in range(count)
            )
        super().__init__(parent=parent, box=box, align=WidgetAlign.NONE)
        self._unsub = self.parameter.subscribe(self._on_change)

    def _on_change(self, parameter: Parameter) -> None:
        """Reconcile the edit cursor and display with an external or local value."""
        old = self._displayed_value
        self._displayed_value = parameter.value
        self.steps.set_value(parameter.value)
        if self.kind not in ("numeric", "enum_graph"):
            self.refresh()
            return
        assert self.box is not None
        font = Config().get_font("default")
        if self.kind == "enum_graph":
            old_text = self.choices[self._choice_index(old)][1]
            new_text = self.choices[self._choice_index(parameter.value)][1]
        else:
            old_text, new_text = self.parameter.format(old), self.parameter.format(parameter.value)
        if old_text != new_text:
            old_w, old_h = get_text_size(old_text, font)
            new_w, new_h = get_text_size(new_text, font)
            width = max(old_w, new_w) + 4
            y = 23 if self.parameter_subtitle is None else 27
            self.refresh(Box.xywh((self.box.width - width) // 2, y - 2, width, max(old_h, new_h) + 4).offset(self.box))
        old_count = self._filled_bars(old)
        new_count = self._filled_bars(parameter.value)
        if old_count != new_count:
            left, bottom = self._bar_origin()
            count = self._bar_count(self.box.width)
            lo, hi = sorted((old_count, new_count))
            # Recompose only the changed bars; the cached envelope is shared.
            self.refresh(Box.xywh(left + lo * BAR_WIDTH, bottom - count,
                                  (hi - lo) * BAR_WIDTH, count + 1).offset(self.box))

    def _bar_count(self, width: int) -> int:
        return 60 if self.parameter_subtitle is None and width == 270 else max(1, (width - 36) // BAR_WIDTH)

    def _filled_bars(self, value: float) -> int:
        if self.kind == "enum_graph":
            assert self.box is not None
            count = self._bar_count(self.box.width)
            return 1 + self._choice_index(value) * (count - 1) // (len(self.choices) - 1)
        return bisect.bisect_right(self._thresholds, value)

    def _bar_origin(self) -> tuple[int, int]:
        assert self.box is not None
        count = self._bar_count(self.box.width)
        left = (self.box.width - count * BAR_WIDTH) // 2
        if self.parameter_subtitle is None and self.box.width == 270:
            left = 10
        return left, 80 if self.parameter_subtitle is None else self.box.height - 21

    def sync(self) -> None:
        """Catch up if the host resumes after the parameter changed."""
        if self._displayed_value != self.parameter.value:
            self._on_change(self.parameter)

    def unsubscribe(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    def detach(self) -> None:
        self.unsubscribe()
        super().detach()

    def set_focus(self, focused: bool, choice_index: int | None = None) -> None:
        if (focused, choice_index) != (self.focused, self.choice_focus):
            self.focused, self.choice_focus = focused, choice_index
            self.refresh()

    def _choice_index(self, value: float | None = None) -> int:
        if value is None:
            value = self.parameter.value
        return min(range(len(self.choices)), key=lambda i: abs(self.choices[i][0] - value))

    def apply_choice(self, index: int) -> None:
        self._apply(self.choices[index][0])

    def _apply(self, value: float) -> None:
        if value != self.parameter.value:
            self.parameter.preview(value)
            self.edit_context.commit(self.parameter, value)

    def step(self, direction: int, count: int = 1, multiplier: float = 1.0) -> None:
        """Apply a batch of detents using the host's edit bounds."""
        delta = round(effective_multiplier(multiplier, self.parameter, self.minimum, self.maximum) * direction * count)
        if not delta:
            return
        if self.kind == "toggle":
            self._apply(self.maximum if delta > 0 else self.minimum)
        else:
            self._apply(self.steps.move(delta))

    def choice_boxes(self) -> tuple[Box, ...]:
        assert self.box is not None
        count = len(self.choices)
        columns = min(count, 3)
        rows = (count + columns - 1) // columns
        gap = 7
        width = (self.box.width - 36 - gap * (columns - 1)) // columns
        height = 34
        top = self.box.height - rows * height - (rows - 1) * gap - 22
        if rows == 1:
            top -= 4
        boxes = []
        for i in range(count):
            row, col = divmod(i, columns)
            row_count = min(columns, count - row * columns)
            left = (self.box.width - (row_count * width + (row_count - 1) * gap)) // 2
            boxes.append(Box.xywh(left + col * (width + gap), top + row * (height + gap), width, height))
        return tuple(boxes)

    def _draw_badge(self, ctx: PaintContext) -> None:
        if self._badge is not None:
            ctx.paste(self._badge.render(), (4, 4))

    def _draw(self, ctx: PaintContext) -> None:
        config = Config()
        if self.parameter_subtitle is not None:
            font = config.get_font("arc_label")
            text = self.parameter_subtitle.upper()
            w, _ = get_text_size(text, font)
            ctx.draw_text(((ctx.width - w) // 2, 10), text, fill=YELLOW if self.focused else MUTED, font=font)
        if self.kind == "grid":
            self._draw_grid(ctx)
        elif self.kind == "toggle":
            self._draw_toggle(ctx)
        else:
            self._draw_numeric(ctx)

    def _center_text(self, ctx: PaintContext, text: str, y: int, color: tuple[int, int, int]) -> None:
        font = Config().get_font("default")
        w, _ = get_text_size(text, font)
        ctx.draw_text(((ctx.width - w) // 2, y), text, fill=color, font=font)

    def _draw_grid(self, ctx: PaintContext) -> None:
        font = Config().get_font("default")
        applied = self._choice_index()
        for i, (box, (_, label)) in enumerate(zip(self.choice_boxes(), self.choices)):
            active, focus = i == applied, i == self.choice_focus and self.focused
            if active:
                ctx.draw_rectangle(box, fill=YELLOW if focus else WHITE, radius=4)
            ctx.draw_rectangle(box, outline=YELLOW if focus else TRACK, width=2 if focus else 1, radius=4)
            w, h = get_text_size(label, font)
            ctx.draw_text((box.x0 + (box.width - w) // 2, box.y0 + (box.height - h) // 2), label,
                          fill=(0, 0, 0) if active else WHITE, font=font)

    def _end_labels(self, ctx: PaintContext, first: str, last: str, bottom: int) -> None:
        font = Config().get_font("small")
        w, _ = get_text_size(last, font)
        first_w, _ = get_text_size(first[:1], font)
        last_w, _ = get_text_size(last[-1:], font)
        ctx.draw_text((18 - first_w // 2, bottom + 4), first, fill=MUTED, font=font)
        ctx.draw_text((ctx.width - 18 - w + last_w // 2, bottom + 4), last, fill=MUTED, font=font)

    def _draw_toggle(self, ctx: PaintContext) -> None:
        active = self.parameter.value >= (self.minimum + self.maximum) / 2
        color = YELLOW if self.focused else WHITE
        outline = color if self.focused else TRACK
        x, y = (ctx.width - TOGGLE_WIDTH) // 2, 42
        paint_toggle(ctx, x, y, active=active, outline=outline, thumb=color)
        self._center_text(ctx, "On" if active else "Off", y + TOGGLE_HEIGHT + 4, color)

    def _draw_numeric(self, ctx: PaintContext) -> None:
        color = YELLOW if self.focused else WHITE
        dialog = self.parameter_subtitle is None
        index = self._choice_index() if self.kind == "enum_graph" else None
        text = self.choices[index][1] if index is not None else self.parameter.format(self.parameter.value)
        self._center_text(ctx, text, 23 if dialog else 27, color)
        log = index is None and self.parameter.is_logarithmic and 0 < self.minimum < self.maximum
        ratio = self.maximum / self.minimum if log else None
        count = self._bar_count(ctx.width)
        left, bottom = self._bar_origin()
        filled = self._filled_bars(self.parameter.value)
        frame = ctx.frame
        assert frame is not None
        for start, end, bar_color in ((0, filled, color), (filled, count, BAR_UNFILLED)):
            if start < end:
                image = render_parameter_bars(count, ratio, bar_color)
                area = pygame.Rect(start * BAR_WIDTH, 0, (end - start) * BAR_WIDTH, count + 1)
                ctx.surface.blit(image, (frame.x0 + left + area.x, frame.y0 + bottom - count), area)
        if index is not None:
            self._end_labels(ctx, self.choices[0][1], self.choices[-1][1], bottom)
        elif dialog and ctx.width == 270:
            font = Config().get_font("default")
            for x, value in ((0, self.minimum), (220, self.maximum)):
                text = self.parameter.format(value)
                width, _ = get_text_size(text, font)
                offset = int((int(width * 1.2) - width) / 2)
                ctx.draw_text((x + offset, bottom), text, fill=WHITE, font=font)
        else:
            self._end_labels(ctx, self.parameter.format(self.minimum), self.parameter.format(self.maximum), bottom)

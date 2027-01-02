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

import math

from typing_extensions import override

import common.util as util
from uilib.box import Box
from uilib.config import Config
from uilib.misc import get_line_height, get_text_size
from uilib.paint import PaintContext
from uilib.widget import Widget

_MAX_MARKS = 32
_MARKS_PER_MAJOR = 5
_MAX_ALL_MAJOR = 10
_MINOR_H = 4
_MAJOR_H = 7
_LABEL_Y = 8
_LABEL_GAP = 7
_OVERHANG = 8  # the end labels reach past their ticks by half a letter

_MINOR_COLOR = (95, 95, 100)
_MAJOR_COLOR = (170, 170, 175)
LABEL_COLOR = (150, 150, 160)


def _linear_marks(minimum: float, maximum: float, whole: bool) -> list[tuple[float, bool]]:
    span = maximum - minimum
    decade = 10.0 ** math.floor(math.log10(span / _MAX_MARKS))
    step = next(decade * m for m in (1, 2, 5, 10) if span / (decade * m) <= _MAX_MARKS)
    if whole:
        step = max(step, 1.0)
    first, last = math.ceil(minimum / step - 1e-6), math.floor(maximum / step + 1e-6)
    every = 1 if last - first <= _MAX_ALL_MAJOR else _MARKS_PER_MAJOR
    return [(round(i * step, 10), i % every == 0) for i in range(first, last + 1)]


def _log_marks(minimum: float, maximum: float) -> list[tuple[float, bool]]:
    decades = range(math.floor(math.log10(minimum)), math.ceil(math.log10(maximum)) + 1)
    marks = [(round(m * 10.0**d, 10), m == 1) for d in decades for m in range(1, 10)]
    return [(value, major) for value, major in marks if minimum <= value <= maximum]


def _has_log_marks(minimum: float, maximum: float, logarithmic: bool) -> bool:
    """Over less than a doubling, a log range has too few marks at 1, 2, 3 and so on."""
    return logarithmic and minimum > 0.0 and maximum >= 2.0 * minimum


def ruler_marks(minimum: float, maximum: float, logarithmic: bool, whole: bool = False) -> list[tuple[float, bool]]:
    """Round values to mark in a range, and whether each is a major one. ``whole`` keeps to whole numbers."""
    if maximum <= minimum:
        return []
    if _has_log_marks(minimum, maximum, logarithmic):
        return [(value, major) for value, major in _log_marks(minimum, maximum) if not whole or value.is_integer()]
    return _linear_marks(minimum, maximum, whole)


def _number(value: float, signed: bool) -> str:
    text = f"{value / 1000:.7g}k" if abs(value) >= 1000 else f"{value:.7g}"
    return f"+{text}" if signed and value > 0 else text


def _end_number(value: float, signed: bool, step: float | None) -> str:
    """An end need not be a round value, but too many decimals would crowd out the marks."""
    thousands = 3 if abs(value) >= 1000 else 0
    places = 1 if thousands else 2
    if step is not None:
        places = max(places, -math.floor(math.log10(step) + 1e-9) + thousands)
    if 0.0 < abs(value) < 10.0:
        places = max(places, 2 - math.floor(math.log10(abs(value))))
    return _number(round(value, places - thousands), signed)


def _leading_digit(value: float) -> int:
    return round(value / 10.0 ** math.floor(math.log10(value) + 1e-9))


class Ruler(Widget):
    """``end_labels`` replaces the marks for a value in other units, where round port values would mislead."""

    def __init__(
        self,
        *,
        x: int,
        y: int,
        width: int,
        minimum: float,
        maximum: float,
        logarithmic: bool,
        parent: Widget,
        whole: bool = False,
        end_labels: tuple[str, str] | None = None,
    ) -> None:
        self._font = Config().get_font("small")
        self._ticks: list[tuple[int, bool]] = []
        self._labels: list[tuple[int, str]] = []
        marks = [] if end_labels is not None else ruler_marks(minimum, maximum, logarithmic, whole)
        signed = minimum < 0.0 < maximum
        step = min((b - a for (a, _), (b, _) in zip(marks, marks[1:])), default=None)
        first, last = end_labels or (_end_number(minimum, signed, step), _end_number(maximum, signed, step))

        # Each end label has its outer letter centred on its tick.
        self._label(-((get_text_size(first[0], self._font)[0] - 1) // 2), first)
        last_w = get_text_size(last[-1], self._font)[0]
        self._label(width - 1 - (last_w - 1) // 2 - get_text_size(last, self._font)[0] + last_w, last)

        def place(values: list[float]) -> list[bool]:
            placed = []
            for value in values:
                text = _number(value, signed)
                x = tick_x(value) - get_text_size(text, self._font)[0] // 2
                placed.append(self._label(x, text) or value in (minimum, maximum))
            return placed

        def tick_x(value: float) -> int:
            return round(util.to_normalized(value, minimum, maximum, logarithmic) * (width - 1))

        named = {value for value, major in marks if major}
        place(sorted(named))
        if _has_log_marks(minimum, maximum, logarithmic):
            # Every 2 or 5 in the range, or none: a few of them would look lopsided.
            for digits in ((2, 5), (5,), (2,)):
                values = [value for value, _ in marks if _leading_digit(value) in digits]
                before = list(self._labels)
                if all(place(values)):
                    named.update(values)
                    break
                self._labels = before
        self._ticks += [(tick_x(value), value in named) for value, _ in marks]
        self._ticks += [(0, True), (width - 1, True)]
        box = Box.xywh(x - _OVERHANG, y, width + 2 * _OVERHANG, _LABEL_Y + get_line_height(self._font))
        super().__init__(box=box, parent=parent)

    def _label(self, x: int, text: str) -> bool:
        """Add a label, unless it would crowd another."""
        w = get_text_size(text, self._font)[0]
        taken = ((other, other + get_text_size(label, self._font)[0]) for other, label in self._labels)
        fits = all(x + w + _LABEL_GAP <= x0 or x >= x1 + _LABEL_GAP for x0, x1 in taken)
        if fits:
            self._labels.append((x, text))
        return fits

    @override
    def _draw_erase(self, ctx: PaintContext) -> None:
        pass  # never changes, so only its parent redraws it

    def _draw(self, ctx: PaintContext) -> None:
        for x, major in self._ticks:
            ctx.draw_rectangle(
                Box.xywh(_OVERHANG + x, 0, 1, _MAJOR_H if major else _MINOR_H),
                fill=_MAJOR_COLOR if major else _MINOR_COLOR,
            )
        for x, text in self._labels:
            ctx.draw_text((_OVERHANG + x, _LABEL_Y), text, fill=LABEL_COLOR, font=self._font)

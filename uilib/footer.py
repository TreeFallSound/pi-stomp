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

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from typing_extensions import override

from uilib.box import Box
from uilib.config import Config, FontName
from uilib.misc import get_text_size
from uilib.text import Button
from uilib.widget import Widget

FOOTER_GAP = 2
FOOTER_H = 28

RULE_COLOR = (70, 70, 70)
RULE_INSET = 6
# Rows from the top of the rule to the top of the buttons.
RULE_SPACE = 3


@dataclass(frozen=True)
class FooterButton:
    text: str
    action: Callable[[], None]
    span: int = 1  # grid columns to occupy


FooterSlot = FooterButton | None  # None is an empty grid column


def footer_height(*, rule: bool) -> int:
    return FOOTER_H + 2 * FOOTER_GAP + (RULE_SPACE - FOOTER_GAP + 1 if rule else 0)


def button_top(bottom: int) -> int:
    return bottom - FOOTER_H - FOOTER_GAP


def footer_box(width: int, y: int, column: int, columns: int, span: int = 1) -> Box:
    """A button's box in a footer of equal columns, which line up with any others across ``width``."""
    cell = Box.xywh(0, y, width, FOOTER_H).column(column, columns, span)
    return Box(cell.x0 + FOOTER_GAP, cell.y0, cell.x1 - FOOTER_GAP, cell.y1)


class FooterRule(Widget):
    def __init__(self, *, width: int, btn_y: int, parent: Widget) -> None:
        super().__init__(box=Box.xywh(RULE_INSET, btn_y - RULE_SPACE, width - 2 * RULE_INSET, 1), parent=parent)

    @override
    def _draw(self, ctx):
        ctx.draw_rectangle(Box.xywh(0, 0, ctx.width, 1), fill=RULE_COLOR)


def build_footer(
    *,
    parent: Widget,
    width: int,
    bottom: int,
    slots: Sequence[FooterSlot],
    rule: bool = False,
    font_name: FontName = "small",
) -> list[Button]:
    """Callers add the buttons to the selection list."""
    y = button_top(bottom)
    if rule:
        FooterRule(width=width, btn_y=y, parent=parent)
    columns = sum(1 if slot is None else slot.span for slot in slots)
    font = Config().get_font(font_name)
    _, text_h = get_text_size("Close", font)
    v_margin = max(0, (FOOTER_H - text_h) // 2)
    buttons = []
    col = 0
    for slot in slots:
        if slot is None:
            col = col + 1
            continue
        buttons.append(
            Button(
                box=footer_box(width, y, col, columns, slot.span),
                text=slot.text,
                font=font,
                v_margin=v_margin,
                outline_radius=4,
                parent=parent,
                action=(lambda _e, _d, a=slot.action: a()),
            )
        )
        col = col + slot.span
    return buttons

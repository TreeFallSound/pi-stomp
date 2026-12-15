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

"""Unsaved edits: what changed, centred, over a row of buttons in the house
order (dismiss, primary, destructive), like a plugin panel's Back / Bypass / Reset."""

import textwrap
from collections.abc import Callable

from plugins.chrome import BTN_GAP, BTN_H, build_button_row
from uilib.box import Box
from uilib.config import Config
from uilib.dialog import Dialog
from uilib.misc import TextHAlign, WidgetAlign, get_text_size
from uilib.text import TextWidget

_W = 240
_H = 104
_PAD = 8

Choices = list[tuple[str, Callable[[], None] | None]]


class EditsDialog(Dialog):
    def __init__(self, panelstack, message: str, choices: Choices, title: str = "Unsaved edits"):
        super().__init__(width=_W, height=_H, title=title, auto_destroy=True)

        font = Config().get_font("default")
        tw, _ = get_text_size(message, font)
        chars_per_line = max(1, (_W - 2 * _PAD) * len(message) // max(1, tw))
        lines = textwrap.wrap(message, width=chars_per_line)
        _, line_h = get_text_size("", font)
        btn_y = _H - BTN_H - BTN_GAP
        text_h = line_h * len(lines)
        self.add_widget(
            TextWidget(
                box=Box.xywh(0, max(0, (btn_y - text_h) // 2), _W, text_h),
                text="\n".join(lines),
                font=font,
                text_halign=TextHAlign.CENTRE,
                parent=self,
                outline=0,
                sel_width=0,
                align=WidgetAlign.NONE,
            )
        )

        def choose(action: Callable[[], None] | None) -> Callable[..., None]:
            def run(*_) -> None:
                panelstack.pop_panel(self)
                if action is not None:
                    action()

            return run

        btn_font = Config().get_font("small")
        _, btn_text_h = get_text_size("Back", btn_font)
        buttons = build_button_row(
            parent=self,
            width=_W,
            bottom_y=btn_y,
            font=btn_font,
            v_margin=max(0, (BTN_H - btn_text_h) // 2),
            buttons=[(label, choose(action)) for label, action in choices],
        )
        for b in buttons:
            self.add_sel_widget(b)
        self.sel_widget(buttons[0])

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

"""System facts, label left and value right. Unstable versions and image tags are long,
so everything is small and a value that does not fit breaks onto a second line."""

import re
from collections.abc import Sequence

from uilib.box import Box
from uilib.config import Config
from uilib.dialog import BODY_PAD, Dialog
from uilib.footer import FooterButton, build_footer, footer_height
from uilib.misc import WidgetAlign, get_text_size, truncate_middle
from uilib.text import TextWidget

_WIDTH = 300
_MARGIN = 10
_LABEL_COLOR = (150, 150, 150)
# 3.4.3-1 | +snap202612141532, release/3.4.2-rc1-49-g2b1aef31 | 2026-12-22
_BREAK = re.compile(r"(?=\+)|-(?=\d{4}-\d\d-\d\d$)")


class AboutDialog(Dialog):
    def __init__(self, panelstack, facts: Sequence[tuple[str, str]]):
        font = Config().get_font("small")
        lines: list[tuple[str, str]] = []
        for label, value in facts:
            room = _WIDTH - 3 * _MARGIN - get_text_size(label, font)[0]
            fits = get_text_size(value, font)[0] <= room
            parts = [value] if fits else _BREAK.split(value, maxsplit=1)
            lines += [(label if i == 0 else "", truncate_middle(p, font, room)) for i, p in enumerate(parts)]

        line_h = get_text_size("", font)[1]
        body_h = line_h * len(lines) + BODY_PAD
        height = body_h + footer_height(rule=False)
        super().__init__(width=_WIDTH, height=height, title="About", auto_destroy=True)

        for i, (label, value) in enumerate(lines):
            y = BODY_PAD // 2 + i * line_h
            if label:
                self._add_text(label, _MARGIN, y, font).set_foreground(_LABEL_COLOR)
            self._add_text(value, _WIDTH - _MARGIN - get_text_size(value, font)[0], y, font)

        ok = FooterButton("Ok", lambda: panelstack.pop_panel(self))
        (button,) = build_footer(parent=self, width=_WIDTH, bottom=height, slots=[None, ok, None])
        self.add_sel_widget(button)
        self.sel_widget(button)

    def _add_text(self, text: str, x: int, y: int, font) -> TextWidget:
        w, h = get_text_size(text, font)
        t = TextWidget(
            box=Box.xywh(x, y, w, h),
            text=text,
            font=font,
            parent=self,
            outline=0,
            sel_width=0,
            h_margin=0,
            align=WidgetAlign.NONE,
        )
        self.add_widget(t)
        return t

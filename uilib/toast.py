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

"""A short notice over the bottom of the screen. It takes no input and dims nothing;
its owner pops it once ``expired``."""

import time

from uilib.box import Box
from uilib.config import Config
from uilib.misc import WidgetAlign, get_text_size
from uilib.panel import RoundedPanel
from uilib.text import TextWidget

_PAD = 8
_DURATION_S = 2.5


class Toast(RoundedPanel):
    def __init__(self, text: str, bottom: int, screen_width: int):
        font = Config().get_font("default")
        tw, th = get_text_size(text, font)
        width = min(screen_width - 2 * _PAD, tw + 4 * _PAD)
        height = th + _PAD
        super().__init__(
            box=Box.xywh((screen_width - width) // 2, bottom - height, width, height),
            radius=height // 2,
            accepts_input=False,
            no_dim=True,
            auto_destroy=True,
        )
        self.set_background((40, 40, 40))
        label = TextWidget(
            box=Box.xywh(0, 0, width, height),
            text=text,
            font=font,
            parent=self,
            outline=0,
            sel_width=0,
            v_margin=_PAD // 2,
            align=WidgetAlign.NONE,
        )
        self.add_widget(label)
        self._expires_at = time.monotonic() + _DURATION_S

    @property
    def expired(self) -> bool:
        return time.monotonic() >= self._expires_at

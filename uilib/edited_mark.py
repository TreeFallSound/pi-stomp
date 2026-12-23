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

"""The unsaved-edits icon. Absent when clean, and then no NAV stop either."""

from typing_extensions import override

from uilib.glyphs.asterisk import asterisk_glyph
from uilib.image import ImageWidget
from uilib.widget import Widget

BOARD_COLOR = (255, 180, 80)
SNAPSHOT_COLOR = (110, 200, 230)


class EditedMark(ImageWidget):
    def __init__(self, **kwargs):
        super().__init__(image=asterisk_glyph(BOARD_COLOR), **kwargs)
        self.lit = False
        self._color = BOARD_COLOR

    def set_color(self, color: tuple[int, int, int] | None) -> None:
        """``None`` hides the mark."""
        lit = color is not None
        if color is not None:
            self._color = color
            self.image = asterisk_glyph(color)
        if lit != self.lit or lit:
            self.lit = lit
            self.refresh()

    @override
    def describe(self) -> str | None:
        return "Snapshot changed" if self._color == SNAPSHOT_COLOR else "Pedalboard changed"

    @override
    def sel_children(self) -> list[Widget]:
        return [self] if self.lit else []

    @override
    def _draw(self, ctx) -> None:
        if self.lit:
            super()._draw(ctx)

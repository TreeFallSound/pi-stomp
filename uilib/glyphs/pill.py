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

import math
from functools import lru_cache

import pygame

from uilib.glyphs import DEFAULT_COLOR as _DEFAULT_COLOR
from uilib.glyphs import FONTS_DIR as _FONTS_DIR
from uilib.pygame_init import font as _make_font
from uilib.text_raster import TEXT_PAD, text_extent, text_surface


class PillGlyph:
    """Rounded-rectangle badge with a short label inside."""

    def __init__(
        self,
        label: str,
        height: int,
        label_size: int = 9,
        color: tuple[int, int, int] = _DEFAULT_COLOR,
        outline: bool = False,
        min_width: int = 0,
    ) -> None:
        self._label = label
        self._height = height
        self._color = color
        self._outline = outline
        self._font = _make_font(_FONTS_DIR / "DejaVuSans.ttf", label_size)
        # Measure once: width is text-driven (text + padding), height is fixed.
        extent = text_extent(label, self._font)
        self._text_w = math.ceil(extent.right) - math.floor(extent.left)
        self._text_h = extent.top - extent.bottom
        self._width = max(min_width, self._text_w + 8 + 2)  # 4px padding each side + 1px breathing

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    def render(self) -> pygame.Surface:
        return self._render_cached(self._color)

    @lru_cache(maxsize=4)
    def _render_cached(self, color: tuple[int, int, int]) -> pygame.Surface:
        surf = pygame.Surface((self._width, self._height), pygame.SRCALPHA)
        surf.fill((0, 0, 0, 0))
        # Pill is inset 1px on each side; height is text + 4px of vertical padding.
        bw = self._width - 2
        bx = 1
        bh = self._text_h + 4
        by = max(0, (self._height - bh) // 2)
        pygame.draw.rect(surf, color, pygame.Rect(bx, by, bw, bh), 1 if self._outline else 0, border_radius=2)
        label_color = color if self._outline else (0, 0, 0)
        # Center the label's ink, not its line box, inside the pill.
        extent = text_extent(self._label, self._font)
        ink_x = bx + (bw - self._text_w) // 2
        ink_y = by + (bh - self._text_h) // 2
        text = text_surface(self._label, self._font, (*label_color, 255), None if self._outline else color)
        ascender = int(self._font.get_sized_ascender())
        surf.blit(text, (ink_x - math.floor(extent.left) - TEXT_PAD, ink_y - (ascender - extent.top) - TEXT_PAD))
        return surf

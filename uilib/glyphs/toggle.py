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

"""ToggleGlyph: a filled rounded-rect chip with a single character centered
inside — the S/M/A-style toggle marker. Like BadgeGlyph, the character is baked
into the pixels (it can't be tinted at blit time), so the chip is cached per
(char, size, colors). The letter is rendered supersampled and box-downscaled
so its strokes stay crisp at this radius; the rounded-rect body underneath is
itself cached by RoundedRectGlyph, so a draw is a single dict lookup."""

from functools import lru_cache

import pygame

from common.color import ColorRGB, RectBorder
from uilib.config import Config, FontName
from uilib.glyphs.rounded_rect import RoundedRectGlyph
from uilib.radius import Radius
from uilib.text_raster import centred_letter


@lru_cache(maxsize=64)
def _toggle_surface(
    char: str,
    width: int,
    height: int,
    radius: int,
    fill: ColorRGB | None,
    text_color: ColorRGB,
    outline: ColorRGB | None,
    border_width: int,
    font_name: FontName,
) -> pygame.Surface:
    border = RectBorder(top=outline, right=outline, bottom=outline, left=outline) if outline is not None else None
    # copy: the RoundedRectGlyph surface is shared from its own cache — don't
    # bake the letter into it.
    surf = RoundedRectGlyph(
        width, height, Radius.uniform(radius), fill=fill, border=border, border_width=border_width,
    ).render().copy()

    font = Config().get_font(font_name)
    if font is None or not char:
        return surf
    surf.blit(centred_letter(char, font, (width, height), text_color, ground=fill), (0, 0))
    return surf


class ToggleGlyph:
    """`Glyph`-shaped (width/height/render()): a rounded chip with `char`
    centered in it. Cheap to construct per draw — the pixels are cached by
    `_toggle_surface`."""

    def __init__(
        self,
        char: str,
        *,
        width: int,
        height: int,
        fill: ColorRGB,
        text_color: ColorRGB,
        radius: int = 3,
        outline: ColorRGB | None = None,
        border_width: int = 1,
        font_name: FontName = "tiny",
    ) -> None:
        self._char = char
        self._w = int(width)
        self._h = int(height)
        self._radius = radius
        self._fill = fill
        self._text_color = text_color
        self._outline = outline
        self._border_width = border_width
        self._font_name = font_name

    @property
    def width(self) -> int:
        return self._w

    @property
    def height(self) -> int:
        return self._h

    def render(self) -> pygame.Surface:
        return _toggle_surface(
            self._char, self._w, self._h, self._radius, self._fill,
            self._text_color, self._outline, self._border_width, self._font_name,
        )

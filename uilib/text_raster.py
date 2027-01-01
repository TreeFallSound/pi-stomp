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
from ctypes import byref, string_at
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

import freetype as ft
import numpy as np
import pygame
from freetype.raw import FT_Outline_Embolden, FT_Outline_Translate

from common.color import ColorRGB
from uilib.coverage import coverage_to_alpha, level

if TYPE_CHECKING:
    import pygame._freetype

# FreeType lengths are in 1/64 px, y up. pygame's wrapper rounds them to whole pixels.
_PX = 64
_STEP = _PX // 8
# Stroke added to black text and taken off text on black.
_WEIGHT = 17


@dataclass(frozen=True)
class TextExtent:
    """Ink box and pen travel in px; x from the pen origin, y up from the baseline."""

    left: float
    right: float
    top: int
    bottom: int
    advance: float


@dataclass(frozen=True)
class _Letter:
    """One letter's ink box and advance."""

    left: int
    right: int
    top: int
    bottom: int
    advance: int


@lru_cache(maxsize=None)
def _face(path: str, size: float) -> ft.Face:
    face = ft.Face(path)
    face.set_char_size(round(size * _PX))
    return face


def _load(font: pygame._freetype.Font, char: str, flags: int = 0) -> ft.GlyphSlot:
    face = _face(font.path, font.size)
    face.load_char(char, ft.FT_LOAD_NO_BITMAP | flags)
    return face.glyph


def _measure(slot: ft.GlyphSlot) -> _Letter:
    box = slot.outline.get_cbox()
    # 16.16, and unlike ``advance`` not rounded to a whole pixel.
    return _Letter(box.xMin, box.xMax, box.yMax, box.yMin, round(slot.linearHoriAdvance / 1024))


@lru_cache(maxsize=2048)
def _letter(font: pygame._freetype.Font, char: str) -> _Letter:
    return _measure(_load(font, char))


@lru_cache(maxsize=2048)
def _kerning(font: pygame._freetype.Font, left: str, right: str) -> int:
    return _face(font.path, font.size).get_kerning(left, right, ft.FT_KERNING_UNFITTED).x


@lru_cache(maxsize=1024)
def _pens(font: pygame._freetype.Font, text: str) -> tuple[list[int], int]:
    """Where each letter's pen starts, and where the last one ends."""
    pens: list[int] = []
    pen = 0
    for i, char in enumerate(text):
        if i:
            pen += _kerning(font, text[i - 1], char)
        pens.append(pen)
        pen += _letter(font, char).advance
    return pens, pen


@lru_cache(maxsize=1024)
def text_extent(text: str, font: pygame._freetype.Font) -> TextExtent:
    if not text:
        return TextExtent(0.0, 0.0, 0, 0, 0.0)
    pens, advance = _pens(font, text)
    letters = [_letter(font, char) for char in text]
    return TextExtent(
        left=min(pen + letter.left for pen, letter in zip(pens, letters)) / _PX,
        right=max(pen + letter.right for pen, letter in zip(pens, letters)) / _PX,
        top=math.ceil(max(letter.top for letter in letters) / _PX),
        bottom=math.floor(min(letter.bottom for letter in letters) / _PX),
        advance=advance / _PX,
    )


def _known_ground(ink: ColorRGB, ground: ColorRGB | None) -> ColorRGB | None:
    """``ground`` where it matters: black ink is exact on anything, and any ink is exact on black."""
    return ground if ground is not None and any(ink) and any(ground) else None


def _weight(ink: ColorRGB, ground: ColorRGB | None) -> int:
    """Stroke to add. Raw mixing misjudges an edge in proportion to this contrast."""
    if ground is None:
        return -_WEIGHT if any(ink) else _WEIGHT
    top, base = float(level(ink)), float(level(ground))
    return round(_WEIGHT * (base - top) / (base + top))


def _rasterize(slot: ft.GlyphSlot, x: int, y: int, weight: int) -> tuple[np.ndarray, int, int]:
    """[x, y] coverage 0..255 with the pen at ``x``, ``y``, and the px of its left column and top edge."""
    outline = byref(slot.outline._FT_Outline)
    FT_Outline_Embolden(outline, weight)
    # Emboldening moves only the right and top edges.
    FT_Outline_Translate(outline, x - weight // 2, y - weight // 2)
    slot.render(ft.FT_RENDER_MODE_NORMAL)
    bitmap = slot.bitmap._FT_Bitmap
    ink = np.frombuffer(string_at(bitmap.buffer, bitmap.rows * bitmap.pitch), dtype=np.uint8)
    return ink.reshape(bitmap.rows, bitmap.pitch)[:, : bitmap.width].T, slot.bitmap_left, slot.bitmap_top


@lru_cache(maxsize=4096)
def _letter_coverage(font: pygame._freetype.Font, char: str, phase: int, weight: int) -> tuple[np.ndarray, int, int]:
    return _rasterize(_load(font, char), phase, 0, weight)


@lru_cache(maxsize=512)
def _run(
    text: str, font: pygame._freetype.Font, color: tuple[int, int, int, int], ground: ColorRGB | None
) -> tuple[pygame.Surface, int, int]:
    """``text`` cropped to its ink, with the ink's offset from the pen and from the top of the line."""
    extent = text_extent(text, font)
    # 1 px spare: dark letters are drawn larger than measured.
    left, top = math.floor(extent.left) - 1, extent.top + 1
    coverage = np.zeros((math.ceil(extent.right) + 1 - left, top - extent.bottom + 1), dtype=np.uint16)
    weight = _weight(color[:3], ground)
    for char, pen in zip(text, _pens(font, text)[0]):
        if char.isspace():
            continue
        cell, phase = divmod(round(pen / _STEP) * _STEP, _PX)
        ink, first, above = _letter_coverage(font, char, phase, weight)
        x, y = cell + first - left, top - above
        coverage[x : x + ink.shape[0], y : y + ink.shape[1]] += ink
    return _inked(np.minimum(coverage, 255), color, ground), left, int(font.get_sized_ascender()) - top


def draw_run(
    surface: pygame.Surface,
    pos: tuple[int, int],
    text: str,
    font: pygame._freetype.Font,
    color: tuple[int, int, int, int],
    ground: ColorRGB | None = None,
) -> None:
    """Draw ``text`` with its pen starting at ``pos``, the top left of the line.

    Pass the ``ground`` it will end up on, which need not be on ``surface`` yet. Without one, text that is not
    black is taken to be on black.
    """
    if not text or text.isspace():
        return
    run, dx, dy = _run(text, font, color, _known_ground(color[:3], ground))
    surface.blit(run, (pos[0] + dx, pos[1] + dy))


def _shift_off_the_rim(ink: np.ndarray, left: int, top: int, size: tuple[int, int]) -> int:
    """How far right to move a letter so it looks centred in a round chip.

    Square corners crowd the rim and round sides do not, so ink counts for more the nearer it is to the rim.
    The power was fitted to shifts judged by eye; 2 would balance the ink's mass, which sends C and 3 the wrong way.
    """
    x = left + np.arange(ink.shape[0]) + 0.5 - size[0] / 2
    y = np.arange(ink.shape[1]) + 0.5 - top + size[1] / 2
    shifts = np.arange(-_PX, _PX + 1)
    reach = (x + shifts[:, None] / _PX)[:, :, None] ** 2 + y**2
    return int(shifts[np.argmin((ink * reach**4).sum(axis=(1, 2)))])


def centred_letter(
    char: str,
    font: pygame._freetype.Font,
    size: tuple[int, int],
    color: ColorRGB,
    ground: ColorRGB | None = None,
    *,
    in_disc: bool = False,
    hinted: bool = False,
    bolder: float = 0.0,
    nudge: float = 0.0,
) -> pygame.Surface:
    """One letter centred to a fraction of a pixel, for chips too small to round to a whole one.

    ``hinted`` snaps its height to whole pixels. ``bolder`` is px added to its strokes, and ``nudge`` px to the right.
    """
    width, height = size
    flags = 0 if hinted else ft.FT_LOAD_NO_HINTING
    slot = _load(font, char, flags)
    letter = _measure(slot)
    face = _face(font.path, font.size)
    line_middle = (face.ascender + face.descender) / 2 / face.units_per_EM * font.size * _PX
    x = (width * _PX - max(letter.right, letter.advance)) / 2
    y = height * _PX / 2 - line_middle
    ground = _known_ground(color, ground)
    weight = _weight(color, ground) + round(bolder * _PX)
    ink, left, top = _rasterize(slot, round(x), round(y), weight)
    if in_disc:
        x += _shift_off_the_rim(ink, left, top, size)
    x += nudge * _PX
    ink, left, top = _rasterize(_load(font, char, flags), round(x), round(y), weight)
    chip = pygame.Surface(size, pygame.SRCALPHA)
    chip.blit(_inked(ink, (*color, 255), ground), (left, height - top))
    return chip


def _inked(coverage: np.ndarray, color: tuple[int, int, int, int], ground: ColorRGB | None) -> pygame.Surface:
    surface = pygame.Surface(coverage.shape, pygame.SRCALPHA)
    surface.fill(color[:3])
    alpha = pygame.surfarray.pixels_alpha(surface)
    alpha[:] = coverage
    del alpha  # release the surface lock
    coverage_to_alpha(surface, ground, ink=color[:3])
    if color[3] < 255:
        surface.fill((255, 255, 255, color[3]), special_flags=pygame.BLEND_RGBA_MULT)
    return surface

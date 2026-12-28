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
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

import numpy as np
import pygame

from common.color import ColorRGB
from uilib.coverage import ink_alpha

if TYPE_CHECKING:
    import pygame._freetype

# Room around a run for ink that overhangs the pen box.
TEXT_PAD = 8

# FreeType snaps advances to whole pixels. Stretching only the width by this much
# places letters to a fraction of a pixel and keeps their horizontal stems hinted.
_STRETCH = 8

# Mixing by light makes light-on-dark strokes look bolder than the raw mixing this UI was
# designed around, and dark-on-light ones thinner. This many stretched px, taken off one and
# added to the other, restores the weight of both at every size from 8 to 26 px.
_STROKE_CHANGE = 3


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
    """One letter's ink box and advance. x is in stretched px, y in px up from the baseline."""

    left: int
    right: int
    top: int
    bottom: int
    advance: int


@contextmanager
def _pen_origin(font: pygame._freetype.Font) -> Iterator[None]:
    previous = font.origin
    font.origin = True
    try:
        yield
    finally:
        font.origin = previous


def _stretched(font: pygame._freetype.Font, size: float) -> tuple[float, float]:
    points = size or font.size
    if isinstance(points, tuple):
        points = points[1]
    return (points * _STRETCH, points)


def _right(font: pygame._freetype.Font, text: str, size: float) -> int:
    with _pen_origin(font):
        rect = font.get_rect(text, size=_stretched(font, size))
    return rect.x + rect.width


@lru_cache(maxsize=2048)
def _letter(font: pygame._freetype.Font, char: str, size: float) -> _Letter:
    with _pen_origin(font):
        rect = font.get_rect(char, size=_stretched(font, size))
    metrics = font.get_metrics(char, size=_stretched(font, size))[0]
    advance = round(metrics[4]) if metrics is not None else rect.width
    return _Letter(rect.x, rect.x + rect.width, rect.y, rect.y - rect.height, advance)


@lru_cache(maxsize=8192)
def _kerning(font: pygame._freetype.Font, pair: str, size: float) -> int:
    first, second = _letter(font, pair[0], size), _letter(font, pair[1], size)
    return _right(font, pair, size) - first.advance - second.right


def _pens(font: pygame._freetype.Font, text: str, size: float) -> tuple[list[int], int]:
    """Where each letter's pen starts, and where the last one ends, in stretched px."""
    pens: list[int] = []
    pen = 0
    for i, char in enumerate(text):
        if i:
            pen += _kerning(font, text[i - 1 : i + 1], size)
        pens.append(pen)
        pen += _letter(font, char, size).advance
    return pens, pen


@lru_cache(maxsize=1024)
def text_extent(text: str, font: pygame._freetype.Font, size: float = 0) -> TextExtent:
    if not text:
        return TextExtent(0.0, 0.0, 0, 0, 0.0)
    pens, advance = _pens(font, text, size)
    letters = [_letter(font, char, size) for char in text]
    return TextExtent(
        left=min(pen + letter.left for pen, letter in zip(pens, letters)) / _STRETCH,
        right=max(pen + letter.right for pen, letter in zip(pens, letters)) / _STRETCH,
        top=max(letter.top for letter in letters),
        bottom=min(letter.bottom for letter in letters),
        advance=advance / _STRETCH,
    )


def _stroke_change(ink: ColorRGB, ground: ColorRGB | None) -> int:
    under = ground if ground is not None else (255, 255, 255) if ink == (0, 0, 0) else (0, 0, 0)
    return _STROKE_CHANGE if sum(ink) < sum(under) else -_STROKE_CHANGE


def _restroke(ink: np.ndarray, change: int) -> np.ndarray:
    """Widen or narrow every stroke of [x, y] ``ink`` by ``change`` columns, about its middle."""
    reach = abs(change)
    if reach == 0:
        return ink
    widest = np.maximum if change > 0 else np.minimum
    padded = np.pad(ink, ((reach, reach), (0, 0)))
    start = reach + reach // 2
    out = padded[start : start + len(ink)]
    for shift in range(1, reach + 1):
        out = widest(out, padded[start - shift : start - shift + len(ink)])
    return out


@lru_cache(maxsize=4096)
def _letter_coverage(font: pygame._freetype.Font, char: str, phase: int, change: int) -> tuple[np.ndarray, int]:
    """[x, y] coverage 0..255 of a letter whose pen sits ``phase`` stretched px into a pixel, and its first column."""
    letter = _letter(font, char, 0)
    spill = max(0, change)
    first = math.floor((phase + letter.left - spill) / _STRETCH)
    width = max(1, math.ceil((phase + letter.right + spill) / _STRETCH) - first)
    height = max(1, letter.top - letter.bottom)
    stretched = pygame.Surface((width * _STRETCH, height), pygame.SRCALPHA)
    with _pen_origin(font):
        pen = (phase - first * _STRETCH, letter.top)
        font.render_to(stretched, pen, char, fgcolor=(255, 255, 255), size=_stretched(font, 0))
    ink = _restroke(pygame.surfarray.array_alpha(stretched), change).reshape(width, _STRETCH, height)
    return (ink.mean(axis=1) + 0.5).astype(np.uint16), first


@lru_cache(maxsize=512)
def text_surface(
    text: str,
    font: pygame._freetype.Font,
    color: tuple[int, int, int, int],
    ground: ColorRGB | None = None,
) -> pygame.Surface:
    """RGBA run of ``text``, its pen origin at (TEXT_PAD, TEXT_PAD + ascender). Shared: never mutate it."""
    extent = text_extent(text, font)
    ascender = int(font.get_sized_ascender())
    descender = abs(int(font.get_sized_descender()))
    width = math.ceil(max(extent.right, extent.advance)) + 2 * TEXT_PAD
    height = ascender + descender + 2 * TEXT_PAD

    change = _stroke_change(color[:3], ground)
    coverage = np.zeros((width, height), dtype=np.uint16)
    for char, pen in zip(text, _pens(font, text, 0)[0]):
        if char.isspace():
            continue
        ink, first = _letter_coverage(font, char, pen % _STRETCH, change)
        x = TEXT_PAD + pen // _STRETCH + first
        y = TEXT_PAD + ascender - _letter(font, char, 0).top
        coverage[x : x + ink.shape[0], y : y + ink.shape[1]] += ink

    return _inked(np.minimum(coverage, 255) / np.float32(255), color, ground)


def centred_letter(
    char: str,
    font: pygame._freetype.Font,
    size: tuple[int, int],
    color: ColorRGB,
    ground: ColorRGB | None = None,
    nudge: float = 0.0,
) -> pygame.Surface:
    """One letter centred to a fraction of a pixel, for chips too small to round to a whole one."""
    width, height = size
    points = _stretched(font, 0)[0]
    extent = text_extent(char, font, points)
    ascender = int(font.get_sized_ascender(points))
    line_height = ascender + abs(int(font.get_sized_descender(points)))
    big = pygame.Surface((width * _STRETCH, height * _STRETCH), pygame.SRCALPHA)
    with _pen_origin(font):
        x = (big.get_width() - max(extent.right, extent.advance)) / 2 + nudge * _STRETCH
        y = (big.get_height() - line_height) // 2 + ascender
        font.render_to(big, (round(x), y), char, fgcolor=(255, 255, 255), size=points)
    ink = _restroke(pygame.surfarray.array_alpha(big), _stroke_change(color, ground))
    # Averaging is exact coverage. A sharper filter such as Lanczos rings, leaving specks around the letter.
    coverage = ink.reshape(width, _STRETCH, height, _STRETCH).mean(axis=(1, 3)) / 255
    return _inked(coverage, (*color, 255), ground)


def _inked(coverage: np.ndarray, color: tuple[int, int, int, int], ground: ColorRGB | None) -> pygame.Surface:
    surface = pygame.Surface(coverage.shape, pygame.SRCALPHA)
    surface.fill(color[:3])
    alpha = pygame.surfarray.pixels_alpha(surface)
    alpha[:] = ink_alpha(coverage, np.array(color[:3]), None if ground is None else np.array(ground)) * color[3] + 0.5
    del alpha  # release the surface lock
    return surface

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
from enum import Enum, Flag
from functools import lru_cache

from common.parameter import Type
from uilib.text_raster import TextExtent, text_extent


# Input events.
class InputEvent(Enum):
    LEFT = 0  # Encoder left
    RIGHT = 1  # Encoder right
    CLICK = 2  # Encoder click
    LONG_CLICK = 3  # Encoder long click
    EDITED = 4  # Editable text modified (data = string)
    LETTER = 5  # A letter input (internal to TextEditor for now)
    OK = 6  # Ok button
    CANCEL = 7  # Cancel button
    BACKSPACE = 8  # Backspace (text editor)
    CLEAR = 9  # Clear (text editor)


# Alignments. These can be specified at widget creation and will override the
# topleft location of the widget.
class WidgetAlign(Flag):
    NONE = 0
    CENTRE_H = 1
    CENTRE_V = 2
    CENTRE = 3  # This must be CENTRE_H | CENTRE_V


# Text Alignments. Limited to horizontal text for now
class TextHAlign(Enum):
    LEFT = 1
    RIGHT = 2
    CENTRE = 3


# Debug helpers
debug = False
# debug = True


def trace(obj, *args):
    if debug:
        n = None
        if hasattr(obj, "name"):
            n = obj.name
        if n is None:
            n = "<>"
        print(str(type(obj)), n, args)


@lru_cache(maxsize=1024)
def get_line_height(font, size=0):
    """Fixed line height (ascender + descender) for `font`, independent of text."""
    asc = int(font.get_sized_ascender(size))
    desc = abs(int(font.get_sized_descender(size)))
    return asc + desc


def wrap_text(text: str, font, max_w: int) -> list[str]:
    """Word-wrap to `max_w` pixels, keeping blank lines and breaking words too long for a line."""
    out: list[str] = []
    for raw in text.splitlines():
        buf = ""
        for word in raw.split():
            candidate = f"{buf} {word}" if buf else word
            if get_text_size(candidate, font)[0] <= max_w:
                buf = candidate
                continue
            if buf:
                out.append(buf)
            while get_text_size(word, font)[0] > max_w and len(word) > 1:
                n = len(word) - 1
                while n > 1 and get_text_size(word[:n], font)[0] > max_w:
                    n -= 1
                out.append(word[:n])
                word = word[n:]
            buf = word
        out.append(buf)
    return out


def truncate_middle(text: str, font, max_w: int) -> str:
    """Shorten *text* to *max_w* px with an ellipsis in the middle: names of
    captures and IRs often differ only at the end."""
    if get_text_size(text, font)[0] <= max_w:
        return text
    fitted = "…"
    lo, hi = 1, len(text) - 1
    while lo <= hi:
        keep = (lo + hi) // 2
        head = keep // 2
        candidate = text[:head].rstrip() + "…" + text[len(text) - (keep - head) :].lstrip()
        if get_text_size(candidate, font)[0] <= max_w:
            fitted = candidate
            lo = keep + 1
        else:
            hi = keep - 1
    return fitted


def _right_edge(extent: TextExtent) -> int:
    # Past the ink, the pen only crosses blank space, so a fraction of a pixel can go.
    return max(math.ceil(extent.right), math.floor(extent.advance))


@lru_cache(maxsize=1024)
def get_text_size(text_string, font, size=0):
    """Return (width, height) of `text_string` rendered with `font`.

    Width covers both the ink and the pen's travel, whichever reaches further on each side, so ink
    that overhangs its advance ('j', '█') is never clipped. Height is the line height plus any ink
    below the baseline (g/p/y).

    `size` overrides the font's default point size for this measurement only
    (e.g. for supersampled rendering) — 0 means "use the font's own size".
    """
    line_height = get_line_height(font, size)
    if not text_string:
        return (0, line_height)
    extent = text_extent(text_string, font, size)
    return (_right_edge(extent) - math.floor(min(0.0, extent.left)), line_height + max(0, -extent.bottom))


def centred_x(text: str, font, width: float, margin: int = 0) -> int:
    """Where to start ``text`` so its ink is centred in ``width`` px, or starts at ``margin`` if it is too wide."""
    extent = text_extent(text, font)
    return max(math.ceil(margin - extent.left), round((width - extent.left - extent.right) / 2))


# ── common UI utilities ─────────────────────────────────────────────────────

INACTIVE_SHADE = 0.45

# Per-unit arc-ring colours. Derived from the parameter's unit_symbol at render
# time so subclasses don't need to pick colours per slot.
_UNIT_COLORS: dict[str, tuple[int, int, int]] = {
    "dB": (255, 180, 80),
    "Hz": (110, 200, 230),
    "ms": (130, 220, 110),
    "s": (130, 220, 110),
    "%": (200, 200, 200),
}


# Same green as the ms/s unit rings.
_TOGGLE_COLOR = _UNIT_COLORS["ms"]


def color_for_param(param) -> tuple[int, int, int]:
    """Return an arc-ring colour. Toggles read as on/off, so they get a fixed
    green regardless of unit; everything else keys off the unit symbol."""
    if param is not None and param.type == Type.TOGGLED:
        return _TOGGLE_COLOR
    if param is not None and param.unit_symbol is not None:
        return _UNIT_COLORS.get(param.unit_symbol, (200, 200, 200))
    return (200, 200, 200)


def shade_color(color: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return (int(color[0] * factor), int(color[1] * factor), int(color[2] * factor))


def fmt_hz(value: float) -> tuple[str, str]:
    if value >= 1000.0:
        return f"{value / 1000.0:.1f}", "kHz"
    return f"{value:.0f}", "Hz"


@lru_cache(maxsize=1024)
def get_text_bbox(text_string, font):
    """Return (x0, y0, x1, y1) of `text_string`'s ink, matching PIL's
    `ImageFont.getbbox(text)` with the default 'la' anchor.

    Coordinates are relative to the text-draw origin (top-left of the ascender
    line). PIL clamps the bottom edge to the baseline, so glyphs that sit
    entirely above the baseline ('--', '^') still report bottom == ascender.
    """
    if not text_string:
        return (0, 0, 0, 0)
    asc = int(font.get_sized_ascender())
    extent = text_extent(text_string, font)
    x0 = math.floor(min(0.0, extent.left))
    x1 = _right_edge(extent)
    y0 = asc - extent.top
    y1 = asc - min(0, extent.bottom)
    return (x0, y0, x1, y1)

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

from enum import Enum, Flag
from functools import lru_cache

from common.parameter import Type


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


@lru_cache(maxsize=1024)
def get_text_size(text_string, font, size=0):
    """Return (width, height) of `text_string` rendered with `font`.

    Width matches PIL's `font.getbbox(text)[2] - getbbox(text)[0]` exactly:
        bbox_left  = min(0, min_glyph_ink_left_in_pen_coords)
        bbox_right = max(pen_after_last_glyph, max_glyph_ink_right_in_pen_coords)
        width      = bbox_right - bbox_left
    Neither pygame's `rect.x + rect.width` nor `sum(advance_x)` alone matches
    PIL — the former undercounts when ink overhangs past the advance (e.g. 'j'
    LSB<0, '█' max_x>advance), the latter overcounts in the same cases.

    Height = font ascender + font descender + per-text glyph descent overflow
    (for descender glyphs like g/p/y), matching PIL's `bbox[3] + descent`.

    `size` overrides the font's default point size for this measurement only
    (e.g. for supersampled rendering) — 0 means "use the font's own size".
    """
    line_height = get_line_height(font, size)
    if not text_string:
        return (0, line_height)

    # pygame.freetype.Font.get_metrics returns per-glyph
    # (min_x, max_x, min_y, max_y, advance_x, advance_y). Negative values come
    # back as 32-bit unsigned ints — wrap them.
    def _signed(v):
        return v - 0x100000000 if v >= 0x80000000 else v

    pen = 0.0
    ink_left = 0.0
    ink_right = 0.0
    has_any = False
    glyph_desc = 0
    for m in font.get_metrics(text_string, size=size):
        if m is None:
            continue
        min_x = _signed(m[0])
        max_x = _signed(m[1])
        min_y = _signed(m[2])
        adv_x = m[4]
        left = pen + min_x
        right = pen + max_x
        if not has_any:
            ink_left, ink_right, has_any = left, right, True
        else:
            if left < ink_left:
                ink_left = left
            if right > ink_right:
                ink_right = right
        pen += adv_x
        if min_y < 0 and -min_y > glyph_desc:
            glyph_desc = -min_y
    if not has_any:
        return (0, line_height)
    right_edge = max(ink_right, pen)
    left_edge = min(0.0, ink_left)
    width = int(round(right_edge - left_edge))
    return (width, line_height + glyph_desc)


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


def fmt_db(value: float) -> str:
    return f"{value:+.0f}dB"


@lru_cache(maxsize=1024)
def get_text_bbox(text_string, font):
    """Return (x0, y0, x1, y1) of `text_string`'s ink, matching PIL's
    `ImageFont.getbbox(text)` with the default 'la' anchor.

    Coordinates are relative to the text-draw origin (top-left of the ascender
    line). PIL clamps the bottom edge to the baseline, so glyphs that sit
    entirely above the baseline ('--', '^') still report bottom == ascender.
    """
    asc = int(font.get_sized_ascender())

    def _signed(v):
        return v - 0x100000000 if v >= 0x80000000 else v

    pen = 0.0
    ink_left = ink_right = 0.0
    max_y = min_y = 0
    has_any = False
    for m in font.get_metrics(text_string):
        if m is None:
            continue
        g_min_x, g_max_x, g_min_y, g_max_y = (_signed(m[0]), _signed(m[1]), _signed(m[2]), _signed(m[3]))
        left = pen + g_min_x
        right = pen + g_max_x
        if not has_any:
            ink_left, ink_right, has_any = left, right, True
            max_y, min_y = g_max_y, g_min_y
        else:
            ink_left = min(ink_left, left)
            ink_right = max(ink_right, right)
            max_y = max(max_y, g_max_y)
            min_y = min(min_y, g_min_y)
        pen += m[4]
    if not has_any:
        return (0, 0, 0, 0)
    x0 = int(round(min(0.0, ink_left)))
    x1 = int(round(max(ink_right, pen)))
    y0 = asc - max_y
    y1 = asc - min(0, min_y)
    return (x0, y0, x1, y1)

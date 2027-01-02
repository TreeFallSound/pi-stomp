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

"""The circle handle: a filled disc that punches through whatever bar or curve
it sits on, with an optional yellow selection halo.

Shared by every control that marks a value on a track — parametric/graphic EQ
band handles, the parameter-window handle, the mixer's fader/pan handles, and
the arc-ring value bubble — so they read as one visual language. Pure ``uilib``
(no panel deps) so any of them can import it without coupling to another's
module.
"""

from __future__ import annotations

from common.color import SELECT_COLOR
from uilib.coverage import SOFT_EDGE
from uilib.glyphs.circle import CircleGlyph, RingGlyph
from uilib.glyphs.tint import tint_mask

HANDLE_R = 4
HALO_R = 6
HALO_COLOR = SELECT_COLOR

_ERASER_COLOR = (0, 0, 0)

# The yellow line and the black gap inside it, in px, around anything selected on a track.
SELECT_LINE = 1.25
SELECT_GAP = 2.0

# From the handle's radius out to the edge of its disc and the middle of its halo, in px.
_FILL = -0.15
_HALO = _FILL + SELECT_GAP + SELECT_LINE / 2


def paint_circle_handle(
    ctx,
    cx: int,
    cy: int,
    color: tuple[int, int, int],
    selected: bool,
    *,
    radius: int = HANDLE_R,
) -> None:
    """Paint the handle (black eraser, coloured fill, optional halo).

    The black annulus between the disc and the eraser reads as a permanent
    outline against the underlying track/curve. The yellow selection halo sits
    just outside it.
    """
    layers = [
        (CircleGlyph(radius + _HALO, SOFT_EDGE), _ERASER_COLOR),
        (CircleGlyph(radius + _FILL, SOFT_EDGE), color),
    ]
    if selected:
        layers.append((RingGlyph(radius + _HALO, SELECT_LINE / 2, SOFT_EDGE), HALO_COLOR))
    for glyph, tint in layers:
        ctx.paste(tint_mask(glyph.render(), tint), (cx - glyph.half_size, cy - glyph.half_size))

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
from enum import IntEnum

from common.color import ColorRGB

HOT_MARGIN_DB = 6.0
SIGNAL_DBFS = -40.0  # an idle v3 input peaks at -61 with Input Gain at its +12 dB maximum
HOLD_S = 0.5


class InputState(IntEnum):
    OFF = 0
    SIGNAL = 1
    HOT = 2
    CLIPPED = 3


COLORS: dict[InputState, ColorRGB] = {
    InputState.SIGNAL: (34, 139, 34),
    InputState.HOT: (255, 165, 0),
    InputState.CLIPPED: (255, 0, 0),
}


class InputLed:
    """Shows the highest state its input reached in the last ``HOLD_S``."""

    def __init__(self, ledstrip, position: int, clip_dbfs: float) -> None:
        self._pixel = ledstrip.add_pixel(None, position)
        self._pixel.set_enable(False)
        self._reached = {state: -math.inf for state in COLORS}
        self.state = InputState.OFF
        self.set_clip_level(clip_dbfs)

    def set_clip_level(self, clip_dbfs: float) -> None:
        self._clip_dbfs = clip_dbfs

    def _classify(self, peak: float) -> InputState:
        level = 20 * math.log10(peak) if peak > 0 else -math.inf
        if level >= self._clip_dbfs:
            return InputState.CLIPPED
        if level >= self._clip_dbfs - HOT_MARGIN_DB:
            return InputState.HOT
        return InputState.SIGNAL if level >= SIGNAL_DBFS else InputState.OFF

    def update(self, peak: float | None, now: float) -> None:
        """``peak`` is None when no audio ran, which leaves the LED to go dark."""
        if peak is not None:
            reached = self._classify(peak)
            if reached is not InputState.OFF:
                self._reached[reached] = now
        state = max((s for s, at in self._reached.items() if now - at < HOLD_S), default=InputState.OFF)
        if state is self.state:
            return
        self.state = state
        if state is not InputState.OFF:
            self._pixel.set_color(COLORS[state])
        self._pixel.set_enable(state is not InputState.OFF)

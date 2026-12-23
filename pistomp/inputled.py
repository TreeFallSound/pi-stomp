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

# Loopback measurements on the IQaudIO codec, with its Mixin PGA at -1.5 dB and
# ADC at -0.75 dB as shipped: 1% distortion arrives here in JACK.
CLIP_DBFS = -0.2
# The codec's input stage overloads ahead of its gain control, so below this
# gain the signal clips short of full scale by however much the gain takes off.
MIN_HEADROOM_GAIN_DB = -5.0

HOT_MARGIN_DB = 2.0
SIGNAL_DBFS = -33.6
HOLD_S = 0.5


def clip_dbfs(input_gain: float) -> float:
    """Level in JACK at which the input clips, for an Input Gain in dB."""
    return min(CLIP_DBFS, input_gain - MIN_HEADROOM_GAIN_DB)


class InputState(IntEnum):
    OFF = 0
    SIGNAL = 1
    HOT = 2
    CLIPPED = 3


COLORS = {InputState.SIGNAL: "forestgreen", InputState.HOT: "orange", InputState.CLIPPED: "red"}


class InputLed:
    """Shows the highest state its input reached in the last ``HOLD_S``."""

    def __init__(self, ledstrip, position: int, input_gain: float) -> None:
        self._pixel = ledstrip.add_pixel(None, position)
        self._pixel.set_enable(False)
        self._reached = {state: -math.inf for state in COLORS}
        self.state = InputState.OFF
        self.set_input_gain(input_gain)

    def set_input_gain(self, input_gain: float) -> None:
        self._clip_dbfs = clip_dbfs(input_gain)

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

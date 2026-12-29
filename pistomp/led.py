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

"""Footswitch LED presentation: a base frame plus modal takeovers."""

from __future__ import annotations

from dataclasses import dataclass

from common.color import REC_COLOR, ColorRGB


@dataclass(frozen=True)
class LedFrame:
    lit: bool
    color: ColorRGB | None = None
    led_brightness: float = 1.0


def scale_color(color: ColorRGB, brightness: float) -> ColorRGB:
    return (
        min(255, round(color[0] * brightness)),
        min(255, round(color[1] * brightness)),
        min(255, round(color[2] * brightness)),
    )


class RecordingOverlay:
    """One-second blink; the off phase yields the base frame unchanged."""

    PERIOD_S = 1.0
    DUTY = 0.5

    def __init__(self) -> None:
        self.active = False
        self.anchor = 0.0

    def set_state(self, active: bool, now: float) -> None:
        if active and not self.active:
            self.anchor = now
        self.active = active

    def is_on(self, now: float) -> bool:
        return self.active and ((now - self.anchor) % self.PERIOD_S) < self.PERIOD_S * self.DUTY

    def frame(self, base: LedFrame, now: float) -> LedFrame:
        return LedFrame(True, REC_COLOR) if self.is_on(now) else base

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

import time

from pistomp.tuner import TunerReading

_CENTER_HZ = 440.0
_SWEEP_CENTS = 60.0
_SWEEP_PERIOD_S = 8.0


class SweepTuner:
    """A tuner that hears A4 drift from flat to sharp and back."""

    def __init__(self) -> None:
        self._start = time.monotonic()

    def get_reading(self) -> TunerReading:
        now = time.monotonic()
        phase = (now - self._start) % _SWEEP_PERIOD_S / _SWEEP_PERIOD_S
        cents = _SWEEP_CENTS * (1.0 - 2.0 * abs(2.0 * phase - 1.0))
        return TunerReading.of(_CENTER_HZ * 2.0 ** (cents / 1200.0), now)

    def stop(self) -> None:
        pass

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

import math
from dataclasses import dataclass
from typing import Protocol

_NOTE_NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"]
_A4_HZ = 440.0
_A4_MIDI = 69


@dataclass(frozen=True)
class TunerReading:
    note: str
    cents: float
    freq_hz: float
    ideal_hz: float
    ts: float
    midi_note: int = 0

    @classmethod
    def of(cls, freq_hz: float, ts: float) -> "TunerReading":
        """The nearest note to ``freq_hz``, heard at ``ts`` on the monotonic clock."""
        midi = 12.0 * math.log2(freq_hz / _A4_HZ) + _A4_MIDI
        midi_note = round(midi)
        return cls(
            note=_NOTE_NAMES[midi_note % 12] + str(midi_note // 12 - 1),
            cents=(midi - midi_note) * 100.0,
            freq_hz=freq_hz,
            ideal_hz=_A4_HZ * 2 ** ((midi_note - _A4_MIDI) / 12.0),
            ts=ts,
            midi_note=midi_note,
        )


class TunerBackend(Protocol):
    def get_reading(self) -> TunerReading | None: ...
    def stop(self) -> None: ...

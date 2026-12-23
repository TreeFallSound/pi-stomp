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

import ctypes

INPUTS = 2
SLOTS = 1024  # over a second even at 64 frames, so a slow LCD redraw loses no peak
INDEX_MASK = 0xFFFFFFFF


class PeakFrame(ctypes.Structure):
    _fields_ = [
        ("write_index", ctypes.c_uint32),
        ("peaks", ctypes.c_float * (SLOTS * INPUTS)),
    ]


class PeakWriter:
    """Runs in the JACK callback."""

    def __init__(self, frame: PeakFrame) -> None:
        self._frame = frame

    def write(self, first: float, second: float) -> None:
        f = self._frame
        w = f.write_index
        slot = (w % SLOTS) * INPUTS
        f.peaks[slot] = first
        f.peaks[slot + 1] = second
        f.write_index = (w + 1) & INDEX_MASK


class PeakReader:
    def __init__(self, frame: PeakFrame) -> None:
        self._frame = frame
        self._next = frame.write_index

    def read(self) -> tuple[float, float] | None:
        """Each input's highest peak since the last read, or None if no audio ran."""
        f = self._frame
        w = f.write_index
        count = min((w - self._next) & INDEX_MASK, SLOTS - 1)
        self._next = w
        if count == 0:
            return None
        slots = [((w - k) % SLOTS) * INPUTS for k in range(count, 0, -1)]
        return max(f.peaks[s] for s in slots), max(f.peaks[s + 1] for s in slots)

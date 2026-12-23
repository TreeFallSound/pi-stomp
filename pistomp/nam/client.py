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


"""NamClient: spawns the pistomp.nam subprocess and reads its telemetry from shared memory."""

from __future__ import annotations

import ctypes
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum

from pistomp.process_client import AudioProcessClient


class Exit(IntEnum):
    DONE = 0
    SILENCE = 1
    CLIPPED = 2
    ERROR = 3
    DROPPED_OUT = 4
    CANCELLED = 5

    @classmethod
    def of(cls, returncode: int) -> Exit:
        return next((code for code in cls if code == returncode), cls.ERROR)


class NamFrame(ctypes.Structure):
    _fields_ = [
        ("seq", ctypes.c_uint32),
        ("valid", ctypes.c_uint32),
        ("in1", ctypes.c_float),
        ("in2", ctypes.c_float),
        ("in2_max", ctypes.c_float),
        ("noise", ctypes.c_float),
        ("seconds", ctypes.c_float),
    ]


@dataclass(frozen=True)
class Reading:
    """Linear levels. in1 and in2 are peaks since the last reading was published."""

    in1: float
    in2: float
    in2_max: float  # over the whole run
    noise: float  # RMS with the pedal idle; 0 until a recording completes
    seconds: float


class NamClient(AudioProcessClient):
    _module = "pistomp.nam"
    _frame_type = NamFrame

    def play(
        self, wav: str, *, clip_dbfs: float, silence_db: float, spans: Sequence[tuple[float, float]] = (), out: str = ""
    ) -> None:
        """Play the sweep, or only some spans of it in seconds, while recording In2 to `out` if given."""
        args = [f"--wav={wav}", f"--clip-dbfs={clip_dbfs}", f"--silence-db={silence_db}", f"--out={out}"]
        args += [f"--span={start},{end}" for start, end in spans]
        self._spawn(*args)

    def listen(self) -> None:
        """Measure the inputs until stopped."""
        self._spawn()

    def stop(self) -> int | None:
        return self._terminate(timeout=5.0)

    def reading(self) -> Reading | None:
        frame = self._frame
        if not isinstance(frame, NamFrame):
            return None
        for _ in range(8):
            seq = frame.seq
            if seq & 1:
                continue
            valid = frame.valid
            reading = Reading(frame.in1, frame.in2, frame.in2_max, frame.noise, frame.seconds)
            if frame.seq == seq:
                return reading if valid else None
        return None

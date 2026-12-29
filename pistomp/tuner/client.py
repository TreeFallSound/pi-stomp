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

"""TunerClient: runs the tuner in C and reads its pitch from shared memory."""

from __future__ import annotations

import ctypes
import logging

from pistomp.native import program
from pistomp.process_client import AudioProcessClient
from pistomp.tuner.reading import TunerReading


class TunerFrame(ctypes.Structure):
    """tuner_frame.h must agree on this layout. ``seq`` is odd during a write."""

    _fields_ = [
        ("seq", ctypes.c_uint32),
        ("hz", ctypes.c_float),
        ("ts", ctypes.c_double),
    ]


class TunerClient(AudioProcessClient):
    _frame_type = TunerFrame

    def _command(self) -> list[str]:
        return [program("tuner")]

    def start(self, capture_port: str) -> None:
        try:
            self._spawn(capture_port)
        except OSError as e:
            logging.error("tuner: failed to start, so it will show no signal: %s", e)

    def stop(self) -> None:
        self._terminate()

    def get_reading(self) -> TunerReading | None:
        frame = self._frame
        if not isinstance(frame, TunerFrame):
            return None
        for _ in range(8):
            seq = frame.seq
            hz, ts = frame.hz, frame.ts
            if seq % 2 == 0 and frame.seq == seq:
                return TunerReading.of(hz, ts) if hz > 0.0 else None
        return None

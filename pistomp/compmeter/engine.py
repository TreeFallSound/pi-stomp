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
import time
from dataclasses import dataclass

import numpy as np

from pistomp.compmeter.ring import TapFrame, TapReader

_SILENCE_DB = -60.0  # below this input level, GR is meaningless
_MIN_LIN = 1e-9  # floor before log10


@dataclass(frozen=True)
class GrReading:
    """The newest period's levels; ``gr_max_db`` is the peak GR since the previous reading."""

    in_db: float
    out_db: float
    gr_db: float
    gr_max_db: float
    valid: bool
    ts: float


def _level_db(samples: bytes) -> float:
    block = np.frombuffer(samples, dtype=np.float32).astype(np.float64)
    rms = math.sqrt(float(np.mean(block**2))) if block.size else 0.0
    return 20.0 * math.log10(max(rms, _MIN_LIN))


class GrMeter:
    """Per-period ``GR = in_db + makeup_db − out_db``: the output is ``input · comp_gain · makeup``."""

    def __init__(self, frame: TapFrame, makeup_db: float = 0.0) -> None:
        self._reader = TapReader(frame)
        self._makeup_db = makeup_db
        self._latest: GrReading | None = None

    def set_makeup(self, makeup_db: float) -> None:
        self._makeup_db = makeup_db

    def get_reading(self) -> GrReading | None:
        gr_max = 0.0
        for in_samples, out_samples in self._reader.read_new():
            in_db, out_db = _level_db(in_samples), _level_db(out_samples)
            valid = in_db >= _SILENCE_DB
            gr_db = max(0.0, in_db + self._makeup_db - out_db) if valid else 0.0
            gr_max = max(gr_max, gr_db)
            self._latest = GrReading(in_db, out_db, gr_db, gr_max, valid, time.monotonic())
        return self._latest

    def close(self) -> None:
        self._reader.close()

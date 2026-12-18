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

"""GR-meter DSP, reader side: derive gain reduction from tapped periods."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from pistomp.compmeter.ring import INDEX_MASK, MAX_FRAMES, SLOTS, TapFrame, slot_intact

_SILENCE_DB = -60.0  # below this input level, GR is meaningless
_MIN_LIN = 1e-9  # floor before log10

Period = tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]


@dataclass(frozen=True)
class GrReading:
    """Levels of the newest period. ``gr_max_db`` is the largest GR among all
    periods since the previous reading, so a transient between UI frames
    still reaches a peak hold."""

    in_db: float
    out_db: float
    gr_db: float
    gr_max_db: float
    valid: bool
    ts: float


def _to_db(lin: float) -> float:
    return 20.0 * math.log10(max(lin, _MIN_LIN))


def _rms(block: npt.NDArray[np.float32]) -> float:
    return float(np.sqrt(np.mean(block.astype(np.float64) ** 2))) if block.size else 0.0


class TapReader:
    """Single reader of a ``TapFrame``: returns the periods published since its last read."""

    def __init__(self, frame: TapFrame) -> None:
        self._frame = frame
        self._in = np.frombuffer(frame.in_ring, dtype=np.float32).reshape(SLOTS, MAX_FRAMES)
        self._out = np.frombuffer(frame.out_ring, dtype=np.float32).reshape(SLOTS, MAX_FRAMES)
        self._next: int | None = None

    def read_new(self) -> list[Period]:
        f = self._frame
        w = f.write_index
        start = self._next
        if start is None:
            if w == 0:
                return []
            start = (w - 1) & INDEX_MASK
        pending = (w - start) & INDEX_MASK
        if pending >= SLOTS:
            pending = SLOTS - 1
            start = (w - pending) & INDEX_MASK
        copied: list[tuple[int, npt.NDArray[np.float32], npt.NDArray[np.float32]]] = []
        for k in range(pending):
            index = (start + k) & INDEX_MASK
            slot = index % SLOTS
            n = min(int(f.slot_frames[slot]), MAX_FRAMES)
            copied.append((index, self._in[slot, :n].copy(), self._out[slot, :n].copy()))
        after = f.write_index
        self._next = w
        return [(i, o) for index, i, o in copied if slot_intact(index, after)]


class GrMeter:
    """Turns tapped periods into ``GrReading``s.

    ``GR ≈ in_db + makeup_db − out_db`` (clamped ≥ 0): the compressor's output is
    ``input · comp_gain · makeup``, so subtracting the known makeup isolates the
    downward gain it applied. Per-period RMS, unsmoothed, so attack and release
    stay visible.
    """

    def __init__(self, frame: TapFrame, makeup_db: float = 0.0) -> None:
        self._reader = TapReader(frame)
        self._makeup_db = makeup_db
        self._latest: GrReading | None = None

    def set_makeup(self, makeup_db: float) -> None:
        self._makeup_db = makeup_db

    def get_reading(self) -> GrReading | None:
        periods = self._reader.read_new()
        if periods:
            self._latest = self._derive(periods)
        return self._latest

    def _derive(self, periods: list[Period]) -> GrReading:
        gr_max = 0.0
        in_db = out_db = gr_db = _SILENCE_DB
        valid = False
        for in_block, out_block in periods:
            in_db = _to_db(_rms(in_block))
            out_db = _to_db(_rms(out_block))
            valid = in_db >= _SILENCE_DB
            gr_db = max(0.0, in_db + self._makeup_db - out_db) if valid else 0.0
            gr_max = max(gr_max, gr_db)
        return GrReading(in_db=in_db, out_db=out_db, gr_db=gr_db, gr_max_db=gr_max, valid=valid, ts=time.monotonic())

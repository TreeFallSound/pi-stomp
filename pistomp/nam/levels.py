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


"""Codec levels for NAM capture.

Only In2 and Out2 (the right channels) move, and never into the saved mixer state.
"""

from __future__ import annotations

import math

from pistomp.audiocard import Audiocard

OUT2_MIN_DB = -25.75
OUT2_MAX_DB = 0.0
DEFAULT_OUT2_DB = -5.0

IN2_MIN_DB = -4.5  # any lower and the input clips before the converter does
IN2_MAX_DB = 12.0
IN2_STEP_DB = 1.5
TARGET_DBFS = -4.2  # 4 dB below clipping


def in2_gain_for(peak_dbfs: float) -> float:
    """The In2 gain that brings a peak measured at IN2_MIN_DB up to TARGET_DBFS."""
    steps = math.floor((TARGET_DBFS - peak_dbfs) / IN2_STEP_DB)
    return min(IN2_MAX_DB, max(IN2_MIN_DB, IN2_MIN_DB + steps * IN2_STEP_DB))


class CodecLevels:
    """Sets In2 and Out2, and puts them back."""

    def __init__(self, audiocard: Audiocard) -> None:
        self._card = audiocard
        self._saved: dict[str, tuple[float, float]] = {}

    def open(self) -> dict[str, tuple[float, float]]:
        """Note the player's levels, and return them."""
        self._card.flush_store()
        for control in (self._card.CAPTURE_VOLUME, self._card.MASTER):
            volumes = self._card.get_channel_volumes(control) if control is not None else None
            if control is not None and volumes is not None:
                self._saved[control] = volumes
        return dict(self._saved)

    def close(self) -> None:
        for control, (left, right) in self._saved.items():
            self._card.set_channel_volumes(control, left, right, store=False)
        self._saved.clear()

    @property
    def in1_gain(self) -> float:
        control = self._card.CAPTURE_VOLUME
        return self._saved[control][0] if control is not None and control in self._saved else 0.0

    def set_in2(self, db: float) -> None:
        self._set_right(self._card.CAPTURE_VOLUME, db)

    def set_out2(self, db: float) -> None:
        self._set_right(self._card.MASTER, db)

    def _set_right(self, control: str | None, db: float) -> None:
        if control is not None and control in self._saved:
            self._card.set_channel_volumes(control, self._saved[control][0], db, store=False)

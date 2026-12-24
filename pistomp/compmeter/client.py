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

from pistomp.compmeter.engine import GrMeter, GrReading
from pistomp.native import program
from pistomp.native.pair_ring import PairFrame
from pistomp.process_client import AudioProcessClient


class GrMeterClient(AudioProcessClient):
    """A JACK client publishes the levels around the compressor; ``get_reading`` derives GR here."""

    _frame_type = PairFrame

    def __init__(self) -> None:
        super().__init__()
        self._meter: GrMeter | None = None

    def _command(self) -> list[str]:
        return [program("compmeter")]

    def start(self, in_port: str, out_port: str, makeup_db: float) -> None:
        self._spawn(in_port, out_port)
        assert isinstance(self._frame, PairFrame)
        self._meter = GrMeter(self._frame, makeup_db)

    def stop(self) -> None:
        self._meter = None  # the segment can't close while the meter still views it
        self._terminate()

    def set_makeup(self, makeup_db: float) -> None:
        if self._meter is not None:
            self._meter.set_makeup(makeup_db)

    def get_reading(self) -> GrReading | None:
        return self._meter.get_reading() if self._meter is not None else None

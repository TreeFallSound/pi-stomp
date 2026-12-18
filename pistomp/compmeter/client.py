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

"""GrMeterClient: spawns the compmeter tap, derives GR from its SHM ring."""

from __future__ import annotations

from pistomp.compmeter.engine import GrMeter, GrReading
from pistomp.compmeter.ring import TapFrame
from pistomp.process_client import AudioProcessClient


class GrMeterClient(AudioProcessClient):
    """Subprocess-backed compressor GR meter.

    The subprocess only copies periods into shared memory; levels and GR are
    computed here, in ``get_reading``, at the caller's rate.
    """

    _module = "pistomp.compmeter"
    _frame_type = TapFrame

    def __init__(self) -> None:
        super().__init__()
        self._meter: GrMeter | None = None

    def start(self, in_port: str, out_port: str, makeup_db: float, source_spec: str = "jack") -> None:
        self._spawn(in_port, out_port, source_spec)
        frame = self._frame
        assert isinstance(frame, TapFrame)
        self._meter = GrMeter(frame, makeup_db)

    def stop(self) -> None:
        # The meter's views into the segment must go before _terminate closes it.
        self._meter = None
        self._terminate()

    def set_makeup(self, makeup_db: float) -> None:
        """The current makeup gain, so GR stays accurate."""
        if self._meter is not None:
            self._meter.set_makeup(makeup_db)

    def get_reading(self) -> GrReading | None:
        return self._meter.get_reading() if self._meter is not None else None

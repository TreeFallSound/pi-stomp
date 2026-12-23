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

import logging
import time
from pathlib import Path

from common.util import TEARDOWN_JOIN_S
from pistomp.inputmeter.ring import PeakFrame, PeakReader
from pistomp.process_client import AudioProcessClient

RETRY_S = 5.0
_BINARY = Path(__file__).with_name("inputmeter")  # built from inputmeter.c by the Makefile


class InputMeterClient(AudioProcessClient):
    """Peaks of the two inputs, from a JACK client that sees every sample."""

    _frame_type = PeakFrame

    def __init__(self) -> None:
        super().__init__()
        self._reader: PeakReader | None = None
        self._retry_at: float | None = None

    def _command(self) -> list[str]:
        return [str(_BINARY)]

    def start(self) -> None:
        self._retry_at = None
        try:
            self._spawn()
        except OSError as e:
            logging.error("inputmeter: failed to start, so the input LEDs stay dark: %s", e)
            return
        assert isinstance(self._frame, PeakFrame)
        self._reader = PeakReader(self._frame)

    def stop(self) -> None:
        self._retry_at = None
        self._reader = None  # the segment can't close while the reader still views it
        self._terminate(timeout=TEARDOWN_JOIN_S)

    def read(self) -> tuple[float, float] | None:
        """Each input's peak (1.0 is full scale) since the last read, or None if no audio ran."""
        if self._retry_at is not None:
            if time.monotonic() >= self._retry_at:
                self.start()
            return None
        rc = self.poll()
        if rc is not None:
            logging.warning("inputmeter: exited with %d; restarting", rc)
            self.stop()
            self._retry_at = time.monotonic() + RETRY_S
            return None
        return self._reader.read() if self._reader is not None else None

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

"""Synthetic paired source for headless GR-meter tests."""

from __future__ import annotations

import threading
import time

import numpy as np

from pistomp.compmeter.source import PeriodCallback


class PairedToneSource:
    """Synthesises an in/out pair: a sine input and an attenuated output.

    ``out_gain_db`` is the fixed gain the fake "compressor" applies, so tests can
    assert the meter recovers a known gain reduction.
    """

    BLOCK_SIZE = 256

    def __init__(
        self,
        freq_hz: float = 220.0,
        in_amp: float = 0.5,
        out_gain_db: float = -6.0,
        sample_rate: int = 48000,
    ) -> None:
        self._freq = freq_hz
        self._in_amp = in_amp
        self._out_lin = 10.0 ** (out_gain_db / 20.0)
        self._sample_rate = sample_rate
        self._thread: threading.Thread | None = None
        self._running = False
        self._on_period: PeriodCallback | None = None

    def start(self, on_period: PeriodCallback) -> None:
        self._on_period = on_period
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True, name="compmeter-tone")
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._on_period = None

    def _run(self) -> None:
        phase = 0.0
        step = 2.0 * np.pi * self._freq / self._sample_rate
        block_dur = self.BLOCK_SIZE / self._sample_rate
        idx = np.arange(self.BLOCK_SIZE, dtype=np.float32)
        while self._running:
            t0 = time.monotonic()
            in_block = (self._in_amp * np.sin(phase + step * idx)).astype(np.float32)
            phase += step * self.BLOCK_SIZE
            out_block = (in_block * self._out_lin).astype(np.float32)
            if self._on_period is not None:
                self._on_period(in_block.tobytes(), out_block.tobytes(), self.BLOCK_SIZE)
            sleep = block_dur - (time.monotonic() - t0)
            if sleep > 0:
                time.sleep(sleep)

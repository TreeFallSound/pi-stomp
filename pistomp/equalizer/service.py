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
import math
import subprocess
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING

import common.token as Token
from common.util import TEARDOWN_JOIN_S
from pistomp.equalizer.client import EqualizerClient

if TYPE_CHECKING:
    from pistomp.settings import Settings

BUNDLE = "/home/pistomp/.lv2/fil4.lv2"

_DIRECT = (("mod-monitor:out_1", "system:playback_1"), ("mod-monitor:out_2", "system:playback_2"))


class Equalizer:
    """Owns the sound's way from the pedalboard to the speakers: through the EQ's program while it is on, else direct.

    The program moves the connection itself. A worker thread waits for it to exit and repairs the direct connection,
    because a killed program leaves neither.

    ``enabled`` persists on each change. ``set_value`` is live only; ``store_values`` persists, because a settings
    write per encoder detent would stall the UI loop. If the program dies, ``enabled`` turns off but the setting
    stays, so the next start tries again.
    """

    def __init__(self, settings: "Settings", bundle: str = BUNDLE) -> None:
        self._settings = settings
        self._bundle = bundle
        self._enabled: bool = bool(settings.get_setting(Token.EQUALIZER_ENABLED))
        self._values = _numbers(settings.get_setting(Token.EQUALIZER_VALUES))
        self._muted = False
        self._closing = False
        self._client: EqualizerClient | None = None
        self._lock = threading.Lock()  # guards the fields above, and who holds the connection
        self._wake = threading.Event()
        self._worker = threading.Thread(target=self._work, name="equalizer", daemon=True)

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def values(self) -> dict[str, float]:
        return dict(self._values)

    def start(self) -> None:
        """Restore the sound, which an earlier run may have left muted, and start the EQ if the player left it on.

        Exits if the plugin is missing, even with the EQ off, so that turning it on mid-set can't fail."""
        if not Path(self._bundle, "manifest.ttl").is_file():
            sys.exit(f"x42-eq is missing from {self._bundle}. To restore it, reset the factory plugins in Recovery.")
        self._wake.set()
        self._worker.start()

    def stop(self) -> None:
        if not self._worker.is_alive():
            return
        with self._lock:
            self._closing = True
            if self._client is not None:
                self._client.request_stop()
        self._wake.set()
        self._worker.join(TEARDOWN_JOIN_S)

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = enabled
            if self._client is not None and not enabled:
                self._client.request_stop()
        self._wake.set()
        self._settings.set_setting(Token.EQUALIZER_ENABLED, enabled)

    def set_value(self, symbol: str, value: float) -> None:
        with self._lock:
            self._values[symbol] = value
            if self._client is not None:
                self._client.set_value(symbol, value)

    def store_values(self) -> None:
        if self._settings.get_setting(Token.EQUALIZER_VALUES) != self._values:
            self._settings.set_setting(Token.EQUALIZER_VALUES, dict(self._values))

    def set_muted(self, muted: bool) -> None:
        with self._lock:
            self._muted = muted
            if self._client is not None:
                self._client.set_muted(muted)
            else:
                self._connect_directly()

    # ── worker thread ─────────────────────────────────────────────────────────

    def _work(self) -> None:
        with self._lock:
            self._connect_directly()
        while not self._closing:
            self._wake.wait()
            self._wake.clear()
            self._run_program()

    def _run_program(self) -> None:
        with self._lock:
            if self._closing or not self._enabled:
                return
            client = EqualizerClient()
            try:
                client.start(self._bundle, self._values, muted=self._muted)
            except OSError as e:
                logging.error("equalizer: failed to start: %s", e)
                self._enabled = False
                return
            self._client = client
        client.wait()
        with self._lock:
            self._client = None
            if not client.stop_requested:
                logging.error("equalizer: exited unexpectedly (%s)", client.poll())
                self._enabled = False
            client.close()
            self._connect_directly()

    def _connect_directly(self) -> None:
        for source, sink in _DIRECT:
            _run("jack_disconnect" if self._muted else "jack_connect", source, sink)


def _numbers(stored: object) -> dict[str, float]:
    if not isinstance(stored, dict):
        return {}
    return {
        str(symbol): float(value)
        for symbol, value in stored.items()
        if isinstance(value, (int, float)) and math.isfinite(value)
    }


def _run(tool: str, source: str, sink: str) -> None:
    """Fails harmlessly if there is nothing to change."""
    try:
        subprocess.call([tool, source, sink], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2.0)
    except (subprocess.SubprocessError, FileNotFoundError) as e:
        logging.warning("%s %s %s: %s", tool, source, sink, e)

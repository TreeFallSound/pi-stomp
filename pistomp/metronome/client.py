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
"""MetronomeClient: spawns and controls the metronome subprocess."""

from __future__ import annotations

from common.util import TEARDOWN_JOIN_S
from pistomp.native import program
from pistomp.process_client import AudioProcessClient


class MetronomeClient(AudioProcessClient):
    """Subprocess-backed click. Control is via stdin, one command per line::

    enable   — start clicking
    disable  — leave the JACK graph, so an unused click costs no DSP load
    level DB — set the click level in dB
    stop     — deactivate and exit
    """

    def _command(self) -> list[str]:
        return [program("metronome")]

    def start(self, *, enabled: bool, level_db: float) -> None:
        self._spawn("enabled" if enabled else "disabled", repr(float(level_db)))

    def stop(self) -> None:
        self._terminate(timeout=TEARDOWN_JOIN_S)

    def set_enabled(self, enabled: bool) -> None:
        self._send(b"enable\n" if enabled else b"disable\n")

    def set_level(self, level_db: float) -> None:
        self._send(f"level {float(level_db)!r}\n".encode())

    def _send(self, line: bytes) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            return
        try:
            proc.stdin.write(line)
            proc.stdin.flush()
        except OSError:
            pass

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
"""EqualizerClient: spawns and controls the EQ subprocess."""

from __future__ import annotations

from collections.abc import Mapping

from pistomp.native import program
from pistomp.process_client import AudioProcessClient


class EqualizerClient(AudioProcessClient):
    """The EQ. Until it exits, the sound reaches the speakers through it."""

    def __init__(self) -> None:
        super().__init__()
        self.stop_requested = False

    def _command(self) -> list[str]:
        return [program("eq")]

    def start(self, bundle: str, values: Mapping[str, float], *, muted: bool) -> None:
        self._spawn(bundle, "mute" if muted else "unmute", *(f"{s}={v!r}" for s, v in values.items()))

    def set_value(self, symbol: str, value: float) -> None:
        self._send(f"set {symbol}={value!r}")

    def set_muted(self, muted: bool) -> None:
        self._send("mute" if muted else "unmute")

    def request_stop(self) -> None:
        self.stop_requested = True
        self._send("stop")

    def close(self) -> None:
        self._terminate()

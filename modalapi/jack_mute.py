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
"""
Local-monitor mute: disconnects the pedalboard and the metronome from system:playback so the pi's audio out goes
silent. Other JACK clients (e.g. mod-peakmeter, netJACK2) still receive the signal.
"""

from typing import Protocol


class Mutable(Protocol):
    def set_muted(self, muted: bool) -> None: ...


class JackMute:
    """Mutes everything that plays to the speakers. Every start of pi-Stomp begins unmuted."""

    def __init__(self, *players: Mutable) -> None:
        self._players = players
        self._muted = False

    def is_muted(self) -> bool:
        return self._muted

    def mute(self) -> None:
        self._set(True)

    def unmute(self) -> None:
        self._set(False)

    def _set(self, muted: bool) -> None:
        self._muted = muted
        for player in self._players:
            player.set_muted(muted)

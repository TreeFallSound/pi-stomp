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

from collections.abc import Iterable
from typing import Protocol

import pistomp.switchstate as switchstate


def chord_key(switches: Iterable[int]) -> str:
    """"fs:0+1" for footswitches 0 and 1."""
    return "fs:" + "+".join(str(i) for i in sorted(switches))


class LongpressMember(Protocol):
    """Structural view of a Footswitch. Keeps this module off the Footswitch
    import, the way pistomp.input.dispatch keeps PanelOps off uilib.Panel."""

    @property
    def longpress_key(self) -> str: ...

    @property
    def press_state(self) -> switchstate.Value: ...


class _Chord:
    def __init__(self, key: str, members: list[LongpressMember]):
        self.key = key
        self.members = members
        # Set when this chord fires; silences the members that have yet to
        # mature, cleared once the whole chord is released.
        self.spent = False

    @property
    def any_held(self) -> bool:
        return any(m.press_state is not switchstate.Value.RELEASED for m in self.members)

    def satisfied_by(self, fs: LongpressMember) -> bool:
        """True when every member other than the one maturing is held and has
        not spent its own longpress. All members, not any — a partly-stomped
        chord fires nothing."""
        return all(m.press_state is switchstate.Value.PRESSED for m in self.members if m is not fs)


class FootswitchChords:
    """Picks the LONGPRESS row for a matured longpress: a chord's, the footswitch's
    own, or none. Answers at once, from which switches are down."""

    def __init__(self):
        self._chords: list[_Chord] = []

    def rebuild(self, chords: dict[str, list[LongpressMember]]) -> None:
        """`chords` maps a chord_key to its members."""
        self._chords = [_Chord(key, members) for key, members in chords.items()]

    def poll(self):
        """Call once per poll cycle. Re-arms a fired chord when all its members are up."""
        for chord in self._chords:
            if chord.spent and not chord.any_held:
                chord.spent = False

    def observe(self, fs: LongpressMember) -> str | None:
        """The key to fire, or None for the rest of a chord that already fired."""
        mine = [c for c in self._chords if any(m is fs for m in c.members)]

        satisfied = [c for c in mine if not c.spent and c.satisfied_by(fs)]
        if satisfied:
            # Most specific wins: a 3-chord outranks a pair drawn from it.
            winner = max(satisfied, key=lambda c: len(c.members))
            winner.spent = True
            return winner.key

        return None if any(c.spent for c in mine) else fs.longpress_key

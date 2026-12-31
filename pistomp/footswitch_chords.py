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
    """The identity a chord's LONGPRESS row is keyed by."""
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
    """Decides which LONGPRESS row a matured footswitch longpress fires: a
    chord's, its own, or none.

    The handler owns one instance, rebuilt on each pedalboard change.
    Resolution is synchronous — a longpress fires the moment the switch matures,
    never after a wait. It can be, because the chord question is answered by
    physical hold state rather than by the partners' own longpresses: when the
    first member of a chord reaches its hold threshold, every other member is
    already held, so the chord is decided right there and the partners' later
    longpresses are redundant. `PRESSED` (held, hasn't matured yet) is what marks
    a genuine simultaneous stomp; a member sitting in `LONGPRESSED` is a foot
    parked on a switch that already spent its own longpress, and forms no chord.
    """

    def __init__(self):
        self._chords: list[_Chord] = []

    def rebuild(self, chords: dict[str, list[LongpressMember]]) -> None:
        """Replace the chords, by key, for a new pedalboard."""
        self._chords = [_Chord(key, members) for key, members in chords.items()]

    def poll(self):
        """Release reconciliation. Call once per poll cycle. No timing — a
        spent chord re-arms only once every one of its members is up, which is
        what stops it from firing twice off one gesture."""
        for chord in self._chords:
            if chord.spent and not chord.any_held:
                chord.spent = False

    def observe(self, fs: LongpressMember) -> str | None:
        """The key of the row to fire for a matured longpress, or None for a
        remaining member of a chord that already fired."""
        mine = [c for c in self._chords if any(m is fs for m in c.members)]

        satisfied = [c for c in mine if not c.spent and c.satisfied_by(fs)]
        if satisfied:
            # Most specific wins: a 3-chord outranks a pair drawn from it.
            winner = max(satisfied, key=lambda c: len(c.members))
            winner.spent = True
            return winner.key

        return None if any(c.spent for c in mine) else fs.longpress_key

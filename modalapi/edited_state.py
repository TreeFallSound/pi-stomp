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

"""mod-ui's edited flags, mirrored. An older mod-ui never broadcasts them, so both stay clean."""

from dataclasses import dataclass, replace

from modalapi.ws_protocol import PedalboardEditedMessage, SnapshotEditedMessage


@dataclass(frozen=True)
class EditedFlags:
    pedalboard: bool = False
    snapshot: bool = False

    @property
    def any(self) -> bool:
        return self.pedalboard or self.snapshot


class EditedState:
    def __init__(self) -> None:
        self._flags = EditedFlags()

    @property
    def flags(self) -> EditedFlags:
        return self._flags

    def apply(self, msg: PedalboardEditedMessage | SnapshotEditedMessage) -> None:
        if isinstance(msg, PedalboardEditedMessage):
            self._flags = replace(self._flags, pedalboard=msg.edited)
        else:
            self._flags = replace(self._flags, snapshot=msg.edited)

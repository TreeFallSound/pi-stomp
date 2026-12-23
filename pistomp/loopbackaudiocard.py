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

import pistomp.audiocard as audiocard
from pistomp.alsa_pcm import card_index_for_id

LOOPBACK_CARD_ID = "Probe"


class LoopbackAudiocard(audiocard.Audiocard):
    def __init__(self, cwd: str) -> None:
        super().__init__(cwd)
        index = card_index_for_id(LOOPBACK_CARD_ID)
        self.card_index = index if index is not None else -1

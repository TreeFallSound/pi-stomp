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


class Audioinjector(audiocard.Audiocard):
    NAME = "AudioInjector"
    SHORT_NAME = "Injector"
    MASTER_RANGE = audiocard.HAT_MASTER_RANGE
    CAPTURE_RANGE = audiocard.HAT_CAPTURE_RANGE
    HAS_INPUT_METER = True

    def __init__(self, cwd):
        super(Audioinjector, self).__init__(cwd)
        self.CAPTURE_VOLUME = 'Capture'
        self.MASTER = 'Master'
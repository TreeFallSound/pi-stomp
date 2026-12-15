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

import logging
import re
import subprocess

import pistomp.audiocard as audiocard
from pistomp.alsa_pcm import card_index_for_id

_PLAYBACK_VOLUME = re.compile(r"name='(.+) Playback Volume'")
_DB_SCALE = re.compile(r"dBscale-min=(-?[\d.]+)dB,step=([\d.]+)dB")
_DB_MINMAX = re.compile(r"dBminmax-min=(-?[\d.]+)dB,max=(-?[\d.]+)dB")
_STEPS = re.compile(r"min=(\d+),max=(\d+)")


def parse_playback_volume(contents: str) -> tuple[str, audiocard.Range] | None:
    blocks = re.split(r"(?m)^numid=", contents)
    for block in blocks:
        name = _PLAYBACK_VOLUME.search(block)
        if name is None:
            continue
        rng = _db_range(block)
        if rng is not None:
            return name.group(1), rng
    return None


def _db_range(block: str) -> audiocard.Range | None:
    minmax = _DB_MINMAX.search(block)
    if minmax:
        return audiocard.Range(float(minmax.group(1)), float(minmax.group(2)))
    scale = _DB_SCALE.search(block)
    steps = _STEPS.search(block)
    if scale and steps:
        lo = float(scale.group(1))
        return audiocard.Range(lo, lo + float(scale.group(2)) * (int(steps.group(2)) - int(steps.group(1))))
    return None


class UsbAudiocard(audiocard.Audiocard):
    def __init__(self, cwd: str, card_id: str, card_name: str | None = None) -> None:
        super().__init__(cwd)
        self.SHORT_NAME = card_id
        self.NAME = card_name or card_id
        index = card_index_for_id(card_id)
        self.card_index = index if index is not None else -1
        self._master_has_switch = False
        found = parse_playback_volume(self._amixer("contents")) if index is not None else None
        if found is not None:
            self.MASTER, self.MASTER_RANGE = found[0], found[1]
            self._master_has_switch = "pswitch" in self._amixer("sget", found[0])

    def set_output_muted(self, muted: bool) -> None:
        if self._master_has_switch:
            super().set_output_muted(muted)

    def _amixer(self, *args: str) -> str:
        try:
            out = subprocess.run(
                ["amixer", "-c", str(self.card_index), *args], capture_output=True, text=True, timeout=2
            )
        except (OSError, subprocess.SubprocessError):
            logging.error("amixer failed on card %d", self.card_index)
            return ""
        return out.stdout

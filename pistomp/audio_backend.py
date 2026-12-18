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
from dataclasses import dataclass
from typing import Literal

BACKEND_FILE = "/run/pistomp/jack-backend"


@dataclass(frozen=True)
class AudioBackend:
    backend: Literal["alsa", "loopback"] = "alsa"
    external: bool = False
    card_id: str | None = None
    card_name: str | None = None
    capture: int | None = None
    playback: int | None = None
    reason: str | None = None

    @property
    def runs_configured_card(self) -> bool:
        """jackd opened the card JACK_DEVICE names: no loopback stands in for it."""
        return self.backend == "alsa" and self.reason is None

    @staticmethod
    def read(path: str = BACKEND_FILE) -> "AudioBackend":
        """A missing or unreadable file means the HAT."""
        try:
            with open(path) as f:
                lines = f.read().splitlines()
        except OSError:
            return AudioBackend()
        fields = dict(line.split("=", 1) for line in lines if "=" in line)
        backend = fields.get("BACKEND")
        if backend not in ("alsa", "loopback"):
            logging.warning("%s has no usable BACKEND; assuming the HAT", path)
            return AudioBackend()
        return AudioBackend(
            backend=backend,
            external=fields.get("EXTERNAL") == "1",
            card_id=fields.get("CARD_ID") or None,
            card_name=fields.get("CARD_NAME") or None,
            capture=_count(fields.get("CAPTURE")),
            playback=_count(fields.get("PLAYBACK")),
            reason=fields.get("REASON") or None,
        )


def _count(value: str | None) -> int | None:
    return int(value) if value is not None and value.isdigit() else None

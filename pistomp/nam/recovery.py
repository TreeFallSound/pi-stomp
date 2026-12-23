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


"""Puts the pedal back if the app stopped with the NAM Capture page open.

Connections and codec levels outlive the app, so without this the board would stay
silent. Reconnecting the outputs at every start instead would undo the player's mute,
which is a disconnection too. The note is lost on reboot, and so is what it describes.
"""

from __future__ import annotations

import json
import logging
import tempfile
from collections.abc import Mapping
from pathlib import Path

from pistomp.audiocard import Audiocard
from pistomp.nam import routing

NOTE = Path(tempfile.gettempdir()) / "pistomp-nam-restore.json"


def remember(connections: routing.Saved, levels: Mapping[str, tuple[float, float]]) -> None:
    try:
        NOTE.write_text(json.dumps({"connections": connections, "levels": levels}))
    except OSError as exc:
        logging.warning("NAM recovery note not written: %s", exc)


def forget() -> None:
    NOTE.unlink(missing_ok=True)


def recover(audiocard: Audiocard) -> None:
    """Call once at startup."""
    try:
        note = json.loads(NOTE.read_text())
    except FileNotFoundError:
        return
    except (OSError, ValueError) as exc:
        logging.warning("NAM recovery note not readable: %s", exc)
        forget()
        return
    logging.warning("NAM Capture was open when the app stopped; restoring routing and levels")
    try:
        for control, (left, right) in note["levels"].items():
            if control in (audiocard.CAPTURE_VOLUME, audiocard.MASTER):
                audiocard.set_channel_volumes(str(control), float(left), float(right), store=False)
        routing.restore([(str(src), str(dst)) for src, dst in note["connections"]])
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        logging.warning("NAM recovery note not understood: %s", exc)
    forget()

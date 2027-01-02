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

import ctypes
import errno
import logging
import threading
from queue import SimpleQueue

# alsa/seq_event.h, alsa/seq.h
_PORT_START, _PORT_EXIT = 63, 64
_OPEN_INPUT = 2
_CAP_WRITE, _CAP_SUBS_WRITE = 1 << 1, 1 << 6
_TYPE_APPLICATION = 1 << 20
_ANNOUNCE = (0, 1)
_EVENT_SIZE, _EVENT_ADDRESS = 28, 16

_UNWATCHED = "ALSA is not available: MIDI replugs will not be watched"


def listen() -> SimpleQueue[tuple[bool, str]]:
    """A queue that gets (gone, "client:port") for each MIDI port that appears or goes.
    Stays empty without ALSA."""
    events: SimpleQueue[tuple[bool, str]] = SimpleQueue()
    try:
        alsa = ctypes.CDLL("libasound.so.2")
    except OSError:
        logging.warning(_UNWATCHED)
        return events
    seq = ctypes.c_void_p()
    if alsa.snd_seq_open(ctypes.byref(seq), b"default", _OPEN_INPUT, 0) < 0:
        logging.warning(_UNWATCHED)
        return events
    port = alsa.snd_seq_create_simple_port(seq, b"announce", _CAP_WRITE | _CAP_SUBS_WRITE, _TYPE_APPLICATION)
    alsa.snd_seq_connect_from(seq, port, *_ANNOUNCE)

    def run() -> None:
        event = ctypes.POINTER(ctypes.c_ubyte * _EVENT_SIZE)()
        while (result := alsa.snd_seq_event_input(seq, ctypes.byref(event))) >= 0 or result == -errno.ENOSPC:
            if result < 0:
                continue  # the input buffer overflowed
            data = event.contents
            if data[0] in (_PORT_START, _PORT_EXIT):
                client, number = data[_EVENT_ADDRESS : _EVENT_ADDRESS + 2]
                events.put((data[0] == _PORT_EXIT, f"{client}:{number}"))

    threading.Thread(target=run, daemon=True, name="alsa-announce").start()
    return events

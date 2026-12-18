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

"""Shared-memory ring of whole JACK periods, written by the tap and read by the UI.

The tap subprocess copies each period's input and output audio into the next
slot and then publishes it by advancing ``write_index``. It does no math and
imports no numpy: work in the JACK callback, or a worker thread contending for
its GIL, is what costs the audio thread. The reader computes levels on its own
side of the process boundary.

One writer, one reader, no locks. A reader re-checks ``write_index`` after
copying and drops any slot the writer may have reached meanwhile. Slots are
read whole and never across the ring's end, so the period size may differ
from the reader's window, or change mid-stream.
"""

from __future__ import annotations

import ctypes

SLOTS = 16
MAX_FRAMES = 2048
INDEX_MASK = 0xFFFFFFFF
_SAMPLE_BYTES = ctypes.sizeof(ctypes.c_float)
_SLOT_BYTES = MAX_FRAMES * _SAMPLE_BYTES

AudioBuffer = bytes | bytearray | memoryview


class TapFrame(ctypes.Structure):
    _fields_ = [
        ("write_index", ctypes.c_uint32),
        ("slot_frames", ctypes.c_uint32 * SLOTS),
        ("in_ring", ctypes.c_float * (SLOTS * MAX_FRAMES)),
        ("out_ring", ctypes.c_float * (SLOTS * MAX_FRAMES)),
    ]


def slot_intact(index: int, write_index_after: int) -> bool:
    """True if the slot for period ``index`` was not being overwritten.

    The writer fills period ``w``'s slot while ``write_index == w``; ``index``
    shares that slot with ``index + SLOTS``.
    """
    return ((write_index_after - index) & INDEX_MASK) < SLOTS


class TapWriter:
    """Single writer. Runs in the JACK process callback: no allocation beyond slicing."""

    def __init__(self, frame: TapFrame) -> None:
        self._frame = frame
        self._in = memoryview(frame.in_ring).cast("B")
        self._out = memoryview(frame.out_ring).cast("B")

    def write(self, in_buf: AudioBuffer, out_buf: AudioBuffer, frames: int) -> None:
        f = self._frame
        w = f.write_index
        slot = w % SLOTS
        frames = min(frames, MAX_FRAMES)
        n = frames * _SAMPLE_BYTES
        off = slot * _SLOT_BYTES
        self._in[off : off + n] = in_buf if len(in_buf) == n else memoryview(in_buf)[:n]
        self._out[off : off + n] = out_buf if len(out_buf) == n else memoryview(out_buf)[:n]
        f.slot_frames[slot] = frames
        f.write_index = (w + 1) & INDEX_MASK

    def close(self) -> None:
        self._in.release()
        self._out.release()

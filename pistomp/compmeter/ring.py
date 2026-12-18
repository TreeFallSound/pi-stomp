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

SLOTS = 16
MAX_FRAMES = 2048
INDEX_MASK = 0xFFFFFFFF
_SAMPLE_BYTES = ctypes.sizeof(ctypes.c_float)
_SLOT_BYTES = MAX_FRAMES * _SAMPLE_BYTES

AudioBuffer = bytes | bytearray | memoryview
Period = tuple[bytes, bytes]


class TapFrame(ctypes.Structure):
    _fields_ = [
        ("write_index", ctypes.c_uint32),
        ("slot_frames", ctypes.c_uint32 * SLOTS),
        ("in_ring", ctypes.c_float * (SLOTS * MAX_FRAMES)),
        ("out_ring", ctypes.c_float * (SLOTS * MAX_FRAMES)),
    ]


class TapWriter:
    """Runs in the JACK callback, so it only copies: any math there, or a thread
    contending for this process's GIL, costs the audio thread."""

    def __init__(self, frame: TapFrame) -> None:
        self._frame = frame
        self._in = memoryview(frame.in_ring).cast("B")
        self._out = memoryview(frame.out_ring).cast("B")

    def write(self, in_buf: AudioBuffer, out_buf: AudioBuffer, frames: int) -> None:
        f = self._frame
        w = f.write_index
        slot = w % SLOTS
        frames = min(frames, MAX_FRAMES)
        off = slot * _SLOT_BYTES
        end = off + frames * _SAMPLE_BYTES
        self._in[off:end] = memoryview(in_buf)[: end - off]
        self._out[off:end] = memoryview(out_buf)[: end - off]
        f.slot_frames[slot] = frames
        f.write_index = (w + 1) & INDEX_MASK

    def close(self) -> None:
        self._in.release()
        self._out.release()


class TapReader:
    """The (in, out) float32 bytes of each period published since the last read."""

    def __init__(self, frame: TapFrame) -> None:
        self._frame = frame
        self._in = memoryview(frame.in_ring).cast("B")
        self._out = memoryview(frame.out_ring).cast("B")
        self._next = frame.write_index

    def read_new(self) -> list[Period]:
        f = self._frame
        w = f.write_index
        count = min((w - self._next) & INDEX_MASK, SLOTS - 1)
        copied: list[tuple[int, Period]] = []
        for index in ((w - k) & INDEX_MASK for k in range(count, 0, -1)):
            slot = index % SLOTS
            off = slot * _SLOT_BYTES
            end = off + min(int(f.slot_frames[slot]), MAX_FRAMES) * _SAMPLE_BYTES
            copied.append((index, (bytes(self._in[off:end]), bytes(self._out[off:end]))))
        after = f.write_index
        self._next = w
        # The writer fills period `after`'s slot, shared with `after - SLOTS`: anything that old may be torn.
        return [period for index, period in copied if (after - index) & INDEX_MASK < SLOTS]

    def close(self) -> None:
        self._in.release()
        self._out.release()

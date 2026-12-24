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

"""The clients' DSP without JACK, for tests and offline tools. Needs a C compiler."""

from __future__ import annotations

import ctypes
import subprocess
import tempfile
from ctypes import POINTER, c_double, c_float, c_int, c_int32, c_int64, c_uint16, c_uint32
from functools import cache
from pathlib import Path

import numpy as np
import numpy.typing as npt

from pistomp.native import SOURCE_DIR

Samples = npt.NDArray[np.float32]

PITCH_FRAME = 7746
PITCH_RATE_HZ = 20
_PITCH_FFT = 8192
_PITCH_MAX_LAG = PITCH_FRAME - 6144


class Pitch(ctypes.Structure):
    """struct pitch in pitch.h."""

    _fields_ = [
        ("sample_rate", c_double),
        ("min_lag", c_int),
        ("max_lag", c_int),
        ("previous_rms", c_float),
        ("holdoff", c_int),
        ("history", c_float * 5),
        ("history_length", c_int),
        ("hz", c_float),
        ("estimates", c_uint32),
        ("cos_table", c_float * _PITCH_FFT),
        ("sin_table", c_float * _PITCH_FFT),
        ("reversed", c_uint16 * _PITCH_FFT),
        ("re", c_float * _PITCH_FFT),
        ("im", c_float * _PITCH_FFT),
        ("difference", c_float * (_PITCH_MAX_LAG + 1)),
    ]


class Transport(ctypes.Structure):
    """struct transport in click.h."""

    _fields_ = [
        ("rolling", c_int32),
        ("frame", c_uint32),
        ("bar", c_int32),
        ("beat", c_int32),
        ("tick", c_double),
        ("ticks_per_beat", c_double),
        ("beats_per_bar", c_double),
        ("beats_per_minute", c_double),
    ]


class Click(ctypes.Structure):
    """struct click in click.h."""

    _fields_ = [
        ("sample_rate", c_double),
        ("accent", POINTER(c_float)),
        ("normal", POINTER(c_float)),
        ("length", c_int),
        ("wave", POINTER(c_float)),
        ("wave_gain", c_float),
        ("wave_pos", c_int),
        ("locked", c_int),
        ("origin", c_double),
        ("beats_per_minute", c_double),
        ("beats_per_bar", c_int),
        ("beat", c_int64),
    ]


@cache
def _library() -> ctypes.CDLL:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "offline.so"
        sources = [str(SOURCE_DIR / name) for name in ("pitch.c", "click.c")]
        subprocess.run(["cc", "-shared", "-fPIC", "-O3", "-o", str(path), *sources, "-lm"], check=True)
        library = ctypes.CDLL(str(path))
    library.pitch_init.argtypes = [POINTER(Pitch), c_double]
    library.pitch_detect.argtypes = [POINTER(Pitch), POINTER(c_float)]
    library.pitch_detect.restype = c_float
    library.pitch_update.argtypes = [POINTER(Pitch), POINTER(c_float)]
    library.click_init.argtypes = [POINTER(Click), c_double]
    library.click_render.argtypes = [POINTER(Click), POINTER(Transport), c_float, POINTER(c_float), c_int]
    return library


class PitchTracker:
    """What the tuner shows, given PITCH_FRAME samples at PITCH_RATE_HZ."""

    def __init__(self, sample_rate: int) -> None:
        self._state = Pitch()
        _library().pitch_init(self._state, sample_rate)

    def detect(self, frame: Samples) -> float | None:
        """The pitch of one frame alone, in Hz."""
        return _library().pitch_detect(self._state, _pointer(frame, PITCH_FRAME)) or None

    def update(self, frame: Samples) -> float | None:
        """The pitch to show after this frame, in Hz."""
        _library().pitch_update(self._state, _pointer(frame, PITCH_FRAME))
        return self._state.hz or None


class ClickRenderer:
    def __init__(self, sample_rate: int) -> None:
        self._state = Click()
        if _library().click_init(self._state, sample_rate):
            raise MemoryError

    def render(self, at: Transport, gain: float, out: Samples) -> None:
        _library().click_render(self._state, at, gain, _pointer(out, len(out)), len(out))


def _pointer(samples: Samples, count: int) -> ctypes.Array[c_float]:
    assert samples.dtype == np.float32 and len(samples) == count
    return (c_float * count).from_buffer(np.ascontiguousarray(samples).data)

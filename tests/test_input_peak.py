"""The input meter's peak ignores the codec's constant offset."""

import ctypes
import math
import subprocess
from pathlib import Path

import numpy as np
import pytest

import pistomp.inputmeter

_HEADER_DIR = Path(pistomp.inputmeter.__file__).parent
_RATE = 48000
_PERIOD = 64
_OFFSET = 0.0027  # -51 dBFS, as measured on a v3

_PROGRAM = """
#include "input_peak.h"
float peak_of(const float *samples, unsigned frames, float rate, float *offset)
{
    return input_peak(samples, frames, rate, offset);
}
"""


@pytest.fixture(scope="module")
def library(tmp_path_factory: pytest.TempPathFactory) -> ctypes.CDLL:
    directory = tmp_path_factory.mktemp("input_peak")
    source, binary = directory / "peak.c", directory / "peak.so"
    source.write_text(_PROGRAM)
    subprocess.run(["cc", "-shared", "-fPIC", "-I", str(_HEADER_DIR), "-o", str(binary), str(source), "-lm"], check=True)
    library = ctypes.CDLL(str(binary))
    pointer = ctypes.POINTER(ctypes.c_float)
    library.peak_of.argtypes = [pointer, ctypes.c_uint, ctypes.c_float, pointer]
    library.peak_of.restype = ctypes.c_float
    return library


def _last_half_second(library: ctypes.CDLL, samples: np.ndarray) -> float:
    """Highest peak in dBFS, once the offset has settled."""
    offset = ctypes.c_float(0.0)
    peaks = [
        library.peak_of((ctypes.c_float * _PERIOD)(*period), _PERIOD, _RATE, offset)
        for period in samples.reshape(-1, _PERIOD)
    ]
    return 20 * math.log10(max(peaks[-_RATE // 2 // _PERIOD :]))


@pytest.mark.parametrize("offset", [_OFFSET, -_OFFSET])
def test_offset_alone_reads_as_silence(library: ctypes.CDLL, offset: float) -> None:
    assert _last_half_second(library, np.full(_RATE * 6, offset)) < -90


@pytest.mark.parametrize("hz", [41.2, 82.4, 1000.0])
@pytest.mark.parametrize("db", [-48.0, -6.0, 0.0])
def test_a_tone_reads_its_own_peak(library: ctypes.CDLL, hz: float, db: float) -> None:
    time = np.arange(_RATE * 6) / _RATE
    tone = 10 ** (db / 20) * np.sin(2 * np.pi * hz * time)
    assert _last_half_second(library, tone + _OFFSET) == pytest.approx(db, abs=0.1)

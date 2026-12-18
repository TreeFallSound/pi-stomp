from __future__ import annotations

import subprocess
import sys
import time
from multiprocessing.shared_memory import SharedMemory

import numpy as np
import pytest

from pistomp.compmeter.client import GrMeterClient
from pistomp.compmeter.engine import GrMeter
from pistomp.compmeter.ring import INDEX_MASK, MAX_FRAMES, SLOTS, TapFrame, TapReader, TapWriter


def _sine(frames: int, amp: float, phase: float = 0.0) -> np.ndarray:
    return (amp * np.sin(phase + 2 * np.pi * 220.0 / 48000.0 * np.arange(frames))).astype(np.float32)


def _write(writer: TapWriter, in_block: np.ndarray, out_block: np.ndarray) -> None:
    writer.write(in_block.tobytes(), out_block.tobytes(), len(in_block))


def _ring() -> tuple[TapFrame, TapWriter]:
    frame = TapFrame()
    return frame, TapWriter(frame)


def _floats(samples: bytes) -> np.ndarray:
    return np.frombuffer(samples, dtype=np.float32)


def _db(gain_db: float) -> float:
    return 10.0 ** (gain_db / 20.0)


def test_gr_recovers_output_attenuation():
    frame, writer = _ring()
    meter = GrMeter(frame, makeup_db=0.0)
    s = _sine(256, 0.5)
    _write(writer, s, s * _db(-6.0))
    r = meter.get_reading()
    assert r is not None and r.valid
    assert r.gr_db == pytest.approx(6.0, abs=0.05)
    assert r.in_db - r.out_db == pytest.approx(6.0, abs=0.05)


def test_makeup_is_subtracted_from_gr():
    # Net output gain 0 dB but +6 makeup applied, so the downward compression is 6 dB.
    frame, writer = _ring()
    meter = GrMeter(frame, makeup_db=6.0)
    s = _sine(256, 0.5)
    _write(writer, s, s)
    r = meter.get_reading()
    assert r is not None and r.gr_db == pytest.approx(6.0, abs=0.05)
    meter.set_makeup(0.0)
    _write(writer, s, s)
    r = meter.get_reading()
    assert r is not None and r.gr_db == pytest.approx(0.0, abs=0.05)


def test_silence_is_invalid():
    frame, writer = _ring()
    meter = GrMeter(frame)
    s = _sine(256, 1e-5)
    _write(writer, s, s * _db(-6.0))
    r = meter.get_reading()
    assert r is not None
    assert not r.valid
    assert r.gr_db == 0.0


def test_nothing_published_reads_none_then_stale_reading_persists():
    frame, writer = _ring()
    meter = GrMeter(frame)
    assert meter.get_reading() is None
    s = _sine(256, 0.5)
    _write(writer, s, s * _db(-3.0))
    first = meter.get_reading()
    assert first is not None
    assert meter.get_reading() is first


def test_gr_max_keeps_a_transient_between_reads():
    frame, writer = _ring()
    meter = GrMeter(frame)
    s = _sine(256, 0.5)
    _write(writer, s, s * _db(-12.0))
    for _ in range(4):
        _write(writer, s, s * _db(-1.0))
    r = meter.get_reading()
    assert r is not None
    assert r.gr_db == pytest.approx(1.0, abs=0.05)
    assert r.gr_max_db == pytest.approx(12.0, abs=0.05)
    _write(writer, s, s * _db(-1.0))
    r = meter.get_reading()
    assert r is not None and r.gr_max_db == pytest.approx(1.0, abs=0.05)


@pytest.mark.parametrize("frames", [64, 128, 256, 1024])
def test_any_period_size_reads_whole_periods(frames: int):
    frame, writer = _ring()
    reader = TapReader(frame)
    for k in range(3 * SLOTS + 1):
        amp = 0.01 * (k % 7 + 1)
        _write(writer, np.full(frames, amp, np.float32), np.full(frames, amp / 2, np.float32))
        periods = reader.read_new()
        assert len(periods) == 1
        in_block, out_block = (_floats(b) for b in periods[0])
        assert len(in_block) == frames
        assert np.all(in_block == np.float32(amp))
        assert np.all(out_block == np.float32(amp / 2))


def test_period_size_change_mid_stream():
    frame, writer = _ring()
    reader = TapReader(frame)
    _write(writer, np.ones(128, np.float32), np.ones(128, np.float32))
    reader.read_new()
    _write(writer, np.ones(256, np.float32), np.ones(256, np.float32))
    _write(writer, np.ones(128, np.float32), np.ones(128, np.float32))
    assert [len(_floats(i)) for i, _ in reader.read_new()] == [256, 128]


def test_overflow_between_reads_keeps_newest_slots_minus_one():
    frame, writer = _ring()
    reader = TapReader(frame)
    _write(writer, np.zeros(128, np.float32), np.zeros(128, np.float32))
    reader.read_new()
    for k in range(1, 41):
        _write(writer, np.full(128, k, np.float32), np.zeros(128, np.float32))
    periods = reader.read_new()
    assert [int(_floats(i)[0]) for i, _ in periods] == list(range(41 - (SLOTS - 1), 41))


def test_write_index_wraps():
    frame, writer = _ring()
    frame.write_index = INDEX_MASK - 3
    reader = TapReader(frame)
    _write(writer, np.full(128, 1, np.float32), np.zeros(128, np.float32))
    reader.read_new()
    for k in range(2, 9):
        _write(writer, np.full(128, k, np.float32), np.zeros(128, np.float32))
    assert frame.write_index < 8
    assert [int(_floats(i)[0]) for i, _ in reader.read_new()] == list(range(2, 9))


class _LappedFrame(TapFrame):
    """A reader's view that sees the writer ``lap`` periods on when re-checking after its copy."""

    lap = 0
    looks = 0

    @property
    def write_index(self) -> int:  # pyright: ignore[reportIncompatibleVariableOverride]
        self.looks += 1  # 1: TapReader init, 2: read_new, 3: read_new's re-check
        index = TapFrame.write_index.__get__(self)
        return index + self.lap if self.looks == 3 else index


def test_slots_the_writer_reached_during_the_copy_are_dropped():
    frame, writer = _ring()
    view = _LappedFrame.from_buffer(frame)
    reader = TapReader(view)
    for k in range(3):
        _write(writer, np.full(128, k, np.float32), np.zeros(128, np.float32))
    view.lap = SLOTS - 2
    assert [int(_floats(i)[0]) for i, _ in reader.read_new()] == [2]


def test_oversized_period_is_clamped():
    frame, writer = _ring()
    reader = TapReader(frame)
    big = np.arange(MAX_FRAMES + 100, dtype=np.float32)
    _write(writer, big, big)
    ((in_samples, _out),) = reader.read_new()
    in_block = _floats(in_samples)
    assert len(in_block) == MAX_FRAMES
    assert in_block[-1] == MAX_FRAMES - 1


def test_tap_process_does_not_import_numpy():
    code = "import sys, pistomp.compmeter.__main__; print('numpy' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False"


def test_subprocess_tap_end_to_end():
    client = GrMeterClient()
    client.start("unused:in", "unused:out", 0.0, source_spec="tone:-6.0")
    shm = client._shm  # pyright: ignore[reportPrivateUsage]
    proc = client._proc  # pyright: ignore[reportPrivateUsage]
    assert shm is not None and proc is not None
    name = shm.name
    try:
        reading = None
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            reading = client.get_reading()
            if reading is not None and reading.valid:
                break
            time.sleep(0.02)
        assert reading is not None and reading.valid
        assert reading.gr_db == pytest.approx(6.0, abs=0.1)
    finally:
        client.stop()
    assert proc.returncode == 0
    with pytest.raises(FileNotFoundError):
        SharedMemory(name=name, create=False)

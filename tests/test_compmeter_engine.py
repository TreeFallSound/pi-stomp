from __future__ import annotations

import pytest

from pistomp.compmeter.engine import GrMeter
from pistomp.native.pair_ring import INDEX_MASK, SLOTS, PairFrame


def _db(gain_db: float) -> float:
    return 10.0 ** (gain_db / 20.0)


def _push(frame: PairFrame, in_db: float, out_db: float) -> None:
    slot = frame.pairs[frame.write_index % SLOTS]
    slot[0], slot[1] = _db(in_db), _db(out_db)
    frame.write_index = (frame.write_index + 1) & INDEX_MASK


def test_gr_recovers_output_attenuation():
    frame = PairFrame()
    meter = GrMeter(frame, makeup_db=0.0)
    _push(frame, -9.0, -15.0)
    r = meter.get_reading()
    assert r is not None and r.valid
    assert (r.in_db, r.out_db, r.gr_db) == pytest.approx((-9.0, -15.0, 6.0), abs=0.001)


def test_makeup_is_subtracted_from_gr():
    # Net output gain 0 dB but +6 makeup applied, so the downward compression is 6 dB.
    frame = PairFrame()
    meter = GrMeter(frame, makeup_db=6.0)
    _push(frame, -9.0, -9.0)
    r = meter.get_reading()
    assert r is not None and r.gr_db == pytest.approx(6.0, abs=0.001)
    meter.set_makeup(0.0)
    _push(frame, -9.0, -9.0)
    r = meter.get_reading()
    assert r is not None and r.gr_db == pytest.approx(0.0, abs=0.001)


def test_silence_is_invalid():
    frame = PairFrame()
    meter = GrMeter(frame)
    _push(frame, -100.0, -106.0)
    r = meter.get_reading()
    assert r is not None
    assert not r.valid
    assert r.gr_db == 0.0


def test_nothing_published_reads_none_then_stale_reading_persists():
    frame = PairFrame()
    meter = GrMeter(frame)
    assert meter.get_reading() is None
    _push(frame, -9.0, -12.0)
    first = meter.get_reading()
    assert first is not None
    assert meter.get_reading() is first


def test_gr_max_keeps_a_transient_between_reads():
    frame = PairFrame()
    meter = GrMeter(frame)
    _push(frame, -9.0, -21.0)
    for _ in range(4):
        _push(frame, -9.0, -10.0)
    r = meter.get_reading()
    assert r is not None
    assert (r.gr_db, r.gr_max_db) == pytest.approx((1.0, 12.0), abs=0.001)
    _push(frame, -9.0, -10.0)
    r = meter.get_reading()
    assert r is not None and r.gr_max_db == pytest.approx(1.0, abs=0.001)

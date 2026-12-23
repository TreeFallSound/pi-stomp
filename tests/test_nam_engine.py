"""NAM capture without JACK: the engine against a scripted recorder, and the recorder's audio code."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

import pistomp.nam.engine as engine_module
from pistomp.audiocard import Audiocard
from pistomp.nam import recovery, routing
from pistomp.nam.capture_session import SAMPLE_RATE, CaptureSession
from pistomp.nam.client import Exit, Reading
from pistomp.nam.engine import NamCaptureEngine, State, Status
from pistomp.nam.levels import IN2_MAX_DB, IN2_MIN_DB, in2_gain_for


class _Card(Audiocard):
    def __init__(self) -> None:
        self.CAPTURE_VOLUME = "Aux"
        self.MASTER = "Headphone"
        self.volumes = {"Aux": (-3.0, -3.0), "Headphone": (-2.0, -2.0)}
        self.stored = False

    def flush_store(self) -> None:
        pass

    def get_channel_volumes(self, param_name: str) -> tuple[float, float] | None:
        return self.volumes[param_name]

    def set_channel_volumes(self, param_name: str, left: float, right: float, store: bool = True) -> bool:
        self.volumes[param_name] = (left, right)
        self.stored = self.stored or store
        return True


class _Rig:
    """A pedal whose output peaks at `peak_dbfs` with In2 at its lowest gain."""

    def __init__(self, tmp_path: Path) -> None:
        self.card = _Card()
        self.peak_dbfs = -10.0
        self.exits: list[Exit] = []  # one per run; DONE once used up
        self.endless = False
        self.gains: list[float] = []
        self.connections: set[tuple[str, str]] = set()
        self.dir = tmp_path

    def client(self) -> _Client:
        return _Client(self)


class _Client:
    def __init__(self, rig: _Rig) -> None:
        self._rig = rig
        self._exit = Exit.DONE
        self._out = ""

    def play(self, _wav: str, *, out: str = "", **_kwargs: object) -> None:
        self._rig.gains.append(self._rig.card.volumes["Aux"][1])
        self._exit = self._rig.exits.pop(0) if self._rig.exits else Exit.DONE
        self._out = out

    def listen(self) -> None:
        self._rig.endless = True

    def poll(self) -> int | None:
        if self._rig.endless:
            return None
        if self._out and self._exit is Exit.DONE:
            Path(self._out).write_bytes(b"wav")
        return int(self._exit)

    def reading(self) -> Reading:
        level = 10 ** ((self._rig.peak_dbfs + self._rig.card.volumes["Aux"][1] - IN2_MIN_DB) / 20)
        return Reading(in1=0.1, in2=level, in2_max=level, noise=10 ** (-70 / 20), seconds=72.0)

    def stop(self) -> None:
        pass


def _until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 3.0
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.005)


@pytest.fixture
def rig(tmp_path, monkeypatch):
    rig = _Rig(tmp_path)
    board = [("mod-monitor:out_2", routing.OUT2)]
    monkeypatch.setattr(engine_module, "NamClient", rig.client)
    monkeypatch.setattr(routing, "to_isolate", lambda: board)
    monkeypatch.setattr(routing, "isolate", lambda _: None)
    monkeypatch.setattr(recovery, "NOTE", tmp_path.parent / f"{tmp_path.name}-note.json")
    monkeypatch.setattr(routing, "restore", lambda saved: rig.connections.update(saved))
    monkeypatch.setattr(routing, "connect", lambda *pair: rig.connections.add(pair))
    monkeypatch.setattr(routing, "disconnect", lambda *pair: rig.connections.discard(pair))
    return rig


@pytest.fixture
def engine(rig):
    engine = NamCaptureEngine(rig.dir, rig.card, out2_db=-5.0)
    engine.open()
    yield engine
    rig.endless = False
    engine.close()
    engine._worker.join(timeout=3.0)


def _finished(engine: NamCaptureEngine, state: State) -> Status:
    _until(lambda: engine.status().state is state)
    return engine.status()


def _set_levels(engine: NamCaptureEngine) -> Status:
    engine.set_levels()
    _until(lambda: engine.status().levels_set)
    return engine.status()


@pytest.mark.parametrize(
    "peak, gain", [(-3.0, IN2_MIN_DB), (-4.2, IN2_MIN_DB), (-5.6, IN2_MIN_DB), (-5.8, -3.0), (-60.0, IN2_MAX_DB)]
)
def test_in2_gain_never_overshoots_the_target(peak, gain):
    assert in2_gain_for(peak) == gain


class TestSetLevels:
    def test_raises_a_quiet_pedal(self, rig, engine):
        status = _set_levels(engine)
        assert rig.gains == [IN2_MIN_DB, 0.0]
        assert status.in2_db == pytest.approx(-5.5 + 0.2)

    def test_a_loud_pedal_needs_one_pass(self, rig, engine):
        rig.peak_dbfs = -3.5
        _set_levels(engine)
        assert rig.gains == [IN2_MIN_DB]

    def test_only_right_channels_move_and_nothing_is_stored(self, rig, engine):
        _set_levels(engine)
        assert rig.card.volumes == {"Aux": (-3.0, 0.0), "Headphone": (-2.0, -5.0)}
        assert not rig.card.stored

    def test_clipping_on_the_check_backs_off(self, rig, engine):
        rig.exits = [Exit.DONE, Exit.CLIPPED]
        _set_levels(engine)
        assert rig.gains == [IN2_MIN_DB, 0.0, -3.0]

    def test_backing_off_all_the_way_keeps_the_first_measurement(self, rig, engine):
        rig.exits = [Exit.DONE, Exit.CLIPPED, Exit.CLIPPED]
        status = _set_levels(engine)
        assert rig.card.volumes["Aux"][1] == IN2_MIN_DB
        assert status.in2_db == pytest.approx(-10.0 + 0.2)

    @pytest.mark.parametrize(
        "code, state",
        [(Exit.CLIPPED, State.TOO_LOUD), (Exit.SILENCE, State.NO_SIGNAL), (Exit.ERROR, State.FAILED)],
    )
    def test_failures(self, rig, engine, code, state):
        rig.exits = [code]
        engine.set_levels()
        assert not _finished(engine, state).levels_set

    def test_changing_out2_clears_the_levels(self, rig, engine):
        _set_levels(engine)
        engine.set_out2(-8.0)
        assert engine.status() == Status()
        _until(lambda: rig.card.volumes["Headphone"] == (-2.0, -8.0))


class TestRecord:
    def test_saves_and_reports(self, rig, engine):
        _set_levels(engine)
        engine.record("amp")
        status = _finished(engine, State.SAVED)
        assert status.path == rig.dir / "amp.wav"
        assert (rig.dir / "amp.wav").exists()
        assert status.peak_dbfs == pytest.approx(-5.5)
        assert status.noise_dbfs == pytest.approx(-70.0)
        engine.record("amp")
        _until(lambda: (rig.dir / "amp-2.wav").exists())

    def test_cancel_is_immediate_and_saves_nothing(self, rig, engine):
        _set_levels(engine)
        rig.endless = True
        engine.record("amp")
        _until(lambda: len(rig.gains) == 3)
        engine.cancel()
        assert engine.status().state is State.READY
        assert engine.status().levels_set
        rig.endless = False
        time.sleep(0.15)
        assert engine.status().state is State.READY
        assert list(rig.dir.iterdir()) == []

    def test_cancel_deletes_a_take_that_had_just_finished(self, rig, engine, monkeypatch):
        poll = _Client.poll

        def finish_then_cancel(client: _Client) -> int | None:
            code = poll(client)
            engine.cancel()
            return code

        monkeypatch.setattr(_Client, "poll", finish_then_cancel)
        engine.record("amp")
        _until(lambda: len(rig.gains) == 1)
        engine.close()
        engine._worker.join(timeout=3.0)
        assert list(rig.dir.iterdir()) == []

    def test_clipping_says_when_and_wants_new_levels(self, rig, engine):
        _set_levels(engine)
        rig.exits = [Exit.CLIPPED]
        engine.record("amp")
        status = _finished(engine, State.CLIPPED)
        assert status.clipped_at == 72.0 and not status.levels_set


    def test_a_dropout_keeps_the_levels_but_not_the_take(self, rig, engine):
        ready = _set_levels(engine)
        rig.exits = [Exit.DROPPED_OUT]
        engine.record("amp")
        _finished(engine, State.DROPPED_OUT)
        engine.cancel()
        assert engine.status() == ready
        assert list(rig.dir.iterdir()) == []


class TestListen:
    def test_routes_the_guitar_through_the_pedal_until_done(self, rig, engine):
        path = {(routing.IN1, routing.OUT2), (routing.IN2, routing.OUT1)}
        engine.listen()
        _until(lambda: engine.status().in2_db is not None)
        assert rig.connections == path
        engine.set_out2(-9.0)
        _until(lambda: rig.card.volumes["Headphone"][1] == -9.0)
        engine.cancel()
        _until(lambda: not rig.connections & path)
        assert engine.status() == Status()

    def test_keeps_the_levels(self, rig, engine):
        ready = _set_levels(engine)
        engine.listen()
        _until(lambda: engine.status().in2_db is not None)
        engine.cancel()
        assert engine.status() == ready

    @pytest.mark.parametrize("spoil", ["out2", "clip"])
    def test_drops_levels_that_no_longer_hold(self, rig, engine, spoil):
        _set_levels(engine)
        engine.listen()
        if spoil == "out2":
            engine.set_out2(-9.0)
        else:
            rig.peak_dbfs = 0.0
            _until(lambda: engine.status().in2_clipped)
        engine.cancel()
        assert engine.status() == Status()

    def test_reports_clipping(self, rig, engine):
        rig.peak_dbfs = 0.0
        engine.listen()
        _until(lambda: engine.status().in2_clipped)
        assert not engine.status().in1_clipped


def test_closing_puts_everything_back(rig, engine):
    _set_levels(engine)
    rig.endless = True
    engine.record("amp")
    engine.close()
    engine._worker.join(timeout=3.0)
    assert rig.card.volumes == {"Aux": (-3.0, -3.0), "Headphone": (-2.0, -2.0)}
    assert rig.connections == {("mod-monitor:out_2", routing.OUT2)}
    assert not recovery.NOTE.exists()


def test_a_crash_with_the_page_open_is_put_right_at_the_next_start(rig, engine):
    _set_levels(engine)
    assert recovery.NOTE.exists()
    after_crash = _Card()
    after_crash.volumes = dict(rig.card.volumes)
    recovery.recover(after_crash)
    assert after_crash.volumes == {"Aux": (-3.0, -3.0), "Headphone": (-2.0, -2.0)}
    assert not after_crash.stored
    assert rig.connections == {("mod-monitor:out_2", routing.OUT2)}
    assert not recovery.NOTE.exists()


@pytest.mark.parametrize("note", [None, "", "[]", '{"levels": {"Master; reboot": [0, 0]}, "connections": []}'])
def test_recovery_does_nothing_without_a_good_note(rig, note):
    if note is not None:
        recovery.NOTE.write_text(note)
    recovery.recover(rig.card)
    assert rig.card.volumes == _Card().volumes
    assert rig.connections == set()
    assert not recovery.NOTE.exists()


# ── the recorder ─────────────────────────────────────────────────────────────

_FRAMES = 64
_DELAY = 192


def _record(samples: np.ndarray, gain: float, *, clip_dbfs: float = -0.2) -> CaptureSession:
    """Run a session through a loopback of `gain` that takes _DELAY frames."""
    session = CaptureSession(samples, clip_dbfs=clip_dbfs, silence_db=-15.0)
    session._capture = np.zeros(len(samples), dtype=np.float32)
    line = np.zeros(_DELAY, dtype=np.float32)
    silence = np.zeros(_FRAMES, dtype=np.float32)
    while not session.wait(0) and not session.silence_detected and not session.clip_detected:
        in2, out = line[:_FRAMES].copy(), np.zeros(_FRAMES, dtype=np.float32)
        session._measure(silence, in2)
        session._play(out, in2)
        line = np.concatenate([line[_FRAMES:], out * np.float32(gain)])
    return session


def _tone(seconds: float) -> np.ndarray:
    return (0.5 * np.sin(np.arange(int(seconds * SAMPLE_RATE)) * 0.1)).astype(np.float32)


def test_records_what_comes_back():
    tone = _tone(1.0)
    session = _record(tone, 0.5)
    assert session._capture is not None
    np.testing.assert_allclose(session._capture[_DELAY:], tone[:-_DELAY] * 0.5, atol=1e-6)
    assert session.in2_max == pytest.approx(0.25, abs=1e-3)


def test_silence_stops_the_recording_after_two_seconds():
    session = _record(_tone(5.0), 0.1)
    assert session.silence_detected
    assert session.seconds == pytest.approx(2.0, abs=0.05)


def test_clipping_stops_the_recording():
    session = _record(_tone(1.0), 1.0, clip_dbfs=-7.0)
    assert session.clip_detected and not session.wait(0)


def test_waits_a_second_before_playing():
    session = CaptureSession(_tone(1.0))
    cycles = 0
    while session._settle(256):
        cycles += 1
    assert cycles * 256 >= SAMPLE_RATE
    assert not CaptureSession(None)._settle(256)


@pytest.mark.parametrize(
    "cycles, dropped",
    [
        ([(1000, 5), (1064, 60), (1128, 5)], False),
        ([(2**32 - 64, 5), (0, 5)], False),
        ([(1000, 5), (1128, 5)], True),
        ([(1000, 64)], True),
    ],
)
def test_dropouts_are_missed_or_late_cycles(cycles, dropped):
    session = CaptureSession(_tone(1.0))
    for start, elapsed in cycles:
        session._check_cycle(start, elapsed, _FRAMES)
    assert session.dropped_out is dropped


def test_noise_ignores_the_offset_and_everything_outside_the_quiet_stretch():
    session = CaptureSession(np.zeros(0, dtype=np.float32))
    session._capture = np.ones(11 * SAMPLE_RATE, dtype=np.float32)
    quiet = session._capture[8 * SAMPLE_RATE : int(10.4 * SAMPLE_RATE)]
    quiet[::2], quiet[1::2] = 0.004, 0.002
    assert session.noise_rms() == pytest.approx(0.001, rel=1e-3)

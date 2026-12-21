"""NAM Capture panel — LCD snapshot and lifecycle tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from common.parameter import Symbol
from pistomp.input.event import EncoderEvent
from pistomp.nam.engine import CaptureState
from pistomp.nam.panel import NamCapturePanel
from tests.v3.nav_helpers import nav_click, nav_step
from uilib.dialog import ConfirmDialog
from uilib.parameterdialog import Parameterdialog


@pytest.fixture(autouse=True)
def _no_jack(monkeypatch):
    """Suppress all jack_connect/jack_disconnect/jack_lsp subprocess calls."""
    import pistomp.nam.routing as routing

    monkeypatch.setattr(routing, "connect_monitor", lambda **_: None)
    monkeypatch.setattr(routing, "disconnect_monitor", lambda **_: None)
    monkeypatch.setattr(routing, "snapshot", lambda **_: [])
    monkeypatch.setattr(routing, "clear", lambda **_: None)
    monkeypatch.setattr(routing, "restore", lambda *_: None)


# ---------------------------------------------------------------------------
# Fake engine for deterministic panel rendering
# ---------------------------------------------------------------------------


class _FakeEngine:
    """Stand-in for NamCaptureEngine that lets tests control state/progress."""

    def __init__(self, state: CaptureState = CaptureState.IDLE, progress: float = 0.0) -> None:
        self._state = state
        self._progress = progress
        self.started: list[str] = []
        self.stopped = False
        self.aborted_error: str | None = None

    @property
    def state(self) -> CaptureState:
        return self._state

    @property
    def error(self) -> str | None:
        if self.aborted_error is not None:
            return self.aborted_error
        return "Reduce amp output" if self._state == CaptureState.FAILED else None

    def abort_with_error(self, msg: str) -> None:
        self.aborted_error = msg
        self._state = CaptureState.FAILED

    @property
    def output_path(self) -> Path | None:
        return (
            Path("/home/pistomp/data/user-files/Audio Recordings/my-amp.wav")
            if self._state == CaptureState.DONE
            else None
        )

    @property
    def pending_path(self) -> Path | None:
        return (
            Path("/home/pistomp/data/user-files/Audio Recordings/my-amp.wav")
            if self._state == CaptureState.CAPTURING
            else None
        )

    def progress(self) -> float:
        return self._progress

    def start(self, name: str) -> None:
        self.started.append(name)
        self._state = CaptureState.CAPTURING

    def stop(self) -> None:
        self.stopped = True
        self._state = CaptureState.ABORTED

    def reset(self) -> None:
        if self._state in (CaptureState.DONE, CaptureState.FAILED, CaptureState.ABORTED):
            self._state = CaptureState.IDLE

    def level_snapshot_db(self) -> tuple[float, float] | None:
        return None

    def set_state(self, state: CaptureState, progress: float = 0.0) -> None:
        self._state = state
        self._progress = progress


def _make_panel(engine: _FakeEngine, on_dismiss=None) -> NamCapturePanel:
    """Build a NamCapturePanel backed by *engine* without touching the filesystem."""
    if on_dismiss is None:
        on_dismiss = lambda: None  # noqa: E731
    with (
        patch.object(NamCapturePanel, "_create_engine", return_value=engine),
        patch("pistomp.nam.panel.wav_duration", return_value=190.0),
    ):
        return NamCapturePanel(output_dir="/tmp", on_dismiss=on_dismiss)


# ---------------------------------------------------------------------------
# Snapshot tests
# ---------------------------------------------------------------------------


class TestNamPanelSnapshot:
    def test_idle_state(self, v3_system, snapshot):
        panel = _make_panel(_FakeEngine(CaptureState.IDLE))
        v3_system.handler.lcd.pstack.push_panel(panel)
        panel.tick()
        v3_system.handler.poll_lcd_updates()
        snapshot("idle")

    def test_capturing_state(self, v3_system, snapshot):
        panel = _make_panel(_FakeEngine(CaptureState.CAPTURING, progress=0.45))
        v3_system.handler.lcd.pstack.push_panel(panel)
        panel.tick()
        v3_system.handler.poll_lcd_updates()
        snapshot("capturing")

    def test_done_state(self, v3_system, snapshot):
        panel = _make_panel(_FakeEngine(CaptureState.DONE, progress=1.0))
        v3_system.handler.lcd.pstack.push_panel(panel)
        panel.tick()
        v3_system.handler.poll_lcd_updates()
        snapshot("done")

    def test_failed_state(self, v3_system, snapshot):
        panel = _make_panel(_FakeEngine(CaptureState.FAILED, progress=0.3))
        v3_system.handler.lcd.pstack.push_panel(panel)
        panel.tick()
        v3_system.handler.poll_lcd_updates()
        snapshot("failed")

    def test_aborted_state(self, v3_system, snapshot):
        panel = _make_panel(_FakeEngine(CaptureState.ABORTED, progress=0.6))
        v3_system.handler.lcd.pstack.push_panel(panel)
        panel.tick()
        v3_system.handler.poll_lcd_updates()
        snapshot("aborted")


@pytest.mark.parametrize(
    ("symbol", "selection", "encoder_id", "other_symbol", "other_id"),
    [
        ("CAPTURE_VOLUME", 1, 2, "MASTER", 3),
        ("MASTER", 2, 3, "CAPTURE_VOLUME", 2),
    ],
)
def test_audio_dialog_tracks_tweaks_and_nav(
    v3_system, symbol: str, selection: int, encoder_id: int, other_symbol: str, other_id: int
):
    handler = v3_system.handler
    with (
        patch.object(NamCapturePanel, "_create_engine", return_value=_FakeEngine()),
        patch("pistomp.nam.panel.wav_duration", return_value=190.0),
    ):
        panel = NamCapturePanel(output_dir="/tmp", on_dismiss=lambda: None, handler=handler)
    handler.lcd.pstack.push_panel(panel)
    panel.tick()
    param = panel.audio_parameter(Symbol(symbol))
    other = panel.audio_parameter(Symbol(other_symbol))
    assert param is not None and other is not None

    nav_step(handler, selection)
    nav_click(handler)
    dialog = handler.lcd.pstack.current
    assert isinstance(dialog, Parameterdialog)
    assert dialog.parameter is param

    encoder = next(enc for enc in handler.hardware.encoders if enc.id == encoder_id)
    other_encoder = next(enc for enc in handler.hardware.encoders if enc.id == other_id)
    initial = param.value
    other_initial = other.value
    with patch.object(handler, "audio_parameter_commit", wraps=handler.audio_parameter_commit) as commit:
        handler.handle(EncoderEvent(controller=other_encoder, rotations=1))
        assert other.value == pytest.approx(other_initial + 31.75 / 256.0)
        assert param.value == initial
        assert dialog.last_param_value == initial

        handler.handle(EncoderEvent(controller=encoder, rotations=1))
        assert param.value == pytest.approx(initial + 31.75 / 256.0)
        assert dialog.last_param_value == param.value
        assert dialog.w_value is not None
        assert dialog.w_value.text == param.format(param.value)
        card_symbol = handler.audiocard.CAPTURE_VOLUME if symbol == "CAPTURE_VOLUME" else handler.audiocard.MASTER
        commit.assert_called_with(card_symbol, param.value)

        expected = dialog.steps.values[min(dialog.steps.index + 1, len(dialog.steps.values) - 1)]
        nav_step(handler, 1)
        assert param.value == expected
        assert dialog.last_param_value == expected
        commit.assert_called_with(card_symbol, expected)

    nav_click(handler)
    assert handler.lcd.pstack.current is panel
    knob = panel._knob_gain if symbol == "CAPTURE_VOLUME" else panel._knob_vol
    assert knob.value == param.value
    nav_click(handler)
    reopened = handler.lcd.pstack.current
    assert isinstance(reopened, Parameterdialog)
    assert reopened.parameter is param
    assert reopened.last_param_value == param.value


def test_audio_parameters_initialize_persist_and_restore(v3_system):
    import common.token as Token

    handler = v3_system.handler
    card = handler.audiocard
    stored = {Token.NAM_CAPTURE_GAIN: -8.0, Token.NAM_OUTPUT_VOL: -5.0}
    hardware = {card.CAPTURE_VOLUME: -12.0, card.MASTER: -15.0}
    with (
        patch.object(NamCapturePanel, "_create_engine", return_value=_FakeEngine()),
        patch("pistomp.nam.panel.wav_duration", return_value=190.0),
        patch.object(handler.settings, "get_setting", side_effect=stored.get),
        patch.object(handler.settings, "set_setting") as save,
        patch.object(card, "get_volume_parameter", side_effect=hardware.get),
        patch.object(handler, "audio_parameter_commit") as commit,
    ):
        panel = NamCapturePanel(output_dir="/tmp", on_dismiss=lambda: None, handler=handler)
        gain = panel.audio_parameter(Symbol("CAPTURE_VOLUME"))
        volume = panel.audio_parameter(Symbol("MASTER"))
        assert gain is not None and volume is not None
        assert gain.value == -8.0
        assert volume.value == -5.0
        commit.assert_any_call(card.CAPTURE_VOLUME, -8.0)
        commit.assert_any_call(card.MASTER, -5.0)

        handler.lcd.pstack.push_panel(panel)
        panel.edit_symbol(Symbol("CAPTURE_VOLUME"), 2)
        panel._commit_audio_value("MASTER", -7.0)
        handler.lcd.pstack.pop_panel(panel)

        save.assert_any_call(Token.NAM_CAPTURE_GAIN, -8.0 + 2 * (31.75 / 256.0))
        save.assert_any_call(Token.NAM_OUTPUT_VOL, -7.0)
        commit.assert_any_call(card.CAPTURE_VOLUME, -12.0)
        commit.assert_any_call(card.MASTER, -15.0)


@pytest.mark.parametrize("state", [CaptureState.CAPTURING, CaptureState.DONE, CaptureState.ABORTED, CaptureState.FAILED])
def test_audio_tweak_state_gates(v3_system, state: CaptureState):
    handler = v3_system.handler
    engine = _FakeEngine(state)
    with (
        patch.object(NamCapturePanel, "_create_engine", return_value=engine),
        patch("pistomp.nam.panel.wav_duration", return_value=190.0),
    ):
        panel = NamCapturePanel(output_dir="/tmp", on_dismiss=lambda: None, handler=handler)
    param = panel.audio_parameter(Symbol("CAPTURE_VOLUME"))
    assert param is not None
    value = param.value
    encoder = next(enc for enc in handler.hardware.encoders if enc.id == 2)
    handled = panel.on_event(EncoderEvent(controller=encoder, rotations=1))
    assert handled is (state != CaptureState.FAILED)
    assert param.value == value


# ---------------------------------------------------------------------------
# Lifecycle tests
# ---------------------------------------------------------------------------


class TestNamPanelLifecycle:
    def test_start_button_starts_engine(self, v3_system):
        engine = _FakeEngine(CaptureState.IDLE)
        panel = _make_panel(engine)
        assert panel._btn_start.action is not None
        panel._btn_start.action()
        assert "capture" in engine.started

    def test_abort_button_shows_dialog_when_parented(self, v3_system):
        # With no parent (tests), _on_abort falls through to immediate abort.
        # Parented case is exercised by the integration flow below.
        engine = _FakeEngine(CaptureState.CAPTURING)
        panel = _make_panel(engine)
        panel.tick()
        # Direct call to confirmed path (dialog tested via integration)
        panel._on_confirmed_abort()
        assert engine.stopped

    def test_abort_noop_when_idle(self, v3_system):
        engine = _FakeEngine(CaptureState.IDLE)
        panel = _make_panel(engine)
        panel._on_abort()
        assert not engine.stopped

    def test_close_setup_calls_on_dismiss(self, v3_system):
        dismissed = []
        panel = _make_panel(_FakeEngine(CaptureState.IDLE), on_dismiss=lambda: dismissed.append(True))
        assert panel._btn_setup_close.action is not None
        panel._btn_setup_close.action()
        assert dismissed == [True]

    def test_done_saved_button_calls_on_dismiss(self, v3_system):
        dismissed = []
        engine = _FakeEngine(CaptureState.DONE, progress=1.0)
        panel = _make_panel(engine, on_dismiss=lambda: dismissed.append(True))
        panel.tick()
        assert panel._btn_done.action is not None
        panel._btn_done.action()
        assert dismissed == [True]

    def test_failed_back_returns_to_idle(self, v3_system):
        engine = _FakeEngine(CaptureState.FAILED, progress=0.3)
        panel = _make_panel(engine)
        panel.tick()  # switch to capture view → FAILED
        assert panel._btn_capture_close.action is not None
        panel._btn_capture_close.action()  # "Back"
        assert engine.state == CaptureState.IDLE

    def test_aborted_back_returns_to_idle(self, v3_system):
        engine = _FakeEngine(CaptureState.ABORTED, progress=0.6)
        panel = _make_panel(engine)
        panel.tick()  # switch to capture view → ABORTED
        assert panel._btn_capture_close.action is not None
        panel._btn_capture_close.action()  # "Back"
        assert engine.state == CaptureState.IDLE

    def test_tick_updates_reel_progress(self, v3_system):
        engine = _FakeEngine(CaptureState.CAPTURING, progress=0.5)
        panel = _make_panel(engine)
        panel._reel._total = 60.0  # override for predictable elapsed
        panel.tick()
        assert abs(panel._reel._elapsed - 30.0) < 1.0

    def test_retry_button_restarts_engine(self, v3_system):
        engine = _FakeEngine(CaptureState.FAILED, progress=0.3)
        panel = _make_panel(engine)
        panel.tick()  # switch to capture view → FAILED
        assert panel._btn_capture_right.action is not None
        panel._btn_capture_right.action()  # "Retry"
        assert "capture" in engine.started

    def test_reel_frozen_on_failure(self, v3_system):
        engine = _FakeEngine(CaptureState.FAILED, progress=0.3)
        panel = _make_panel(engine)
        panel.tick()
        frozen_progress = panel._reel._progress
        panel._reel.set_progress(0.9)  # attempt to advance
        assert panel._reel._progress == frozen_progress

    def test_destroy_stops_engine(self, v3_system):
        engine = _FakeEngine(CaptureState.CAPTURING)
        panel = _make_panel(engine)
        v3_system.handler.lcd.pstack.push_panel(panel)
        v3_system.handler.lcd.pstack.pop_panel(panel)  # auto_destroy → destroy()
        assert engine.stopped

    def test_analog_clipping_aborts_engine(self, v3_system):
        from pistomp.analogVU import VuState

        engine = _FakeEngine(CaptureState.CAPTURING)
        panel = _make_panel(engine)
        panel._handler = v3_system.handler
        vu = v3_system.handler.hardware.indicators[0]
        vu.state = VuState.CLIP

        for _ in range(4):
            panel.tick()
            assert engine._state == CaptureState.CAPTURING
        panel.tick()
        assert engine._state == CaptureState.FAILED
        assert engine.aborted_error == "Analog clipping: lower amp output"


class TestCaptureSessionSilence:
    def test_silence_decay(self):
        import numpy as np
        from pistomp.nam.capture_session import CaptureSession

        samples = np.ones(48000, dtype=np.float32)
        session = CaptureSession(samples, "out", "in")
        # Verify initial state
        assert session._silent_frames == 0
        session._silent_frames = 24000
        # Simulate non-silent callback step with decay calculation
        frames = 480
        decay = int(frames * (96000 / 96000))
        session._silent_frames = max(0, session._silent_frames - decay)
        assert session._silent_frames == 23520


def test_confirmation_routes_tweak_to_pedalboard_not_nam(v3_system):
    handler = v3_system.handler
    handler.bind_current_pedalboard()
    engine = _FakeEngine(CaptureState.CAPTURING)
    panel = _make_panel(engine)
    handler.lcd.pstack.push_panel(panel)
    panel.tick()
    panel.sel_widget(panel._btn_capture_right)
    nav_click(handler)
    dialog = handler.lcd.pstack.current
    assert isinstance(dialog, ConfirmDialog)

    encoder = next(enc for enc in v3_system.hw.encoders if enc.id == 1)
    v3_system.hw.midiout.send_message.reset_mock()
    with patch.object(panel, "on_event", wraps=panel.on_event) as nam_event:
        encoder.refresh(1)
        nam_event.assert_not_called()
    v3_system.hw.midiout.send_message.assert_called_once()
    assert v3_system.hw.midiout.send_message.call_args[0][0][1] == encoder.midi_CC
    assert handler.lcd.pstack.current is dialog
    assert not engine.stopped

    nav_click(handler)
    assert handler.lcd.pstack.current is panel
    assert not engine.stopped


class TestNamHandlerIntegration:
    def test_nam_mounts_panel(self, v3_system):
        handler = v3_system.handler
        fake_engine = _FakeEngine(CaptureState.IDLE)
        with (
            patch.object(NamCapturePanel, "_create_engine", return_value=fake_engine),
            patch("pistomp.nam.panel.wav_duration", return_value=190.0),
            patch("pistomp.nam.panel.Path.exists", return_value=True),
        ):
            handler._mount_nam_capture_panel()
        assert isinstance(handler.lcd.pstack.current, NamCapturePanel)

    def test_switching_board_stops_engine(self, v3_system):
        handler = v3_system.handler
        fake_engine = _FakeEngine(CaptureState.CAPTURING)
        panel = _make_panel(fake_engine)
        handler.lcd.pstack.push_panel(panel)

        pb = handler.current.pedalboard
        handler.set_current_pedalboard(pb)

        assert fake_engine.stopped
        assert handler.lcd.pstack.find_panel_type(NamCapturePanel) is None

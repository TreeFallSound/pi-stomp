"""NAM Capture page: its screens, and what each control does."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from common import token as Token
from pistomp.nam.engine import State, Status
from pistomp.nam.panel import NamCapturePanel
from tests.v3.nav_helpers import nav_click, nav_step
from uilib.dialog import MessageDialog
from uilib.parameterdialog import Parameterdialog


class FakeEngine:
    """Records what the page asks for; tests set `current` to what it should show."""

    def __init__(self, status: Status = Status()) -> None:
        self.current = status
        self.calls: list[str] = []
        self.out2: float | None = None

    def status(self) -> Status:
        return self.current

    def open(self) -> None:
        self.calls.append("open")

    def close(self) -> None:
        self.calls.append("close")

    def set_out2(self, db: float) -> None:
        self.out2 = db

    def set_levels(self) -> None:
        self.calls.append("set_levels")

    def listen(self) -> None:
        self.calls.append("listen")

    def record(self, name: str) -> None:
        self.calls.append(f"record {name}")

    def cancel(self) -> None:
        self.calls.append("cancel")


def mount(system, engine: FakeEngine, on_dismiss=lambda: None) -> NamCapturePanel:
    handler = system.handler
    with (
        patch.object(NamCapturePanel, "_create_engine", return_value=engine),
        patch.object(handler.settings, "get_setting", return_value=None),
    ):
        panel = NamCapturePanel("/tmp", on_dismiss, handler)
    handler.lcd.pstack.push_panel(panel)
    engine.calls.clear()
    refresh(system, panel)
    return panel


def refresh(system, panel: NamCapturePanel) -> None:
    panel.tick()
    system.handler.poll_lcd_updates()


@pytest.fixture(autouse=True)
def _sweep(monkeypatch):
    """The sweep isn't in the repo."""
    monkeypatch.setattr("pistomp.nam.panel.wav_duration", lambda _: 190.0)


_SAVED = Status(State.SAVED, path=Path("/x/bass-fuzz.wav"), peak_dbfs=-4.2, noise_dbfs=-65.3)

_SCREENS = {
    "ready": Status(),
    "ready_levels_set": Status(in2_db=-4.0),
    "setting_levels": Status(State.SETTING_LEVELS, in2_db=-14.0),
    "too_loud": Status(State.TOO_LOUD),
    "no_signal": Status(State.NO_SIGNAL),
    "listen": Status(State.LISTENING, in2_db=-9.0),
    "listen_in2_clipped": Status(State.LISTENING, in2_db=0.0, in2_clipped=True),
    "listen_in1_clipped": Status(State.LISTENING, in2_db=-9.0, in1_clipped=True),
    "recording": Status(State.RECORDING),
    "saved": _SAVED,
    "clipped": Status(State.CLIPPED, clipped_at=72.0),
    "dropped_out": Status(State.DROPPED_OUT),
    "failed": Status(State.FAILED),
}


@pytest.mark.parametrize("name", _SCREENS)
def test_screen(v3_system, snapshot, name):
    mount(v3_system, FakeEngine(_SCREENS[name]))
    snapshot(name)


def test_going_round_the_screens_leaves_nothing_behind(v3_system, snapshot):
    engine = FakeEngine()
    panel = mount(v3_system, engine)
    snapshot("ready")
    for status in _SCREENS.values():
        engine.current = status
        refresh(v3_system, panel)
    engine.current = Status()
    refresh(v3_system, panel)
    snapshot("ready")


@pytest.mark.parametrize(
    "screen, main, other",
    [
        ("ready", "set_levels", "listen"),
        ("ready_levels_set", "record capture", "listen"),
        ("setting_levels", "cancel", None),
        ("too_loud", "set_levels", "cancel"),
        ("no_signal", "set_levels", "cancel"),
        ("listen", "cancel", None),
        ("recording", "cancel", None),
        ("saved", None, "record capture"),
        ("clipped", "set_levels", "cancel"),
        ("dropped_out", "record capture", "cancel"),
        ("failed", "set_levels", "cancel"),
    ],
)
def test_buttons(v3_system, screen, main, other):
    dismissed: list[bool] = []
    engine = FakeEngine(_SCREENS[screen])
    mount(v3_system, engine, on_dismiss=lambda: dismissed.append(True))
    nav_click(v3_system.handler)
    assert engine.calls == ([main] if main else [])
    assert dismissed == ([] if main else [True])
    if other is not None:
        engine.calls.clear()
        nav_step(v3_system.handler, -1)
        nav_click(v3_system.handler)
        assert engine.calls == [other]


def test_nothing_reaches_the_lcd_while_recording(v3_system, fake_lcd):
    handler = v3_system.handler
    engine = FakeEngine(_SCREENS["recording"])
    panel = mount(v3_system, engine)
    drawn = len(fake_lcd.frames)
    tweak = next(e for e in handler.hardware.encoders if e.id == 3)
    for i in range(200):
        nav_step(handler, 1 if i % 2 else -1)
        nav_click(handler, long=True)
        _turn(handler, tweak, 1)
        refresh(v3_system, panel)
    assert len(fake_lcd.frames) == drawn
    assert engine.calls == [] and engine.out2 is None


def _turn(handler, encoder, rotations: int) -> None:
    from pistomp.input.event import EncoderEvent

    handler.handle(EncoderEvent(controller=encoder, rotations=rotations))


def test_tweak_3_drives_out2_and_tweak_2_nothing(v3_system):
    handler = v3_system.handler
    engine = FakeEngine()
    mount(v3_system, engine)
    encoders = {e.id: e for e in handler.hardware.encoders}
    with patch.object(handler, "audio_parameter_commit") as commit:
        _turn(handler, encoders[2], 5)
        assert engine.out2 is None
        _turn(handler, encoders[3], -8)
        commit.assert_not_called()
    assert engine.out2 == pytest.approx(-5.0 - 8 * 31.75 / 256)
    _turn(handler, encoders[3], 1000)
    assert engine.out2 == 0.0


def test_out2_dialog_follows_tweak_3(v3_system):
    handler = v3_system.handler
    engine = FakeEngine()
    panel = mount(v3_system, engine)
    panel.sel_widget(panel._dial)
    nav_click(handler)
    dialog = handler.lcd.pstack.current
    assert isinstance(dialog, Parameterdialog)

    tweak_3 = next(e for e in handler.hardware.encoders if e.id == 3)
    _turn(handler, tweak_3, -8)
    turned = engine.out2
    assert turned == pytest.approx(-5.0 - 8 * 31.75 / 256)
    assert dialog.last_param_value == turned

    nav_step(handler, 1)
    assert engine.out2 is not None and turned is not None
    assert 0 < engine.out2 - turned < 0.5


def test_turning_out2_keeps_the_selection(v3_system):
    engine = FakeEngine(_SCREENS["ready_levels_set"])
    panel = mount(v3_system, engine)
    nav_step(v3_system.handler, 2)  # wraps past Name to the dial
    assert panel.sel_ref is panel._dial
    engine.current = Status()
    refresh(v3_system, panel)
    assert panel.sel_ref is panel._dial


def test_out2_is_remembered(v3_system):
    handler = v3_system.handler
    panel = mount(v3_system, FakeEngine())
    panel._set_out2(-7.5)
    with patch.object(handler.settings, "set_setting") as set_setting:
        handler.lcd.pstack.pop_panel(panel)
    set_setting.assert_called_once_with(Token.NAM_OUTPUT_VOL, -7.5)


@pytest.mark.parametrize("screen", ["ready", "recording"])
def test_changing_board_closes_the_page_and_says_so(v3_system, snapshot, screen):
    handler = v3_system.handler
    engine = FakeEngine(_SCREENS[screen])
    mount(v3_system, engine)
    handler.set_current_pedalboard(handler.current.pedalboard)
    handler.poll_lcd_updates()
    assert engine.calls == ["close"]
    assert handler.lcd.pstack.find_panel_type(NamCapturePanel) is None
    assert isinstance(handler.lcd.pstack.current, MessageDialog)
    snapshot(f"closed_while_{screen}")
    nav_click(handler)
    assert not isinstance(handler.lcd.pstack.current, MessageDialog)


def test_opens_from_the_menu(v3_system):
    handler = v3_system.handler
    with (
        patch.object(NamCapturePanel, "_create_engine", return_value=FakeEngine()),
        patch("pistomp.nam.engine.Path.exists", return_value=True),
    ):
        handler._mount_nam_capture_panel()
    assert isinstance(handler.lcd.pstack.current, NamCapturePanel)

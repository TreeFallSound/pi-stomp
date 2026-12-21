"""Recording trigger, LED takeover, and modal lifecycle."""

import time

from common.color import REC_COLOR
from common.parameter import BYPASS_SYMBOL
from tests.types import SystemFixture


def _configure_recording(v3_system: SystemFixture) -> None:
    hw = v3_system.hw
    from tests.v3.test_hardware_config import _cfg

    hw.reinit(_cfg(hw, footswitches=[{"id": 0, "longpress": "toggle_recording"}]))
    v3_system.handler.bind_current_pedalboard()


def test_overlay_blinks_and_off_phase_yields_base():
    from pistomp.led import LedFrame, RecordingOverlay

    overlay = RecordingOverlay()
    base_on = LedFrame(True, (1, 2, 3))
    base_off = LedFrame(False)

    assert overlay.frame(base_on, 0.0) == base_on

    overlay.set_state(True, 10.0)
    assert overlay.frame(base_on, 10.1) == LedFrame(True, REC_COLOR)
    assert overlay.frame(base_off, 10.1) == LedFrame(True, REC_COLOR)
    assert overlay.frame(base_on, 10.6) == base_on
    assert overlay.frame(base_off, 10.6) == base_off


def test_recording_footswitch_config_attaches_and_removes_overlay(v3_system: SystemFixture):
    hw = v3_system.hw
    from tests.v3.test_hardware_config import _cfg

    hw.reinit(_cfg(hw, footswitches=[{"id": 0, "longpress": "toggle_recording"}]))
    assert hw.footswitches[0].recording_overlay is not None
    assert hw.footswitches[1].recording_overlay is None

    hw.reinit(_cfg(hw, footswitches=[{"id": 0, "longpress": "next_snapshot"}]))
    assert hw.footswitches[0].recording_overlay is None


def test_recording_overlay_drives_pixel_with_base_off_phase(v3_system: SystemFixture):
    from unittest.mock import MagicMock

    _configure_recording(v3_system)
    fs = v3_system.hw.footswitches[0]
    assert fs.recording_overlay is not None
    fs.pixel = MagicMock()
    fs.toggled = False
    fs.category = "Distortion"
    now = time.monotonic()
    fs.recording_overlay.set_state(True, now)

    fs.refresh_led(now + 0.1)
    fs.pixel.set_color.assert_called_with(REC_COLOR)
    fs.pixel.set_enable.assert_called_with(True)

    fs.pixel.reset_mock()
    fs.refresh_led(now + 0.6)
    fs.pixel.set_enable.assert_called_with(False)


def test_longpress_toggles_recording_off_ui_thread(v3_system: SystemFixture):
    handler = v3_system.handler
    _configure_recording(v3_system)
    handler.toggle_recording()
    handler._recording_client.join(timeout=2.0)
    assert any("recording/start" in c.args[0] for c in v3_system.mock_get.call_args_list)

    v3_system.mock_get.reset_mock()
    v3_system.ws_bridge.inject("recording start test.wav")
    handler.poll_ws_messages()
    assert handler.recording is True
    handler.toggle_recording()
    handler._recording_client.join(timeout=2.0)
    assert any("recording/stop" in c.args[0] for c in v3_system.mock_get.call_args_list)


def test_short_press_still_fires_while_recording(v3_system: SystemFixture, make_plugin):
    handler = v3_system.handler
    fs = v3_system.hw.footswitches[0]
    plugin = make_plugin("fuzz")
    plugin.parameters[BYPASS_SYMBOL].binding = f"{v3_system.hw.midi_channel}:{fs.midi_CC}"
    handler.current.pedalboard.plugins = [plugin]
    _configure_recording(v3_system)
    v3_system.ws_bridge.inject("recording start test.wav")
    handler.poll_ws_messages()
    fs.toggled = False

    from pistomp.input.event import SwitchEvent, SwitchEventKind

    handler.handle(SwitchEvent(controller=fs, kind=SwitchEventKind.PRESS, timestamp=1.0))
    assert fs.toggled is True


def test_removing_recording_modal_on_pedalboard_switch_stops_recording(v3_system: SystemFixture, tmp_path):
    import yaml

    handler = v3_system.handler
    hw = v3_system.hw

    bundle = tmp_path / "with_rec.pedalboard"
    bundle.mkdir()
    (bundle / "config.yml").write_text(yaml.dump({
        "hardware": {"footswitches": [{"id": 0, "longpress": "toggle_recording"}]}
    }))
    pb = handler.pedalboards["/path/to/rig.pedalboard"]
    pb.bundle = str(bundle)
    handler.set_current_pedalboard(pb)
    assert hw.footswitches[0].recording_overlay is not None

    v3_system.ws_bridge.inject("recording start test.wav")
    handler.poll_ws_messages()

    bundle2 = tmp_path / "plain.pedalboard"
    bundle2.mkdir()
    pb2 = handler.pedalboards["/path/to/new.pedalboard"]
    pb2.bundle = str(bundle2)
    v3_system.mock_get.reset_mock()
    handler.set_current_pedalboard(pb2)
    handler._recording_client.join(timeout=2.0)
    assert any("recording/stop" in c.args[0] for c in v3_system.mock_get.call_args_list)


def test_lcd_footswitch_recording_snapshot(v3_system: SystemFixture, snapshot):
    from tests.v3.test_hardware_config import _cfg

    handler = v3_system.handler
    hw = v3_system.hw
    hw.reinit(_cfg(hw, footswitches=[{"id": 0, "longpress": "toggle_recording"}]))
    handler.bind_current_pedalboard()
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()

    wfs = next(w for w in handler.lcd.w_footswitches if w.object is hw.footswitches[0])

    v3_system.ws_bridge.inject("recording start test.wav")
    handler.poll_ws_messages()
    wfs.tick()
    handler.lcd.pstack.poll_updates()
    handler.lcd.pstack.refresh()
    snapshot("recording_on")


def test_shared_recording_longpress_is_a_chord_and_both_own_the_overlay(v3_system: SystemFixture):
    handler = v3_system.handler
    hw = v3_system.hw
    from tests.v3.test_hardware_config import _cfg

    hw.reinit(_cfg(hw, footswitches=[
        {"id": 0, "longpress": "toggle_recording"},
        {"id": 1, "longpress": "toggle_recording"},
    ]))
    handler.bind_current_pedalboard()
    assert hw.footswitches[0].recording_overlay is not None
    assert hw.footswitches[1].recording_overlay is not None
    assert hw.footswitches[2].recording_overlay is None
    assert handler.chord_helper.groups["toggle_recording"].is_chord


def test_recording_overlay_flashes_dot_but_leaves_label_style_alone():
    from unittest.mock import patch

    import pygame
    from uilib.box import Box
    from uilib.footswitch import FootswitchWidget
    from uilib.panel import Panel
    from pistomp.led import LedFrame, RecordingOverlay

    class PhaseOverlay(RecordingOverlay):
        def __init__(self, on: bool) -> None:
            super().__init__()
            self._on = on

        def is_on(self, now: float) -> bool:
            return self._on

        def frame(self, base: LedFrame, now: float) -> LedFrame:
            return LedFrame(True, REC_COLOR) if self._on else base

    def render(on: bool) -> pygame.Surface:
        panel = Panel(box=Box.xywh(0, 0, 80, 36))
        FootswitchWidget(
            Box.xywh(0, 0, 80, 36),
            "tapreverb",
            (220, 40, 40),
            True,  # bypassed/off binding
            parent=panel,
            recording=PhaseOverlay(on),
        )
        panel.refresh()
        assert panel.surface is not None
        return panel.surface

    with patch("uilib.footswitch.time.monotonic", return_value=0.0):
        off = render(False)
        on = render(True)

    label_y0, label_y1 = 20, 36
    label_off = pygame.image.tobytes(off.subsurface((0, label_y0, 80, label_y1 - label_y0)), "RGB")
    label_on = pygame.image.tobytes(on.subsurface((0, label_y0, 80, label_y1 - label_y0)), "RGB")
    assert label_on == label_off

    dot_off = pygame.image.tobytes(off.subsurface((0, 0, 80, label_y0)), "RGB")
    dot_on = pygame.image.tobytes(on.subsurface((0, 0, 80, label_y0)), "RGB")
    assert dot_on != dot_off

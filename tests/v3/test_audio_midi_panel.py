from __future__ import annotations

from typing import cast
from unittest.mock import MagicMock, call, patch

import pygame

import pytest

import common.token as Token
from common.parameter import Symbol
from modalapi.jack_mute import JackMute
from modalapi.sync import SyncMode
from pistomp.controller import Controller
from plugins.audio_midi.equalizer import GlobalEqPanel
from plugins.audio_midi.panel import AudioMidiPanel
from tests.conftest import FakeWebSocketBridge
from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click, nav_step
from uilib.widget import Widget


# ---------------------------------------------------------------------------
# Tweak-encoder helpers
# ---------------------------------------------------------------------------


class _FakeTweakEnc(Controller):
    """Minimal stand-in for an encoder (tweak): ``id`` is read by the binding
    dispatcher; ``type`` stays at the Controller default so the panel treats it
    as a generic tweak (not NAV/volume)."""

    def __init__(self, id: int) -> None:
        super().__init__(midi_channel=0, midi_CC=None)
        self.id = id


def _tweak(system: SystemFixture, id: int, rotations: int) -> None:
    from pistomp.input.event import EncoderEvent

    handler = system.handler
    handler.handle(EncoderEvent(controller=_FakeTweakEnc(id), rotations=rotations))
    handler.poll_lcd_updates()


# ---------------------------------------------------------------------------
# Audiocard fixture: an IQaudIO Codec-shaped mock
# ---------------------------------------------------------------------------


@pytest.fixture
def audio_midi_system(v3_system: SystemFixture) -> SystemFixture:
    handler = v3_system.handler
    ac = MagicMock()
    ac.CAPTURE_VOLUME = "Aux"
    ac.MASTER = "Headphone"
    ac.DAC_EQ = "DAC EQ"
    # All gains/volumes start at 0 dB.
    ac.get_volume_parameter.return_value = 0.0
    ac.get_sample_rate.return_value = 48000
    handler.audiocard = ac
    handler.jack_mute = JackMute()
    handler.sync_mode = SyncMode.INTERNAL
    # recalibrateVU_gain is real on Hardware (delegates to indicators); replace
    # the method on the per-test fixture instance so VU-recalibration calls can
    # be spied via mock call_args_list.
    v3_system.hw.recalibrateVU_gain = MagicMock()  # type: ignore[method-assign]
    return v3_system


def _open_panel(system: SystemFixture) -> AudioMidiPanel:
    handler = system.handler
    panel = AudioMidiPanel(
        handler=handler,
        on_dismiss=lambda: handler.lcd._dismiss_panel(AudioMidiPanel),
    )
    handler.lcd.pstack.push_panel(panel)
    panel.tick()
    handler.poll_lcd_updates()
    return panel


# ---------------------------------------------------------------------------
# Snapshots
# ---------------------------------------------------------------------------

_SHAPE = {"LSgain": -6.0, "gain1": 2.0, "gain3": -2.0, "gain4": 3.0, "HSgain": -2.0}


def _shape_eq(system: SystemFixture, **values: float) -> None:
    for symbol, value in {**_SHAPE, **values}.items():
        system.handler.equalizer_plugin.set_param_value(Symbol(symbol), value)


def _select(system: SystemFixture, row: Widget) -> None:
    panel = system.handler.lcd.pstack.current
    assert isinstance(panel, AudioMidiPanel)
    for _ in range(len(panel.sel_list)):
        if panel.sel_ref is row:
            return
        nav_step(system.handler, 1)
    raise AssertionError(f"NAV never reached {row}")


class TestAudioMidiPanelSnapshot:
    def test_everything_on(self, audio_midi_system: SystemFixture, snapshot):
        handler = audio_midi_system.handler
        _shape_eq(audio_midi_system)
        handler.equalizer_plugin.set_bypass(False)
        handler.equalizer._enabled = True
        handler.metronome._enabled = True
        handler.metronome.set_level(-6.0)
        handler.transport_rolling = True
        _open_panel(audio_midi_system)
        snapshot("everything_on")

    def test_everything_off(self, audio_midi_system: SystemFixture, snapshot):
        _shape_eq(audio_midi_system)
        panel = _open_panel(audio_midi_system)
        _select(audio_midi_system, panel._clock_row)
        audio_midi_system.handler.poll_lcd_updates()
        snapshot("everything_off")

    @pytest.mark.parametrize("mode", [SyncMode.MIDI_CLOCK_SLAVE, SyncMode.LINK])
    def test_longest_values(self, audio_midi_system: SystemFixture, snapshot, mode: SyncMode):
        handler = audio_midi_system.handler
        _shape_eq(audio_midi_system, gain=-9.0)
        handler.equalizer_plugin.set_bypass(False)
        handler.equalizer._enabled = True
        handler.metronome._enabled = True
        handler.metronome.set_level(-30.0)
        handler.sync_mode = mode
        panel = _open_panel(audio_midi_system)
        _select(audio_midi_system, panel._click_level_row)
        handler.poll_lcd_updates()
        snapshot(f"longest_{mode.wire}")


# ---------------------------------------------------------------------------
# Equalizer row and the full EQ behind it
# ---------------------------------------------------------------------------


class TestEqualizer:
    @pytest.fixture
    def client(self, audio_midi_system: SystemFixture):
        """A running EQ program."""
        client = MagicMock()
        audio_midi_system.handler.equalizer._client = client
        return client

    def _open_eq(self, system: SystemFixture) -> GlobalEqPanel:
        _open_panel(system)
        nav_click(system.handler)
        system.handler.poll_lcd_updates()
        panel = system.handler.lcd.pstack.current
        assert isinstance(panel, GlobalEqPanel)
        return panel

    def test_long_press_switches_it(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        settings = cast(MagicMock, handler.settings)
        panel = _open_panel(audio_midi_system)
        for on in (True, False):
            nav_click(handler, long=True)
            assert handler.equalizer.enabled is on
            assert panel._eq_row._value == ("On" if on else "Off")
            settings.set_setting.assert_called_with(Token.EQUALIZER_ENABLED, on)

    def test_click_opens_the_full_eq_and_leaves_it_off(self, audio_midi_system: SystemFixture, snapshot):
        panel = self._open_eq(audio_midi_system)
        assert not audio_midi_system.handler.equalizer.enabled
        snapshot("full_eq")
        panel.sel_widget(panel._btn_reset)
        audio_midi_system.handler.poll_lcd_updates()
        snapshot("reset")

    def test_edits_reach_the_eq_live_and_never_mod_ui(self, audio_midi_system: SystemFixture, client: MagicMock):
        handler = audio_midi_system.handler
        self._open_eq(audio_midi_system)
        nav_step(handler, 2)  # HP, LS, B1
        _tweak(audio_midi_system, id=1, rotations=4)
        gain = handler.equalizer_plugin.parameters[Symbol("gain1")].value
        assert gain > 0
        client.set_value.assert_called_with("gain1", gain)
        assert cast(FakeWebSocketBridge, handler.ws_bridge).sent == []

    def test_closing_saves_and_reset_returns_to_the_last_save(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        settings = cast(MagicMock, handler.settings)
        gain = handler.equalizer_plugin.parameters[Symbol("gain1")]
        panel = self._open_eq(audio_midi_system)
        panel.set_param(Symbol("gain1"), 4.0)
        assert not settings.set_setting.called
        panel._on_dismiss()
        settings.set_setting.assert_called_once_with(Token.EQUALIZER_VALUES, {"gain1": 4.0})

        nav_click(handler)
        panel = handler.lcd.pstack.current
        assert isinstance(panel, GlobalEqPanel)
        panel.set_param(Symbol("gain1"), -8.0)
        panel._on_reset()
        assert gain.value == 4.0

        panel.sel_widget(panel._btn_reset)
        nav_click(handler, long=True)
        handler.poll_lcd_updates()
        assert gain.value == 0.0
        nav_click(handler)
        assert gain.value == 4.0

    def test_the_codecs_own_eq_is_switched_off_once(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        stored: dict[str, object] = {}
        settings = cast(MagicMock, handler.settings)
        settings.get_setting.side_effect = stored.get
        settings.set_setting.side_effect = stored.__setitem__
        switch = cast(MagicMock, handler.audiocard).set_switch_parameter
        switch.return_value = False  # amixer failed, so try again next time
        handler._retire_codec_eq()
        switch.return_value = True
        for _ in range(2):
            handler._retire_codec_eq()
        assert switch.call_args_list == [call("DAC EQ", False)] * 2

    def test_the_row_reads_off_when_the_program_dies(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        panel = _open_panel(audio_midi_system)
        nav_click(handler, long=True)
        handler.equalizer._enabled = False
        handler.poll_lcd_updates()
        assert panel._eq_row._value == "Off"


# ---------------------------------------------------------------------------
# Transport
# ---------------------------------------------------------------------------


class TestTransport:
    def _sent(self, system: SystemFixture) -> list[str]:
        return cast(FakeWebSocketBridge, system.handler.ws_bridge).sent

    @pytest.mark.parametrize("mode", list(SyncMode))
    def test_click_starts_and_stops_in_every_clock_mode(self, audio_midi_system: SystemFixture, mode: SyncMode):
        handler = audio_midi_system.handler
        handler.sync_mode = mode
        panel = _open_panel(audio_midi_system)
        _select(audio_midi_system, panel._transport_row)
        nav_click(handler)
        assert panel._transport_row._value == "Playing"  # mod-ui doesn't echo to us
        nav_click(handler)
        assert panel._transport_row._value == "Stopped"
        assert self._sent(audio_midi_system) == ["transport-rolling 1", "transport-rolling 0"]

    def test_stays_put_when_mod_ui_is_unreachable(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        cast(FakeWebSocketBridge, handler.ws_bridge).connected = False
        handler.set_transport_rolling(True)
        assert not handler.transport_rolling

    def test_follows_mod_ui_and_other_clocks(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        panel = _open_panel(audio_midi_system)
        cast(FakeWebSocketBridge, handler.ws_bridge).inject("transport 1 4.0 120.0 midi_clock_slave")
        handler.poll_ws_messages()
        handler.poll_lcd_updates()
        assert panel._transport_row._value == "Playing"
        assert panel._clock_row._value == "MIDI Clock"

    @pytest.mark.parametrize("mode", list(SyncMode))
    def test_metronome_starts_a_stopped_internal_clock(self, audio_midi_system: SystemFixture, mode: SyncMode):
        handler = audio_midi_system.handler
        handler.sync_mode = mode
        toggle = handler.get_callback("toggle_metronome_enable")
        with patch("pistomp.metronome.service.MetronomeClient"):
            toggle()
            assert handler.transport_rolling is (mode is SyncMode.INTERNAL)
            toggle()
        # Switching it off leaves the transport alone.
        assert self._sent(audio_midi_system) == (["transport-rolling 1"] if mode is SyncMode.INTERNAL else [])


# ---------------------------------------------------------------------------
# Behaviour: tweak bindings, sync-mode echo
# ---------------------------------------------------------------------------


class TestAudioMidiPanelBehaviour:
    def test_tweak2_edits_input_gain_under_open_dialog(self, audio_midi_system: SystemFixture):
        from pistomp.input.event import EncoderEvent
        handler = audio_midi_system.handler
        panel = _open_panel(audio_midi_system)
        _select(audio_midi_system, panel._click_level_row)
        nav_click(handler)
        handler.poll_lcd_updates()
        hw = audio_midi_system.hw
        enc = next(e for e in hw.encoders if e.id == 2 and e.midi_CC is not None)
        hw.midiout.send_message.reset_mock()
        handler.handle(EncoderEvent(controller=enc, rotations=4))
        handler.poll_lcd_updates()
        ac = cast(MagicMock, handler.audiocard)
        assert ac.set_volume_parameter.call_args.args[0] == "Aux"
        hw.midiout.send_message.assert_not_called()

    def test_tweak2_edits_input_gain(self, audio_midi_system: SystemFixture):
        from pistomp.encoder_controller import EncoderController
        from pistomp.input.event import EncoderEvent
        from pistomp.controller import ControlType

        handler = audio_midi_system.handler
        _open_panel(audio_midi_system)
        enc = MagicMock(spec=EncoderController)
        enc.id = 2
        enc.type = ControlType.KNOB
        enc.midi_CC = None
        ev = EncoderEvent(controller=enc, rotations=2)
        handler.handle(ev)
        handler.poll_lcd_updates()
        ac = cast(MagicMock, handler.audiocard)
        calls = [c.args for c in ac.set_volume_parameter.call_args_list]
        assert any(c[0] == "Aux" and c[1] > 0 for c in calls), calls

    def test_sync_mode_echo_repaints_clock_row(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        panel = _open_panel(audio_midi_system)
        # Inject a transport echo switching to Link.
        cast(FakeWebSocketBridge, handler.ws_bridge).inject("transport 1 4.0 120.0 link")
        handler.poll_ws_messages()
        handler.poll_lcd_updates()
        assert handler.sync_mode is SyncMode.LINK
        assert panel._clock_row._value == "Ableton Link"

    def test_set_sync_mode_posts_to_modui(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        _open_panel(audio_midi_system)
        handler.set_sync_mode(SyncMode.LINK)
        # The worker thread POSTs asynchronously; drain it.
        handler._sync_setter.join(timeout=2.0)
        urls = [c.args[0] for c in audio_midi_system.mock_post.call_args_list]
        assert any("set_sync_mode/link" in u for u in urls), urls

    def test_set_sync_mode_internal_posts_none(self, audio_midi_system: SystemFixture):
        # mod-ui's route accepts "none" for the internal clock; "Internal" is rejected.
        handler = audio_midi_system.handler
        _open_panel(audio_midi_system)
        handler.set_sync_mode(SyncMode.INTERNAL)
        handler._sync_setter.join(timeout=2.0)
        urls = [c.args[0] for c in audio_midi_system.mock_post.call_args_list]
        assert any(u.endswith("set_sync_mode/none") for u in urls), urls

    def test_no_bypass_button(self, audio_midi_system: SystemFixture):
        panel = _open_panel(audio_midi_system)
        assert panel._btn_bypass is None
        assert panel._btn_reset is None
        assert panel._btn_back is not None



class TestAudioMidiPanelMetronome:
    """Tweak1 trims Click Level, on or off. The level is sent live and stored on dismiss."""

    @staticmethod
    def _select_level(system: SystemFixture) -> AudioMidiPanel:
        panel = _open_panel(system)
        _select(system, panel._click_level_row)
        return panel

    @pytest.fixture
    def client(self, audio_midi_system: SystemFixture):
        with patch("pistomp.metronome.service.MetronomeClient") as client_class:
            yield client_class.return_value

    def test_tweak1_trims_level_when_on(self, audio_midi_system: SystemFixture, client: MagicMock):
        handler = audio_midi_system.handler
        handler.metronome.toggle()
        self._select_level(audio_midi_system)
        _tweak(audio_midi_system, id=1, rotations=-4)
        assert handler.metronome.level_db == -4.0
        client.set_level.assert_called_with(-4.0)

    def test_tweak1_trims_level_when_off(self, audio_midi_system: SystemFixture, client: MagicMock):
        self._select_level(audio_midi_system)
        _tweak(audio_midi_system, id=1, rotations=-4)
        assert not audio_midi_system.handler.metronome.enabled
        assert audio_midi_system.handler.metronome.level_db == -4.0

    @pytest.mark.parametrize("stored, expected", [(5.0, 0.0), (-99.0, -30.0)])
    def test_stored_level_clamped_on_load(self, stored: float, expected: float):
        from pistomp.metronome.service import Metronome

        settings = MagicMock()
        settings.get_setting.return_value = stored
        assert Metronome(settings, on_change=lambda: None).level_db == expected

    def test_level_stored_on_dismiss(self, audio_midi_system: SystemFixture, client: MagicMock):
        handler = audio_midi_system.handler
        settings = cast(MagicMock, handler.settings)
        panel = self._select_level(audio_midi_system)
        _tweak(audio_midi_system, id=1, rotations=-4)
        assert call(Token.METRONOME_LEVEL, -4.0) not in settings.set_setting.call_args_list
        panel._on_dismiss()
        settings.set_setting.assert_any_call(Token.METRONOME_LEVEL, -4.0)


class TestAudioMidiPanelMute:
    def test_mute_button_toggles_jack_mute(self, audio_midi_system: SystemFixture):
        """Footer Mute button toggles the shared JackMute via NAV-click.

        Tuner-style: the label stays "Mute"; the active (muted) state is shown
        by the button background flipping to ``_BTN_MUTE_ACTIVE_COLOR``.
        """
        from plugins.audio_midi.panel import _BTN_MUTE_ACTIVE_COLOR

        handler = audio_midi_system.handler
        panel = _open_panel(audio_midi_system)
        mute_btn = panel._mute_btn
        assert mute_btn is not None
        assert mute_btn.text == "Mute"
        assert mute_btn.bkgnd_color != _BTN_MUTE_ACTIVE_COLOR  # not muted on open

        _select(audio_midi_system, mute_btn)
        nav_click(handler)
        handler.poll_lcd_updates()
        assert handler.jack_mute.is_muted()
        assert mute_btn.bkgnd_color == _BTN_MUTE_ACTIVE_COLOR
        assert mute_btn.text == "Mute"  # label never changes

        nav_click(handler)
        handler.poll_lcd_updates()
        assert not handler.jack_mute.is_muted()
        assert mute_btn.bkgnd_color != _BTN_MUTE_ACTIVE_COLOR
        assert mute_btn.text == "Mute"


# ---------------------------------------------------------------------------
# Toolbar tile glyphs + transport-driven tile state
# ---------------------------------------------------------------------------


class TestAudioMidiTileGlyph:
    """Procedural glyphs (uilib/glyphs/audio_midi_tile) for the Audio & MIDI
    menu's toolbar tile."""

    def test_each_state_renders_16x16_srcalpha(self):
        from uilib.glyphs.audio_midi_tile import audio_midi_tile_glyph

        for state in ("nominal", "muted", "rolling", "metronome"):
            g = audio_midi_tile_glyph(state)
            assert g.get_size() == (16, 16), state
            assert g.get_flags() & pygame.SRCALPHA, state

    def test_muted_glyph_has_slash_that_nominal_lacks(self):
        from uilib.glyphs.audio_midi_tile import audio_midi_tile_glyph

        nominal = audio_midi_tile_glyph("nominal")
        muted = audio_midi_tile_glyph("muted")
        # The slash runs corner-to-corner; the upper-left pixel is lit on the
        # muted glyph (slash start) but transparent on nominal.
        assert nominal.get_at((1, 1))[3] == 0
        assert muted.get_at((1, 1))[3] > 0

    def test_rolling_glyph_has_play_triangle_nominal_lacks(self):
        from uilib.glyphs.audio_midi_tile import audio_midi_tile_glyph

        nominal = audio_midi_tile_glyph("nominal")
        rolling = audio_midi_tile_glyph("rolling")
        # The play triangle's apex is at ~(15, 5); nominal is transparent there.
        apex = (15, 5)
        assert nominal.get_at(apex)[3] == 0
        assert rolling.get_at(apex)[3] > 0

    def test_metronome_glyph_has_pendulum_that_rolling_lacks(self):
        from uilib.glyphs.audio_midi_tile import audio_midi_tile_glyph

        rolling = audio_midi_tile_glyph("rolling")
        metronome = audio_midi_tile_glyph("metronome")
        # (12, 0) is in the pendulum arm's outline (tip cap) and is outside the
        # play-triangle's 1.5px outline by ~0.6px (triangle edge signed dist ≈ -2.6px
        # at this pixel, more negative than the -2.0 threshold for the band).
        arm_px = (12, 0)
        assert metronome.get_at(arm_px)[3] > 0
        assert rolling.get_at(arm_px)[3] == 0
        # Play-triangle apex at (15, 5) is present on rolling, absent on metronome
        # (x=15 is outside the trapezoid body at y=5).
        apex = (15, 5)
        assert rolling.get_at(apex)[3] > 0
        assert metronome.get_at(apex)[3] == 0


class TestAudioMidiTileState:
    """The toolbar tile (w_eq) reflects jack_mute / transport_rolling.

    Drives the same WebSocket transport path that drives Clock Source updates;
    asserts the handler's transport_rolling flips and the LCD's update_audio_
    midi_tile picks the right procedural glyph Surface.
    """

    def _w_eq_surface(self, system: SystemFixture) -> pygame.Surface:
        w_eq = system.handler.lcd.w_eq
        assert w_eq is not None, "draw_tools never ran"
        return w_eq.image

    def test_transport_rolling_flag_flips_on_transport_echo(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        assert handler.transport_rolling is False
        cast(FakeWebSocketBridge, handler.ws_bridge).inject("transport 1 4.0 120.0 link")
        handler.poll_ws_messages()
        assert handler.transport_rolling is True

    def test_transport_stop_clears_flag(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        cast(FakeWebSocketBridge, handler.ws_bridge).inject("transport 1 4.0 120.0 link")
        handler.poll_ws_messages()
        assert handler.transport_rolling is True
        cast(FakeWebSocketBridge, handler.ws_bridge).inject("transport 0 4.0 120.0 link")
        handler.poll_ws_messages()
        assert handler.transport_rolling is False

    def test_tile_swaps_to_rolling_glyph_on_transport_roll(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        handler.lcd.draw_main_panel()
        nominal_before = self._w_eq_surface(audio_midi_system)
        cast(FakeWebSocketBridge, handler.ws_bridge).inject("transport 1 4.0 120.0 link")
        handler.poll_ws_messages()
        handler.poll_lcd_updates()
        cur = self._w_eq_surface(audio_midi_system)
        assert cur is not nominal_before
        apex = (15, 5)
        assert cur.get_at(apex)[3] > 0  # play-triangle apex
        assert nominal_before.get_at(apex)[3] == 0  # nominal is clear there

    def test_mute_via_panel_swaps_tile_to_muted_glyph(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        handler.lcd.draw_main_panel()
        nominal_before = self._w_eq_surface(audio_midi_system)
        # Toggle mute through the AudioMidiPanel — the same path the user takes
        # — so the LCD update hook fires on the way out.
        panel = _open_panel(audio_midi_system)
        jm = handler.jack_mute
        assert not jm.is_muted()
        jm.mute()
        panel._apply_mute_style()
        handler.lcd.update_audio_midi_tile()
        handler.poll_lcd_updates()
        cur = self._w_eq_surface(audio_midi_system)
        assert cur is not nominal_before
        # Muted glyph lights the upper-left (slash start) where nominal is clear.
        assert cur.get_at((1, 1))[3] > 0
        assert nominal_before.get_at((1, 1))[3] == 0
        # Restore to keep the shared fixture tidy.
        jm.unmute()
        handler.lcd.update_audio_midi_tile()

    def test_tile_shows_metronome_glyph_when_enabled_and_rolling(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        handler.lcd.draw_main_panel()
        handler.metronome._enabled = True  # type: ignore[attr-defined]
        cast(FakeWebSocketBridge, handler.ws_bridge).inject("transport 1 4.0 120.0 link")
        handler.poll_ws_messages()
        handler.poll_lcd_updates()
        cur = self._w_eq_surface(audio_midi_system)
        # Pendulum tip visible; play-triangle apex absent.
        # (12, 0) is in the pendulum arm outline; outside play-triangle and all bars.
        assert cur.get_at((12, 0))[3] > 0
        assert cur.get_at((15, 5))[3] == 0

    def test_tile_shows_rolling_not_metronome_when_disabled_and_rolling(self, audio_midi_system: SystemFixture):
        handler = audio_midi_system.handler
        handler.lcd.draw_main_panel()
        handler.metronome._enabled = False  # type: ignore[attr-defined]
        cast(FakeWebSocketBridge, handler.ws_bridge).inject("transport 1 4.0 120.0 link")
        handler.poll_ws_messages()
        handler.poll_lcd_updates()
        cur = self._w_eq_surface(audio_midi_system)
        assert cur.get_at((15, 5))[3] > 0   # play-triangle apex
        assert cur.get_at((12, 0))[3] == 0   # no pendulum

    def test_metronome_tile_snapshot_when_enabled_and_rolling(
        self, audio_midi_system: SystemFixture, snapshot
    ):
        """Full-display snapshot: rolling + metronome on → metronome glyph in toolbar."""
        handler = audio_midi_system.handler
        handler.metronome._enabled = True  # type: ignore[attr-defined]
        handler.lcd.draw_main_panel()
        cast(FakeWebSocketBridge, handler.ws_bridge).inject("transport 1 4.0 120.0 link")
        handler.poll_ws_messages()
        handler.poll_lcd_updates()
        snapshot("metronome_rolling")

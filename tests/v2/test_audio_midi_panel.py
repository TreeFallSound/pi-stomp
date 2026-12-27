"""NAV-only (v2, no Tweak encoders) coverage for the Audio & MIDI menu."""

from __future__ import annotations

from unittest.mock import MagicMock, call

import pytest

from common import token as Token
from emulator.stubs import StubJackMute
from plugins.audio_midi.panel import AudioMidiPanel
from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click
from uilib.parameterdialog import Parameterdialog


@pytest.fixture
def panel(v2_system: SystemFixture) -> AudioMidiPanel:
    handler = v2_system.handler
    ac = MagicMock()
    ac.CAPTURE_VOLUME = "Aux"
    ac.MASTER = "Headphone"
    ac.DAC_EQ = "DAC EQ"
    ac.get_volume_parameter.return_value = 0.0
    ac.get_sample_rate.return_value = 48000
    handler.audiocard = ac
    handler.jack_mute = StubJackMute()
    handler.eq_status = True
    panel = AudioMidiPanel(handler=handler, on_dismiss=lambda: handler.lcd._dismiss_panel(AudioMidiPanel))
    handler.lcd.pstack.push_panel(panel)
    handler.poll_lcd_updates()
    return panel


@pytest.mark.parametrize("enabled", [True, False], ids=["on", "off"])
def test_metronome_long_press_sets_volume(
    v2_system: SystemFixture, panel: AudioMidiPanel, nav_handler, snapshot, enabled: bool
):
    handler = v2_system.handler
    assert isinstance(handler.settings, MagicMock)
    for _ in range(7):  # Equalizer → 5 bands → Clock Source → Metronome
        nav_handler(1)
    assert panel.sel_ref is panel._metronome_row
    if handler.metronome.enabled != enabled:
        nav_click(handler)
        handler.poll_lcd_updates()

    nav_click(handler, long=True)
    handler.poll_lcd_updates()
    assert isinstance(handler.lcd.pstack.current, Parameterdialog)

    nav_handler(-6)
    assert handler.metronome.level_db == -6.0
    assert handler.metronome.enabled is enabled
    snapshot("dialog")

    nav_click(handler)
    handler.poll_lcd_updates()
    assert handler.lcd.pstack.current is panel
    snapshot("closed")

    panel._on_dismiss()
    assert call(Token.METRONOME_LEVEL, -6.0) in handler.settings.set_setting.call_args_list

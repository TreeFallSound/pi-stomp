from __future__ import annotations

from typing import cast
from unittest.mock import MagicMock

import pytest

from common.parameter import Symbol
from modalapi.jack_mute import JackMute
from plugins.audio_midi.panel import AudioMidiPanel
from tests.conftest import FakeWebSocketBridge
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
    handler.jack_mute = JackMute()
    panel = AudioMidiPanel(handler=handler, on_dismiss=lambda: handler.lcd._dismiss_panel(AudioMidiPanel))
    handler.lcd.pstack.push_panel(panel)
    handler.poll_lcd_updates()
    return panel


def test_click_level_opens_its_dialog(v2_system: SystemFixture, panel: AudioMidiPanel, nav_handler):
    handler = v2_system.handler
    nav_handler(4)  # Equalizer → Clock Source → Transport → Metronome → Click Level
    assert panel.sel_ref is panel._click_level_row

    nav_click(handler)
    handler.poll_lcd_updates()
    assert isinstance(handler.lcd.pstack.current, Parameterdialog)

    nav_handler(-6)
    assert handler.metronome.level_db == -6.0
    assert not handler.metronome.enabled

    nav_click(handler)
    assert handler.lcd.pstack.current is panel


def test_a_band_dialog_edits_the_eq_not_mod_ui(v2_system: SystemFixture, panel: AudioMidiPanel, nav_handler):
    handler = v2_system.handler
    client = MagicMock()
    handler.equalizer._client = client
    nav_click(handler)  # the full EQ
    nav_handler(2)  # HP → LS → B1
    nav_click(handler, long=True)  # its Gain, Freq and Q
    nav_click(handler)  # the Gain dialog
    nav_handler(-3)
    gain = handler.equalizer_plugin.parameters[Symbol("gain1")].value
    assert gain < 0
    client.set_value.assert_called_with("gain1", gain)
    assert cast(FakeWebSocketBridge, handler.ws_bridge).sent == []

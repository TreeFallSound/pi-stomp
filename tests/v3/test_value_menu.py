from collections.abc import Iterator
from unittest.mock import patch

import pytest

from common.parameter_editing import EditContext
from common.parameter import Parameter, PortInfo, Ranges, ScalePoint, Symbol, TTL_ENUMERATION
from pistomp.encoder_controller import EncoderController
from pistomp.input.event import EncoderEvent
from plugins.capseq10.band_spec import BAND_SPECS
from tests.types import SystemFixture
from tests.v3.test_graphic_eq_panel import open_eq
from uilib.misc import InputEvent
from uilib.value_menu import ValueMenu


@pytest.fixture
def reverb_type(v3_system: SystemFixture) -> Iterator[tuple[EncoderController, Parameter, list[int]]]:
    """Tweak1 mapped to a reverb's type. Yields the CC values it sends."""
    handler = v3_system.handler
    enc = next(e for e in v3_system.hw.encoders if e.id == 1)
    names = ["Room", "Hall", "Plate", "Spring from a 1965 Fender Twin Reverb"]
    info = PortInfo(
        symbol=Symbol("type"),
        name="Type",
        ranges=Ranges(minimum=0, maximum=3),
        properties=[TTL_ENUMERATION],
        scalePoints=[ScalePoint(label=name, value=i) for i, name in enumerate(names)],
    )
    param = Parameter(info, 0, f"{enc.midi_channel}:{enc.midi_CC}", "Reverb")
    handler.current.bind(enc, param)
    sent: list[int] = []
    with patch.object(handler, "_emit_midi", side_effect=lambda _c, value: sent.append(value)):
        yield enc, param, sent


def _turn(system: SystemFixture, enc: EncoderController, rotations: int) -> None:
    system.handler.handle(EncoderEvent(controller=enc, rotations=rotations, multiplier=1.0))


def _menu(system: SystemFixture) -> ValueMenu:
    menu = system.handler.lcd.pstack.current
    assert isinstance(menu, ValueMenu)
    return menu


def test_menu_follows_the_knob_and_stops_at_the_ends(v3_system, reverb_type, snapshot):
    enc, _, sent = reverb_type
    _turn(v3_system, enc, 1)
    snapshot("hall")
    _turn(v3_system, enc, 1)
    snapshot("plate")
    _turn(v3_system, enc, 5)
    assert sent == [42, 85, 127]
    snapshot("long-name")


def test_nav_browses_and_a_click_commits(v3_system, reverb_type):
    enc, param, sent = reverb_type
    _turn(v3_system, enc, 1)
    menu = _menu(v3_system)
    sent.clear()

    menu.input_step(1, 2)
    assert (param.value, sent) == (1, [])

    menu.input_event(InputEvent.CLICK)
    assert (param.value, sent) == (3, [127])
    assert v3_system.handler.lcd.pstack.current is not menu


def test_clicking_the_current_value_sends_nothing(v3_system, reverb_type):
    enc, param, sent = reverb_type
    _turn(v3_system, enc, 1)
    sent.clear()
    _menu(v3_system).input_event(InputEvent.CLICK)
    assert (param.value, sent) == (1, [])
    assert param._observers == []


def test_unclaimed_tweak_goes_to_the_panel_below(v3_system: SystemFixture):
    plugin = open_eq(v3_system)
    info = PortInfo(
        symbol=Symbol("mode"),
        name="Mode",
        ranges=Ranges(minimum=0, maximum=1),
        properties=[TTL_ENUMERATION],
        scalePoints=[ScalePoint(label="A", value=0), ScalePoint(label="B", value=1)],
    )
    param = Parameter(info, 0, None, "eq10")
    v3_system.handler.lcd.open_parameter_editor(EditContext(param, lambda _p, _v: None), show_source=False)
    _menu(v3_system)
    v3_system.hw.midiout.send_message.reset_mock()

    enc = next(e for e in v3_system.hw.encoders if e.id == 1 and e.midi_CC is not None)
    _turn(v3_system, enc, 3)

    assert plugin.parameters[BAND_SPECS[0].gain_sym].value > 0
    v3_system.hw.midiout.send_message.assert_not_called()

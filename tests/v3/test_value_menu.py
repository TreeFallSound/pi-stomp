"""The menu for a parameter picked from a list: a knob commits as it turns, NAV on a click."""

from collections.abc import Iterator
from unittest.mock import patch

import pytest

from common.parameter import Parameter, PortInfo, Ranges, ScalePoint, Symbol, TTL_ENUMERATION
from pistomp.encoder_controller import EncoderController
from pistomp.input.event import EncoderEvent
from tests.types import SystemFixture
from uilib.misc import InputEvent
from uilib.value_menu import ValueMenu


@pytest.fixture
def reverb_type(v3_system: SystemFixture) -> Iterator[tuple[EncoderController, Parameter, list[int]]]:
    """Tweak1 mapped to a reverb's type. Yields the CC values it sends."""
    handler = v3_system.handler
    enc = next(e for e in v3_system.hw.encoders if e.id == 1)
    names = ["Room", "Hall", "Plate", "Spring"]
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


def _turn(system: SystemFixture, enc: EncoderController, rotations: int, multiplier: float = 1.0) -> None:
    system.handler.handle(EncoderEvent(controller=enc, rotations=rotations, multiplier=multiplier))


def _menu(system: SystemFixture) -> ValueMenu:
    menu = system.handler.lcd.pstack.current
    assert isinstance(menu, ValueMenu)
    return menu


def test_menu_follows_the_knob_and_stops_at_the_ends(v3_system, reverb_type, snapshot):
    enc, param, sent = reverb_type
    _turn(v3_system, enc, 1)
    snapshot("hall")
    _turn(v3_system, enc, 1, multiplier=10.0)
    assert param.value == 2  # a fast turn skips nothing
    snapshot("plate")
    _turn(v3_system, enc, 5)
    assert sent == [42, 85, 127]
    assert _menu(v3_system).selected_label() == "Spring"


def test_nav_browses_and_a_click_commits(v3_system, reverb_type):
    enc, param, sent = reverb_type
    _turn(v3_system, enc, 1)
    menu = _menu(v3_system)
    sent.clear()

    menu.input_step(1, 2)
    assert menu.selected_label() == "Spring"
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

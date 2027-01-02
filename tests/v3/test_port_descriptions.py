from __future__ import annotations

import json

import pytest

from common.parameter import BYPASS_SYMBOL, Parameter, PortInfo, Symbol
from modalapi.plugin import Plugin
from modalapi.port_descriptions import PORT_DESCRIPTIONS_URI
from pistomp.encoder_controller import EncoderController
from pistomp.input.event import AnalogEvent, SwitchEvent, SwitchEventKind
from plugins.parameter_window import ParameterWindow
from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click
from tests.v3.test_analog_commit import _add_pedal
from uilib.misc import InputEvent
from uilib.parameterdialog import Parameterdialog
from uilib.text import TextWidget
from uilib.value_menu import ValueMenu

KNOBS = ("control_1", "control_2", "control_3", "control_4", "control_5")


def _knob(name: str) -> dict[str, object]:
    return {"name": name, "min": 0, "max": 10}


AMP = {k: _knob(n) for k, n in zip(KNOBS, ("Gain", "Low", "Mid", "High", "Presence"))}
BOOST = {
    **dict.fromkeys(KNOBS),
    "control_1": _knob("Gain"),
    "control_2": {"name": "Boost", "positions": ["ON", "OFF"]},
}
NO_KNOBS = dict.fromkeys(KNOBS)


def _port(symbol: str, name: str, maximum: float = 1.0) -> PortInfo:
    return {"symbol": symbol, "name": name, "ranges": {"minimum": 0.0, "maximum": maximum, "default": 0.5}}


@pytest.fixture
def amp(v3_system: SystemFixture) -> Plugin:
    ports = [_port(":bypass", "bypass"), _port("level", "Level")]
    ports += [_port(symbol, symbol.replace("_", " ").title()) for symbol in KNOBS]
    params = {Symbol(p["symbol"]): Parameter(p, 0.5, None, "amp") for p in ports}
    params[BYPASS_SYMBOL].reconcile(0.0)
    plugin = Plugin("amp", params, {"name": "Amp"}, "Simulator", uri="urn:unknown-to-us")
    handler = v3_system.handler
    assert handler.current
    handler.current.pedalboard.plugins = [plugin]
    handler.current.pedalboard.connections = []
    handler.lcd.link_data(handler.pedalboard_list, handler.current, v3_system.hw.footswitches)
    handler.lcd.draw_main_panel()
    return plugin


def _describe(system: SystemFixture, ports: object) -> None:
    system.ws_bridge.inject(f"patch_set /graph/amp 1 {PORT_DESCRIPTIONS_URI} s {json.dumps(ports)}")
    system.handler.poll_ws_messages()
    system.handler.poll_lcd_updates()


def _open_window(system: SystemFixture) -> ParameterWindow:
    lcd = system.handler.lcd
    lcd.main_panel.sel_widget(lcd.w_plugins[0])
    lcd.main_panel.input_event(InputEvent.LONG_CLICK)
    window = lcd.pstack.current
    assert isinstance(window, ParameterWindow)
    return window


def _select(window: ParameterWindow, symbol: str) -> None:
    window.sel_widget(next(r for r in window._list_rows if r.symbol == symbol))


def _bind(system: SystemFixture, encoder_id: int, symbol: str) -> EncoderController:
    encoder = next(e for e in system.hw.encoders if e.id == encoder_id)
    assert isinstance(encoder, EncoderController)
    channel, cc = next(k for k, v in system.hw.controllers.items() if v is encoder).split(":")
    system.ws_bridge.inject(f"midi_map /graph/amp {symbol} {channel} {cc} 0.0 1.0")
    system.handler.poll_ws_messages()
    return encoder


def test_window_resizes_and_keeps_a_selection(v3_system: SystemFixture, amp: Plugin, snapshot) -> None:
    _describe(v3_system, AMP)
    window = _open_window(v3_system)
    _select(window, "control_5")
    v3_system.handler.poll_lcd_updates()
    snapshot("amp")

    _describe(v3_system, BOOST)
    snapshot("boost")  # the nearest row above takes the selection

    _describe(v3_system, AMP)
    _select(window, "control_5")
    v3_system.handler.poll_lcd_updates()
    snapshot("amp")


def test_dialog_closes_only_if_its_control_changed(v3_system: SystemFixture, amp: Plugin) -> None:
    _describe(v3_system, AMP)
    window = _open_window(v3_system)
    _select(window, "control_1")
    nav_click(v3_system.handler)
    pstack = v3_system.handler.lcd.pstack
    dialog = pstack.current
    assert isinstance(dialog, Parameterdialog)

    _describe(v3_system, BOOST)  # has the same Gain
    assert pstack.current is dialog
    _describe(v3_system, NO_KNOBS)
    assert pstack.current is window


def test_switch_menu_checks_the_nearest_position(v3_system: SystemFixture, amp: Plugin) -> None:
    amp.parameters[Symbol("control_2")].reconcile(0.7)  # left between the two by a knob
    _describe(v3_system, BOOST)
    window = _open_window(v3_system)
    _select(window, "control_2")
    nav_click(v3_system.handler)
    menu = v3_system.handler.lcd.pstack.current
    assert isinstance(menu, ValueMenu)
    off = menu._rows[1.0][0]
    assert isinstance(off, TextWidget) and off.text.startswith("\u2714")

    _describe(v3_system, AMP)
    assert v3_system.handler.lcd.pstack.current is window


def test_footswitch_follows_boost(v3_system: SystemFixture, amp: Plugin, snapshot) -> None:
    handler, hw = v3_system.handler, v3_system.hw
    fs = hw.footswitches[0]
    boost = amp.parameters[Symbol("control_2")]
    boost.binding = fs.dispatch_key
    boost.reconcile(0.0)
    handler.bind_current_pedalboard()
    assert not fs.toggled

    _describe(v3_system, BOOST)
    assert fs.toggled
    snapshot("on")

    for value, cc, lit in [(1.0, 127, False), (0.0, 0, True)]:
        handler.handle(SwitchEvent(controller=fs, kind=SwitchEventKind.PRESS, timestamp=1.0))
        assert (boost.value, fs.toggled) == (value, lit)
        assert hw.midiout.send_message.call_args[0][0][2] == cc
        v3_system.ws_bridge.inject(f"param_set /graph/amp control_2 {value}")
        handler.poll_ws_messages()
        assert fs.toggled is lit
        snapshot("on" if lit else "off")

    handler.parameter_value_commit(boost, 1.0)
    assert not fs.toggled
    assert hw.midiout.send_message.call_args[0][0][2] == 127

    boost.reconcile(0.5)
    assert fs.toggled
    _describe(v3_system, {"control_2": {"name": "Boost", "positions": ["Off", "On"]}})
    assert not fs.toggled
    boost.reconcile(1.0)
    assert fs.toggled


def test_hardware_on_a_missing_control_does_nothing(v3_system: SystemFixture, amp: Plugin) -> None:
    handler, hw = v3_system.handler, v3_system.hw
    knob, pedal, footswitch = _bind(v3_system, 1, "control_3"), _add_pedal(v3_system, external=False), hw.footswitches[0]
    amp.parameters[Symbol("control_4")].binding = "0:75"
    amp.parameters[Symbol("control_5")].binding = next(k for k, v in hw.controllers.items() if v is footswitch)
    handler.bind_current_pedalboard()

    def move_all() -> list[float]:
        knob.refresh(1)
        handler.handle(AnalogEvent(controller=pedal, raw_value=1023, midi_value=127))
        handler.handle(SwitchEvent(controller=footswitch, kind=SwitchEventKind.PRESS, timestamp=0.0))
        return [amp.parameters[Symbol(s)].value for s in KNOBS[2:]]

    _describe(v3_system, BOOST)
    hw.midiout.send_message.reset_mock()
    assert move_all() == [0.5, 0.5, 0.5]
    hw.midiout.send_message.assert_not_called()

    _describe(v3_system, AMP)
    assert 0.5 not in move_all()


def test_main_screen_names_follow(v3_system: SystemFixture, amp: Plugin, snapshot) -> None:
    _bind(v3_system, 1, "control_1")
    _bind(v3_system, 2, "control_2")
    _describe(v3_system, {"control_1": _knob("Gain"), "control_2": _knob("Gain")})  # a shared name is still two knobs
    snapshot("twins")
    _describe(v3_system, {"control_1": _knob("Drive"), "control_2": None})
    snapshot("drive_and_unused")


def test_description_changes_the_reading_not_the_value(v3_system: SystemFixture, amp: Plugin) -> None:
    knob = Parameter(_port("wide", "Wide", maximum=4.0), 2.6, None, "amp")
    amp.parameters[knob.symbol] = knob
    _describe(v3_system, {"wide": _knob("Gain")})
    assert (knob.name, knob.format(knob.value), knob.value) == ("Gain", "6.5", 2.6)

    _describe(v3_system, {"wide": {"positions": ["Dark", "Flat", "Bright"]}})
    assert knob.choices() == [("Dark", 0.0), ("Flat", 2.0), ("Bright", 4.0)]

    _describe(v3_system, {})
    assert (knob.name, knob.format(knob.value), knob.choices()) == ("Wide", "2.6", [])


@pytest.mark.parametrize("bad", [[], {"control_1": {"min": 0}}, {"control_1": {"positions": 3}}])
def test_unreadable_message_changes_nothing(v3_system: SystemFixture, amp: Plugin, bad: object) -> None:
    _describe(v3_system, AMP)
    _describe(v3_system, bad)
    assert amp.parameters[Symbol("control_1")].name == "Gain"

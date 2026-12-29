"""Parametric Amp's controls are named by the loaded model, which can change at any moment."""

from __future__ import annotations

import json

import pytest

from common.parameter import BYPASS_SYMBOL, Parameter, PortInfo, Symbol, Type
from modalapi.plugin import Plugin
from pistomp.encoder_controller import EncoderController
from pistomp.input.event import AnalogEvent, SwitchEvent, SwitchEventKind
from plugins.customization import lookup, patch_extra_data
from plugins.nam.parametric import PARAMETRIC_AMP_URI
from plugins.parameter_window import ParameterWindow
from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click, nav_step
from tests.v3.test_analog_commit import _add_pedal
from uilib.misc import InputEvent
from uilib.parameterdialog import Parameterdialog
from uilib.text import TextWidget
from uilib.value_menu import ValueMenu

CONTROLS = f"{PARAMETRIC_AMP_URI}#controls"
MODEL = f"{PARAMETRIC_AMP_URI}#model"

# As a pedal sent them.
AMP_5153 = (
    '{"controls":[{"max":10.0,"min":0.0,"name":"Gain"},{"max":10.0,"min":0.0,"name":"Low"},'
    '{"max":10.0,"min":0.0,"name":"Mid"},{"max":10.0,"min":0.0,"name":"High"},'
    '{"max":10.0,"min":0.0,"name":"Presence"}],"resizable":false}'
)
RIVERA = (
    '{"controls":[{"name":"Gain-Boost","positions":["ON","OFF"]},{"max":10.0,"min":1.0,"name":"Treble"},'
    '{"max":10.0,"min":1.0,"name":"Middle"},{"max":10.0,"min":1.0,"name":"Bass"},'
    '{"max":10.0,"min":1.0,"name":"Gain"}],"resizable":true}'
)
CENTAUR = (
    '{"controls":[{"max":10.0,"min":0.0,"name":"Gain"},{"max":10.0,"min":0.0,"name":"Treble"},'
    '{"max":10.0,"min":0.0,"name":"Output"}],"resizable":true}'
)


VTM = AMP_5153.replace('"Gain"', '"PRE"').replace('"Low"', '"LOW"').replace('"Mid"', '"MID"')
CAPTURE = '{"controls":[],"resizable":true}'  # an ordinary A2 NAM: two sizes, no controls of its own
FILES = {
    AMP_5153: "5153 100W Blue",
    RIVERA: "Rivera KR7",
    CENTAUR: "Behringer Centaur",
    VTM: "Peavey VTM 60",
    CAPTURE: "Facebender",
}


def _port(symbol: str, name: str) -> PortInfo:
    return {"symbol": symbol, "name": name, "ranges": {"minimum": 0.0, "maximum": 1.0, "default": 0.5}}


@pytest.fixture
def amp(v3_system: SystemFixture) -> Plugin:
    ports = [_port(":bypass", "bypass"), _port("input_level", "Input Lvl"), _port("output_level", "Output Lvl")]
    quality = _port("quality_scale", "Quality")
    quality["properties"] = ["integer", "enumeration"]
    quality["scalePoints"] = [{"label": "Lite", "value": 0}, {"label": "Full", "value": 1}]
    ports += [quality, *(_port(f"control_{n}", f"Control {n}") for n in range(1, 9))]
    params = {Symbol(p["symbol"]): Parameter(p, 0.5, None, "amp") for p in ports}
    params[BYPASS_SYMBOL].reconcile(0.0)
    info = {
        "name": "Parametric Amp",
        "parameters": [
            {
                "uri": MODEL,
                "label": "Neural Model",
                "writable": True,
                "type": "http://lv2plug.in/ns/ext/atom#Path",
                "fileTypes": ["nam", "nammodel"],
            }
        ],
    }
    plugin = Plugin("amp", params, info, "Simulator", uri=PARAMETRIC_AMP_URI, customization=lookup(PARAMETRIC_AMP_URI))
    handler = v3_system.handler
    assert handler.current
    handler.current.pedalboard.plugins = [plugin]
    handler.current.pedalboard.connections = []
    handler.lcd.link_data(handler.pedalboard_list, handler.current, v3_system.hw.footswitches)
    return plugin


def _load(system: SystemFixture, controls: str) -> None:
    """The file is reported first, then the controls the plugin found in it."""
    name = FILES.get(controls, "Custom")
    system.ws_bridge.inject(f"patch_set /graph/amp 1 {MODEL} p /u/NAM Models/Parametric/{name}.nam")
    system.ws_bridge.inject(f"patch_set /graph/amp 1 {CONTROLS} s {controls}")
    system.handler.poll_ws_messages()
    system.handler.poll_lcd_updates()


def _open_window(system: SystemFixture) -> ParameterWindow:
    lcd = system.handler.lcd
    lcd.draw_main_panel()
    lcd.main_panel.sel_widget(lcd.w_plugins[0])
    lcd.main_panel.input_event(InputEvent.LONG_CLICK)
    window = lcd.pstack.current
    assert isinstance(window, ParameterWindow)
    system.handler.poll_lcd_updates()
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


def test_window_follows_the_model(v3_system: SystemFixture, amp: Plugin, snapshot) -> None:
    _load(v3_system, VTM)
    window = _open_window(v3_system)
    _load(v3_system, AMP_5153)  # the same rows under other names
    _select(window, "control_5")
    v3_system.handler.poll_lcd_updates()
    snapshot("5153_presence")

    _load(v3_system, CENTAUR)  # three controls, and a Quality row above them
    assert window.sel_ref is next(r for r in window._list_rows if r.symbol == "control_3")
    snapshot("centaur_output")
    nav_step(v3_system.handler, 1)
    assert window.sel_ref is window._btn_back

    _load(v3_system, RIVERA)
    _select(window, "control_1")
    v3_system.handler.poll_lcd_updates()
    snapshot("rivera_switch")


def test_window_grows_and_shrinks_with_the_model(v3_system: SystemFixture, amp: Plugin, snapshot) -> None:
    _load(v3_system, CAPTURE)
    window = _open_window(v3_system)
    window.sel_widget(window._file_rows[0])
    v3_system.handler.poll_lcd_updates()
    snapshot("capture")
    _load(v3_system, AMP_5153)
    snapshot("5153")
    _load(v3_system, CAPTURE)
    snapshot("capture")


def test_editor_closes_onto_the_nearest_row(v3_system: SystemFixture, amp: Plugin) -> None:
    _load(v3_system, AMP_5153)
    window = _open_window(v3_system)
    _select(window, "control_5")
    nav_click(v3_system.handler)
    pstack = v3_system.handler.lcd.pstack
    assert isinstance(pstack.current, Parameterdialog)

    _load(v3_system, CENTAUR)
    assert pstack.current is window
    assert window.sel_ref is next(r for r in window._list_rows if r.symbol == "control_3")


def test_editor_stays_open_when_the_new_model_has_the_same_control(v3_system: SystemFixture, amp: Plugin) -> None:
    _load(v3_system, AMP_5153)
    _select(_open_window(v3_system), "control_1")
    nav_click(v3_system.handler)
    dialog = v3_system.handler.lcd.pstack.current
    assert isinstance(dialog, Parameterdialog)
    _load(v3_system, CENTAUR)
    assert v3_system.handler.lcd.pstack.current is dialog


def test_choices_close_with_the_switch_they_belong_to(v3_system: SystemFixture, amp: Plugin) -> None:
    _load(v3_system, RIVERA)
    window = _open_window(v3_system)
    _select(window, "control_1")
    nav_click(v3_system.handler)
    menu = v3_system.handler.lcd.pstack.current
    assert isinstance(menu, ValueMenu)
    assert amp.parameters[Symbol("control_1")].value == 0.5  # left between the two positions by a knob
    checked = menu._rows[0.0][0]
    assert isinstance(checked, TextWidget) and checked.text.startswith("\u2714")
    _load(v3_system, AMP_5153)
    assert v3_system.handler.lcd.pstack.current is window


def test_knob_on_a_control_that_vanished_does_nothing(v3_system: SystemFixture, amp: Plugin, snapshot) -> None:
    _load(v3_system, AMP_5153)
    lcd = v3_system.handler.lcd
    lcd.draw_main_panel()
    encoder = _bind(v3_system, 1, "control_5")
    encoder.refresh(1)
    assert isinstance(lcd.pstack.current, Parameterdialog)

    _load(v3_system, CENTAUR)
    assert lcd.pstack.current is lcd.main_panel
    snapshot("unused")
    lcd.draw_main_panel()
    v3_system.handler.poll_lcd_updates()
    snapshot("unused")
    before = amp.parameters[Symbol("control_5")].value
    v3_system.hw.midiout.send_message.reset_mock()
    encoder.refresh(1)
    assert lcd.pstack.current is lcd.main_panel
    assert amp.parameters[Symbol("control_5")].value == before
    v3_system.hw.midiout.send_message.assert_not_called()

    _load(v3_system, AMP_5153)
    encoder.refresh(1)
    assert amp.parameters[Symbol("control_5")].value > before


def test_pedal_and_footswitch_on_a_control_that_vanished_do_nothing(v3_system: SystemFixture, amp: Plugin) -> None:
    handler, hw = v3_system.handler, v3_system.hw
    knob, switch = amp.parameters[Symbol("control_4")], amp.parameters[Symbol("control_5")]
    pedal, footswitch = _add_pedal(v3_system, external=False), hw.footswitches[0]
    knob.binding = "0:75"
    switch.binding = next(k for k, v in hw.controllers.items() if v is footswitch)
    handler.bind_current_pedalboard()
    _load(v3_system, CENTAUR)
    hw.midiout.send_message.reset_mock()

    handler.handle(AnalogEvent(controller=pedal, raw_value=1023, midi_value=127))
    handler.handle(SwitchEvent(controller=footswitch, kind=SwitchEventKind.PRESS, timestamp=0.0))
    assert (knob.value, switch.value) == (0.5, 0.5)
    hw.midiout.send_message.assert_not_called()

    _load(v3_system, AMP_5153)
    handler.handle(AnalogEvent(controller=pedal, raw_value=1023, midi_value=127))
    handler.handle(SwitchEvent(controller=footswitch, kind=SwitchEventKind.PRESS, timestamp=0.0))
    assert knob.value == 1.0 and switch.value != 0.5


def test_main_screen_names_follow_the_model(v3_system: SystemFixture, amp: Plugin, snapshot) -> None:
    lcd = v3_system.handler.lcd
    lcd.draw_main_panel()
    twins = json.dumps({"controls": [{"name": "Gain", "min": 0, "max": 10}, {"name": "Gain", "min": 0, "max": 10}]})
    _load(v3_system, twins)
    first, second = _bind(v3_system, 1, "control_1"), _bind(v3_system, 2, "control_2")
    lcd.main_panel.sel_widget(lcd.w_plugins[0])
    v3_system.handler.poll_lcd_updates()
    snapshot("twins")

    _load(v3_system, RIVERA)
    assert lcd.main_panel.sel_ref is lcd.w_plugins[0]
    snapshot("rivera")
    assert first.parameter is amp.parameters[Symbol("control_1")]
    assert second.parameter is amp.parameters[Symbol("control_2")]


def test_only_the_reading_changes(v3_system: SystemFixture, amp: Plugin) -> None:
    knob = amp.parameters[Symbol("control_1")]
    _load(v3_system, AMP_5153)
    v3_system.ws_bridge.inject("param_set /graph/amp control_1 0.65")
    v3_system.handler.poll_ws_messages()
    assert (knob.name, knob.format(knob.value), knob.value) == ("Gain", "6.5", 0.65)

    voices = {"name": "Voice", "positions": ["Dark", "Flat", "Bright"]}
    _load(v3_system, json.dumps({"controls": [voices]}))
    window = _open_window(v3_system)
    row = next(r for r in window._list_rows if r.symbol == "control_1")
    seen = []
    for rotation in (-5, 1, 1):
        row.on_encoder_rotation(rotation)
        seen.append(row._discrete_label(knob, knob.value))
    assert seen == ["Dark", "Flat", "Bright"]
    assert knob.value == 1.0

    _load(v3_system, CAPTURE)
    assert (knob.name, knob.type, knob.unused) == ("Control 1", Type.DEFAULT, True)


@pytest.mark.parametrize("value", ['{"contr', '{"controls": [{"name": "Gain"}]}'], ids=["cut short", "no range"])
def test_unreadable_controls_are_ignored(value: str) -> None:
    assert patch_extra_data(PARAMETRIC_AMP_URI, CONTROLS, value) is None

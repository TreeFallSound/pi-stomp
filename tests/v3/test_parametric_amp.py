from __future__ import annotations

from common.parameter import BYPASS_SYMBOL, Parameter, PortInfo, Symbol
from modalapi.plugin import Plugin
from modalapi.port_descriptions import PORT_DESCRIPTIONS_URI
from plugins.customization import lookup
from plugins.nam import PARAMETRIC_AMP_URI
from tests.types import SystemFixture
from uilib.misc import InputEvent


def _port(symbol: str, name: str) -> PortInfo:
    return {"symbol": symbol, "name": name, "ranges": {"minimum": 0.0, "maximum": 1.0, "default": 0.5}}


def test_looks_like_a_nam_player(v3_system: SystemFixture, snapshot) -> None:
    ports = [_port(":bypass", "bypass"), _port("input_level", "Input Lvl"), _port("output_level", "Output Lvl")]
    ports += [_port("quality_scale", "Quality"), _port("control_1", "Control 1")]
    params = {Symbol(p["symbol"]): Parameter(p, 0.5, None, "amp") for p in ports}
    params[BYPASS_SYMBOL].reconcile(0.0)
    customization = lookup(PARAMETRIC_AMP_URI)
    plugin = Plugin("amp", params, {}, "Simulator", uri=PARAMETRIC_AMP_URI, customization=customization)
    handler, lcd = v3_system.handler, v3_system.handler.lcd
    assert handler.current
    handler.current.pedalboard.plugins = [plugin]
    handler.current.pedalboard.connections = []
    lcd.link_data(handler.pedalboard_list, handler.current, v3_system.hw.footswitches)

    v3_system.ws_bridge.inject(f"patch_set /graph/amp 1 {PARAMETRIC_AMP_URI}#model p /u/NAM Models/Rivera KR7.nam")
    described = '{"control_1": {"name": "Treble", "min": 1, "max": 10}, "quality_scale": null}'
    v3_system.ws_bridge.inject(f"patch_set /graph/amp 1 {PORT_DESCRIPTIONS_URI} s {described}")
    handler.poll_ws_messages()
    lcd.draw_main_panel()
    lcd.main_panel.sel_widget(lcd.w_plugins[0])
    lcd.main_panel.input_event(InputEvent.LONG_CLICK)
    handler.poll_lcd_updates()
    snapshot("window")

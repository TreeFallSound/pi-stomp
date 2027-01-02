import numpy as np
import pytest

from common.parameter import BYPASS_SYMBOL, Parameter, Symbol
from modalapi.plugin import Plugin
from plugins import lookup
from plugins.eq.curve import CurveCache
from plugins.eq.parametric import GainSelectable, ParametricEqPanel
from plugins.fil4.band_spec import BAND_SPECS
from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click
from tests.v3.test_eq_panel import nav, open_eq, tweak

FIL4 = "http://gareus.org/oss/lv2/fil4#stereo"
DISTRHO = "urn:distrho:a-eq"
ZAM = "urn:zamaudio:ZamEQ2"
CALF = "http://calf.sourceforge.net/plugins/Equalizer5Band"
RKR = "http://rakarrack.sourceforge.net/effects.html#eqp"
TAP = "http://moddevices.com/plugins/tap/eq"
TAP_BW = "http://moddevices.com/plugins/tap/eqbw"


def open_registered(system: SystemFixture, uri: str, ports: dict[str, tuple[float, float, float]]) -> tuple[Plugin, ParametricEqPanel]:
    """Open the panel registered for *uri*, on a plugin with only these ports."""
    values = {BYPASS_SYMBOL: (0.0, 0.0, 1.0)} | {Symbol(name): port for name, port in ports.items()}
    params = {
        symbol: Parameter(
            {"shortName": symbol, "symbol": symbol, "ranges": {"minimum": lo, "maximum": hi}}, value, None, "eq"
        )
        for symbol, (value, lo, hi) in values.items()
    }
    plugin = Plugin("eq", params, {}, "Filter", uri=uri, customization=lookup(uri))
    assert plugin.panel_cls is not None
    system.handler.show_fullscreen_panel(plugin, plugin.panel_cls)
    system.handler.poll_lcd_updates()
    panel = system.handler.lcd.pstack.current
    assert isinstance(panel, ParametricEqPanel)
    return plugin, panel


@pytest.mark.parametrize(
    "uri, symbol, port, extents, db",
    [
        # dB measured by running the installed plugins on noise.
        (FIL4, "gain", -6.0, (-18.0, 18.0), -6.0),
        (DISTRHO, "master", 20.0, (-20.0, 20.0), 20.0),
        (ZAM, "master", -12.0, (-12.0, 12.0), -12.0),
        (CALF, "level_out", 0.5, (0.01, 5.0), -6.02),
        (CALF, "level_out", 5.0, (0.01, 5.0), 13.98),
        (RKR, "GAIN", -64.0, (-64.0, 63.0), -26.02),
        (RKR, "GAIN", 0.0, (-64.0, 63.0), -2.83),
        (RKR, "GAIN", 63.0, (-64.0, 63.0), 20.0),
    ],
)
def test_reads_the_plugins_own_output_gain(
    v3_system: SystemFixture, uri: str, symbol: str, port: float, extents: tuple[float, float], db: float
):
    _, panel = open_registered(v3_system, uri, {symbol: (port, *extents)})
    assert panel.snapshot_state().global_gain_db == pytest.approx(db, abs=0.01)
    assert any(isinstance(w, GainSelectable) for w in panel.sel_list)


@pytest.mark.parametrize("uri", [TAP, TAP_BW])
def test_no_gain_step_without_an_output_gain(v3_system: SystemFixture, uri: str):
    _, panel = open_registered(v3_system, uri, {})
    assert not any(isinstance(w, GainSelectable) for w in panel.sel_list)


def test_gain_carries_the_curve_and_handles(v3_system: SystemFixture, nav_handler, snapshot):
    handler = v3_system.handler
    plugin = open_eq(v3_system)
    nav(nav_handler, 2)  # B1
    nav_click(handler)
    for _ in range(20):
        tweak(handler, 1, 1)
    nav(nav_handler, len(BAND_SPECS) - 2)
    handler.poll_lcd_updates()
    snapshot("selected")

    for _ in range(20):
        tweak(handler, 1, -1)
    handler.poll_lcd_updates()
    snapshot("turned_down")
    assert v3_system.ws_bridge.sent_values_for(plugin.instance_id, "gain")[-1] == pytest.approx(-5.7, abs=0.15)

    nav(nav_handler, 2 - len(BAND_SPECS))
    handler.poll_lcd_updates()
    snapshot("back_on_a_band")


def test_gain_past_the_graph_stays_on_its_edge(v3_system: SystemFixture, nav_handler, snapshot):
    _, panel = open_registered(v3_system, CALF, {"level_out": (0.01, 0.01, 5.0)})
    panel.sel_widget(next(w for w in panel.sel_list if isinstance(w, GainSelectable)))
    v3_system.handler.poll_lcd_updates()
    snapshot("minus_40_db")


@pytest.mark.parametrize("uri", [FIL4, DISTRHO, ZAM, CALF, RKR, TAP, TAP_BW])
def test_holding_reset_flattens_and_clicking_it_restores(v3_system: SystemFixture, uri: str):
    handler = v3_system.handler
    _, panel = open_registered(v3_system, uri, {})
    bands = panel.bands
    handler.hide_fullscreen_panel()

    ports: dict[str, tuple[float, float, float]] = {}
    for band in bands:
        ports[band.freq_sym] = (band.freq_max / 2, band.freq_min, band.freq_max)
        if band.q_sym is not None:
            ports[band.q_sym] = (band.q_max / 2, band.q_min, band.q_max)
        if band.enable_sym is not None:
            ports[band.enable_sym] = (1.0, 0.0, 1.0)
        if band.gain_sym is not None:
            boost = panel._port_value_for_band_param(band, "gain_db", 6.0)
            ports[band.gain_sym] = (boost, -64.0, 64.0)
    if panel.gain_sym is not None:
        ports[panel.gain_sym] = (panel._output_gain_port_value(-6.0), -64.0, 64.0)
    plugin, panel = open_registered(v3_system, uri, ports)
    shaped = {symbol: p.value for symbol, p in plugin.parameters.items()}
    plugin.pedalboard_snapshot = dict(shaped)

    def loudest() -> float:
        return float(np.abs(CurveCache().compute(bands, panel.snapshot_state())).max())

    assert loudest() > 3.0
    panel.sel_widget(panel._btn_reset)
    nav_click(handler, long=True)
    handler.poll_lcd_updates()
    assert loudest() < 0.1
    for band in bands:
        for symbol in (band.freq_sym, band.q_sym):
            assert symbol is None or plugin.parameters[symbol].value == shaped[symbol]

    nav_click(handler)
    assert {symbol: p.value for symbol, p in plugin.parameters.items()} == shaped


def test_reset_says_what_holding_it_does(v3_system: SystemFixture, snapshot):
    _, panel = open_registered(v3_system, FIL4, {})
    panel.sel_widget(panel._btn_reset)
    v3_system.handler.poll_lcd_updates()
    snapshot("reset")

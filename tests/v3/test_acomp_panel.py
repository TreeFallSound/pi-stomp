"""Snapshot sagas for the DISTRHO a-comp compressor panel.

Long-press the compressor tile to open the full-screen panel: transfer graph on
the left, parameter rows on the right, live GR readout below them. Tweak1 edits
the selected row; Tweak2 is always threshold; Tweak3/Volume is always ratio.

The fake plugin has no instance_number, so the JACK GR-meter subprocess is not
spawned. The meter-rendering saga injects a fake ``GrReading`` instead.

To regenerate snapshots after intentional UI changes:
    uv run pytest tests/v3/test_acomp_panel.py --snapshot-update
"""

from __future__ import annotations

from typing import cast

from modalapi.parameter import Parameter
from modalapi.plugin import Plugin
from pistomp.compmeter.client import GrMeterClient
from pistomp.compmeter.engine import GrReading
from pistomp.controller import Controller
from pistomp.input.event import EncoderEvent
from plugins.acomp import ACOMP_URI
from plugins.compressor_base import CompressorPanel
from plugins.customization import lookup
from plugins.mda_dynamics import MDA_DYNAMICS_URI
from plugins.mda_dynamics.panel import MdaDynamicsPanel
from plugins.zamcomp import ZAMCOMP_URI
from plugins.zamcomp.panel import ZamCompPanel
from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click
from uilib.misc import InputEvent
from common.parameter import BYPASS_SYMBOL, PortInfo, Symbol


class _FakeEnc(Controller):
    def __init__(self, id: int):
        super().__init__(midi_channel=0, midi_CC=None)
        self.id = id


class _FakeMeter:
    def __init__(self, reading: GrReading | None) -> None:
        self.reading = reading

    def get_reading(self) -> GrReading | None:
        return self.reading

    def set_makeup(self, _makeup_db: float) -> None:
        pass

    def stop(self) -> None:
        pass


def _param(
    symbol: Symbol,
    value: float,
    minimum: float,
    maximum: float,
    instance_id: str = "Comp",
    name: str | None = None,
) -> Parameter:
    info: PortInfo = {
        "shortName": name or symbol,
        "symbol": symbol,
        "ranges": {"minimum": minimum, "maximum": maximum},
    }
    return Parameter(info, value, None, instance_id)


def _bypass_param(instance_id: str) -> Parameter:
    info: PortInfo = {"shortName": "bypass", "symbol": ":bypass", "ranges": {"minimum": 0, "maximum": 1}}
    return Parameter(info, False, None, instance_id)


def make_acomp_plugin(instance_id: str = "Comp") -> Plugin:
    params: dict[Symbol, Parameter] = {
        BYPASS_SYMBOL: _bypass_param(instance_id),
        Symbol("thr"): _param(Symbol("thr"), -18.0, -60.0, 0.0, instance_id),
        Symbol("rat"): _param(Symbol("rat"), 4.0, 1.0, 20.0, instance_id),
        Symbol("kn"): _param(Symbol("kn"), 2.0, 0.0, 8.0, instance_id),
        Symbol("mak"): _param(Symbol("mak"), 6.0, 0.0, 30.0, instance_id),
        Symbol("att"): _param(Symbol("att"), 10.0, 0.1, 100.0, instance_id),
        Symbol("rel"): _param(Symbol("rel"), 120.0, 1.0, 2000.0, instance_id),
    }
    plugin = Plugin(instance_id, params, {}, "Dynamics", uri=ACOMP_URI, customization=lookup(ACOMP_URI))
    plugin.pedalboard_snapshot = {
        sym: float(p.value) if p.value is not None else 0.0 for sym, p in params.items()
    }
    return plugin


def make_zamcomp_plugin(instance_id: str = "Zam") -> Plugin:
    params: dict[Symbol, Parameter] = {
        BYPASS_SYMBOL: _bypass_param(instance_id),
        Symbol("thr"): _param(Symbol("thr"), -24.0, -80.0, 0.0, instance_id),
        Symbol("rat"): _param(Symbol("rat"), 4.0, 1.0, 20.0, instance_id),
        Symbol("kn"): _param(Symbol("kn"), 2.0, 0.0, 8.0, instance_id),
        Symbol("mak"): _param(Symbol("mak"), 6.0, 0.0, 30.0, instance_id),
        Symbol("att"): _param(Symbol("att"), 10.0, 0.1, 100.0, instance_id),
        Symbol("rel"): _param(Symbol("rel"), 120.0, 1.0, 500.0, instance_id),
        Symbol("slew"): _param(Symbol("slew"), 20.0, 1.0, 150.0, instance_id, name="Slew"),
        Symbol("sidech"): _param(Symbol("sidech"), 0.0, 0.0, 1.0, instance_id, name="Sidechain"),
    }
    plugin = Plugin(instance_id, params, {}, "Dynamics", uri=ZAMCOMP_URI, customization=lookup(ZAMCOMP_URI))
    plugin.pedalboard_snapshot = {
        sym: float(p.value) if p.value is not None else 0.0 for sym, p in params.items()
    }
    return plugin


def _mda_param(
    symbol: Symbol,
    value: float,
    minimum: float,
    maximum: float,
    unit: str,
    instance_id: str = "Mda",
    name: str | None = None,
) -> Parameter:
    info: PortInfo = {
        "shortName": name or symbol,
        "symbol": symbol,
        "ranges": {"minimum": minimum, "maximum": maximum},
        "units": {"symbol": unit},
    }
    return Parameter(info, value, None, instance_id)


def make_mda_plugin(ratio: float = -12.0, instance_id: str = "Mda") -> Plugin:
    params: dict[Symbol, Parameter] = {
        BYPASS_SYMBOL: _bypass_param(instance_id),
        Symbol("thresh"): _mda_param(Symbol("thresh"), -16.0, -40.0, 0.0, "dB", instance_id, "Thresh"),
        Symbol("ratio"): _mda_param(Symbol("ratio"), ratio, -17.0, 0.5, ":1", instance_id, "Ratio"),
        Symbol("output"): _mda_param(Symbol("output"), 4.0, 0.0, 40.0, "dB", instance_id, "Output"),
        Symbol("attack"): _mda_param(Symbol("attack"), 283.14, 2.0, 1571.0, "ms", instance_id, "Attack"),
        Symbol("release"): _mda_param(Symbol("release"), 864.6, 1.0, 1571.0, "ms", instance_id, "Release"),
        Symbol("limiter"): _mda_param(Symbol("limiter"), 10.0, -20.0, 10.0, "dB", instance_id, "Limiter"),
        Symbol("gate_thr"): _mda_param(Symbol("gate_thr"), -60.0, -60.0, 0.0, "dB", instance_id, "Gate Thr"),
        Symbol("gate_att"): _mda_param(Symbol("gate_att"), 5.0, 5.0, 15782.0, "ms", instance_id, "Gate Att"),
        Symbol("gate_rel"): _mda_param(Symbol("gate_rel"), 173.93, 9.0, 17384.0, "ms", instance_id, "Gate Rel"),
        Symbol("mix"): _mda_param(Symbol("mix"), 100.0, 0.0, 100.0, "%", instance_id, "Mix"),
    }
    plugin = Plugin(instance_id, params, {}, "Dynamics", uri=MDA_DYNAMICS_URI, customization=lookup(MDA_DYNAMICS_URI))
    plugin.pedalboard_snapshot = {
        sym: float(p.value) if p.value is not None else 0.0 for sym, p in params.items()
    }
    return plugin


def _install_and_open(v3_system: SystemFixture, plugin: Plugin, panel_cls) -> Plugin:
    handler = v3_system.handler
    hw = v3_system.hw
    assert handler.current
    handler.current.pedalboard.plugins = [plugin]
    handler.current.pedalboard.connections = []
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()
    handler.show_fullscreen_panel(plugin, panel_cls)
    handler.poll_lcd_updates()
    return plugin


def open_panel(v3_system: SystemFixture) -> Plugin:
    handler = v3_system.handler
    hw = v3_system.hw
    assert handler.current
    plugin = make_acomp_plugin()
    handler.current.pedalboard.plugins = [plugin]
    handler.current.pedalboard.connections = []
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()

    lcd = handler.lcd
    lcd.main_panel.sel_widget(lcd.w_plugins[0])
    lcd.main_panel.input_event(InputEvent.LONG_CLICK)
    handler.poll_lcd_updates()
    return plugin


def current_panel(v3_system: SystemFixture) -> CompressorPanel:
    top = v3_system.handler.lcd.pstack.current
    assert isinstance(top, CompressorPanel)
    return top


def tweak(handler, idx: int, rotations: int) -> bool:
    event = EncoderEvent(controller=_FakeEnc(idx), rotations=rotations)
    return handler.handle(event)


def test_acomp_initial_render(v3_system: SystemFixture, snapshot):
    """Window opens on Thresh: transfer graph, rows, GR readout idle."""
    open_panel(v3_system)
    snapshot()


def test_acomp_nav_cycles_rows(v3_system: SystemFixture, nav_handler, snapshot):
    """Nav moves through the six core rows and the readout follows."""
    handler = v3_system.handler
    open_panel(v3_system)
    snapshot("thresh")

    for label in ("knee", "ratio", "makeup", "attack", "release"):
        nav_handler(1)
        handler.poll_lcd_updates()
        snapshot(label)


def test_acomp_tweak_ratio(v3_system: SystemFixture, nav_handler, snapshot):
    """Nav to Ratio, then Tweak1 changes the ratio — the curve slope changes."""
    handler = v3_system.handler
    plugin = open_panel(v3_system)
    nav_handler(2)  # Thresh -> Knee -> Ratio
    for _ in range(6):
        tweak(handler, 1, 1)
    handler.poll_lcd_updates()
    snapshot()
    assert plugin.parameters[Symbol("rat")].value > 4.0


def test_acomp_hybrid_bindings(v3_system: SystemFixture, nav_handler, snapshot):
    """T1 edits the selected row; T2 is always threshold; T3/Volume is ratio."""
    handler = v3_system.handler
    plugin = open_panel(v3_system)
    nav_handler(4)  # Thresh -> Knee -> Ratio -> Makeup -> Attack
    handler.poll_lcd_updates()
    snapshot("attack_focused")

    att = Symbol("att")
    thr = Symbol("thr")
    rat = Symbol("rat")
    att_before = float(plugin.parameters[att].value)
    tweak(handler, 1, 1)
    handler.poll_lcd_updates()
    assert float(plugin.parameters[att].value) != att_before
    snapshot("attack_tweak1")

    thr_before = float(plugin.parameters[thr].value)
    tweak(handler, 2, 1)
    handler.poll_lcd_updates()
    assert float(plugin.parameters[thr].value) != thr_before
    assert float(plugin.parameters[att].value) != att_before

    rat_before = float(plugin.parameters[rat].value)
    tweak(handler, 3, 1)
    handler.poll_lcd_updates()
    assert float(plugin.parameters[rat].value) != rat_before
    assert v3_system.ws_bridge.sent_values_for(plugin.instance_id, "rat")


def test_acomp_gr_meter_renders(v3_system: SystemFixture, snapshot):
    """A valid GR reading draws the dot, red GR segment and GR readout."""
    handler = v3_system.handler
    open_panel(v3_system)
    panel = current_panel(v3_system)
    reading = GrReading(in_db=-18.0, out_db=-25.4, gr_db=7.4, gr_max_db=7.4, valid=True, ts=1000.0)
    panel._meter = cast(GrMeterClient, _FakeMeter(reading))
    handler.poll_lcd_updates()
    snapshot("gr_7_4db")


def test_acomp_gr_readout_returns_to_dashes_when_idle(v3_system: SystemFixture, monkeypatch):
    """A valid reading that decays to zero eventually idles the numeric GR readout."""
    handler = v3_system.handler
    open_panel(v3_system)
    panel = current_panel(v3_system)
    clock = [100.0]
    monkeypatch.setattr("plugins.compressor_base.time.monotonic", lambda: clock[0])

    class MutableMeter:
        reading = GrReading(in_db=-18.0, out_db=-25.4, gr_db=7.4, gr_max_db=7.4, valid=True, ts=1000.0)

        def get_reading(self) -> GrReading | None:
            return self.reading

        def set_makeup(self, _makeup_db: float) -> None:
            pass

        def stop(self) -> None:
            pass

    meter = MutableMeter()
    panel._meter = cast(GrMeterClient, meter)
    handler.poll_lcd_updates()
    assert panel._gr_readout._gr_db == 7.4

    meter.reading = GrReading(in_db=-18.0, out_db=-24.0, gr_db=0.0, gr_max_db=0.0, valid=True, ts=1001.0)
    for _ in range(80):
        clock[0] += 0.05
        handler.poll_lcd_updates()

    assert panel._gr_readout._gr_db is None
    assert panel._peak_db is None

    meter.reading = GrReading(in_db=-18.0, out_db=-24.0, gr_db=2.0, gr_max_db=2.0, valid=True, ts=1002.0)
    clock[0] += 0.05
    handler.poll_lcd_updates()
    assert panel._gr_readout._gr_db is not None
    assert panel._gr_readout._gr_db > 1.5


def test_acomp_external_bypass_dims_visuals(v3_system: SystemFixture, snapshot):
    """An external bypass (footswitch / mod-UI echo) must dim the panel visuals."""
    plugin = open_panel(v3_system)
    plugin.set_bypass(True)
    v3_system.handler.poll_lcd_updates()
    snapshot("bypassed")
    plugin.set_bypass(False)
    v3_system.handler.poll_lcd_updates()
    snapshot("unbypassed")


def test_acomp_reset_restores_pedalboard(v3_system: SystemFixture, nav_handler, snapshot):
    """Edit via T1/T3, then Nav to Reset and restore the pedalboard snapshot."""
    handler = v3_system.handler
    plugin = open_panel(v3_system)
    att = Symbol("att")
    rat = Symbol("rat")
    att_original = float(plugin.parameters[att].value)
    rat_original = float(plugin.parameters[rat].value)

    nav_handler(4)  # Attack
    tweak(handler, 1, 1)
    tweak(handler, 3, 1)
    handler.poll_lcd_updates()
    assert float(plugin.parameters[att].value) != att_original
    assert float(plugin.parameters[rat].value) != rat_original
    snapshot("edited")

    nav_handler(4)  # Attack -> Release -> Back -> Bypass -> Reset
    handler.poll_lcd_updates()
    snapshot("reset_focused")
    nav_click(handler)
    handler.poll_lcd_updates()
    snapshot("after_reset")

    assert float(plugin.parameters[att].value) == att_original
    assert float(plugin.parameters[rat].value) == rat_original


def test_zamcomp_extras_scroll(v3_system: SystemFixture, nav_handler, snapshot):
    """Extras beyond the six visible rows scroll into view as Nav reaches them."""
    plugin = make_zamcomp_plugin()
    _install_and_open(v3_system, plugin, ZamCompPanel)
    handler = v3_system.handler
    snapshot("opened")

    nav_handler(6)  # Thresh -> ... -> Release -> Slew
    handler.poll_lcd_updates()
    snapshot("slew_focused")

    nav_handler(1)  # Sidech
    handler.poll_lcd_updates()
    snapshot("sidech_focused")


def test_mda_overcompression_ratio_snapshot(v3_system: SystemFixture, nav_handler, snapshot):
    """Overcompression region: signed ratio label and a downward transfer curve."""
    plugin = make_mda_plugin(ratio=-12.0)
    _install_and_open(v3_system, plugin, MdaDynamicsPanel)
    nav_handler(1)  # Thresh -> Ratio
    v3_system.handler.poll_lcd_updates()
    snapshot()


def test_acomp_parameter_dialog_keeps_gr_painting_on_v3(v3_system: SystemFixture, nav_handler, monkeypatch):
    """v3 keeps the full compressor visualization live behind an open parameter dialog."""
    handler = v3_system.handler
    open_panel(v3_system)
    panel = current_panel(v3_system)
    reading = GrReading(in_db=-18.0, out_db=-25.4, gr_db=7.4, gr_max_db=7.4, valid=True, ts=1000.0)
    panel._meter = cast(GrMeterClient, _FakeMeter(reading))

    nav_click(handler)
    handler.poll_lcd_updates()
    assert handler.lcd.pstack.current is not panel

    calls = 0
    original = panel._graph.set_gr

    def counting(gr_db, in_db, valid):
        nonlocal calls
        calls += 1
        original(gr_db, in_db, valid)

    monkeypatch.setattr(panel._graph, "set_gr", counting)
    handler.poll_lcd_updates()
    assert calls >= 1

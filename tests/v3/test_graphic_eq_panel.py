"""Snapshot sagas for the caps-Eq10 graphic EQ full-screen panel.

These tests drive the panel via the public handler entry points
(``show_fullscreen_panel``, ``universal_encoder_select``, ``universal_encoder_sw``)
and capture the LCD frame at each step.

To regenerate snapshots after intentional UI changes:
    uv run pytest tests/v3/test_graphic_eq_panel.py --snapshot-update
"""

from modalapi.parameter import Parameter
from modalapi.plugin import Plugin
from pistomp.controller import Controller
from pistomp.input.event import EncoderEvent
from plugins.capseq10 import CAPSEQ10_URI
from plugins.capseq10.band_spec import BAND_SPECS
from plugins.capseq10.panel import CapsEq10Panel
from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click
from common.parameter import BYPASS_SYMBOL, PortInfo, Symbol


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _FakeEnc(Controller):
    def __init__(self, id: int):
        super().__init__(midi_channel=0, midi_CC=None)
        self.id = id


def _param(
    symbol: str,
    value: float,
    minimum: float = 0.0,
    maximum: float = 1.0,
    instance_id: str = "eq10",
    unit: str | None = None,
) -> Parameter:
    info: PortInfo = {"shortName": symbol, "symbol": symbol, "ranges": {"minimum": minimum, "maximum": maximum}}
    if unit is not None:
        info["units"] = {"symbol": unit}
    return Parameter(info, value, None, instance_id)


def make_capseq10_plugin(instance_id: str = "eq10") -> Plugin:
    """Build a Plugin instance mirroring caps-Eq10's port layout.

    All bands start at 0 dB (enabled), gain range -48..+24 dB.
    """
    params: dict[Symbol, Parameter] = {}

    bypass_info: PortInfo = {"shortName": "bypass", "symbol": ":bypass", "ranges": {"minimum": 0, "maximum": 1}}
    params[BYPASS_SYMBOL] = Parameter(bypass_info, False, None, instance_id)
    params[Symbol("enable")] = _param("enable", 1.0, instance_id=instance_id)

    for b in BAND_SPECS:
        params[b.gain_sym] = _param(b.gain_sym, 0.0, b.gain_min, b.gain_max, instance_id=instance_id, unit="dB")

    plugin = Plugin(instance_id, params, {}, "EQ", uri=CAPSEQ10_URI)
    plugin.pedalboard_snapshot = {
        sym: float(p.value) if p.value is not None else 0.0
        for sym, p in params.items()
    }
    return plugin


def open_eq(v3_system: SystemFixture) -> Plugin:
    """Install a caps-Eq10 plugin and open the graphic EQ panel for it."""
    handler = v3_system.handler
    hw = v3_system.hw

    assert handler.current
    plugin = make_capseq10_plugin()
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()

    handler.show_fullscreen_panel(plugin, CapsEq10Panel)
    handler.poll_lcd_updates()
    return plugin


def nav(nav_handler, steps: int) -> None:
    direction = 1 if steps > 0 else -1
    for _ in range(abs(steps)):
        nav_handler(direction)


def tweak(handler, idx: int, rotations: int) -> bool:
    event = EncoderEvent(controller=_FakeEnc(idx), rotations=rotations)
    return handler.handle(event)


def short_press(handler) -> None:
    nav_click(handler)


def long_press(handler) -> None:
    nav_click(handler, long=True)


# ---------------------------------------------------------------------------
# Saga 1 — initial render
# ---------------------------------------------------------------------------


def test_initial_render(v3_system: SystemFixture, snapshot):
    """Panel opens with first band selected, all bars at 0 dB."""
    open_eq(v3_system)
    snapshot("opened")


# ---------------------------------------------------------------------------
# Saga 2 — nav cycles bands and readout follows
# ---------------------------------------------------------------------------


def test_nav_cycles_bands(v3_system: SystemFixture, nav_handler, snapshot):
    """Forward-nav through every band; the halo + readout must follow."""
    handler = v3_system.handler
    open_eq(v3_system)
    snapshot(BAND_SPECS[0].name)

    for band in BAND_SPECS[1:]:
        nav(nav_handler, 1)
        handler.poll_lcd_updates()
        snapshot(band.name)


# ---------------------------------------------------------------------------
# Saga 3 — tweak gain on a band, bar moves live
# ---------------------------------------------------------------------------


def test_tweak_gain(v3_system: SystemFixture, nav_handler, snapshot):
    """Nav to a band, boost gain, then cut — bar height and readout update."""
    handler = v3_system.handler
    plugin = open_eq(v3_system)

    # Nav to band at index 3 (250 Hz)
    nav(nav_handler, 3)
    handler.poll_lcd_updates()
    snapshot("band_selected")

    # Boost +12 dB (24 ticks at +0.5 dB each)
    for _ in range(24):
        tweak(handler, 1, 1)
    handler.poll_lcd_updates()
    snapshot("boosted")

    # Cut -18 dB (36 ticks at -0.5 dB each) — past the boost to verify negative
    for _ in range(36):
        tweak(handler, 1, -1)
    handler.poll_lcd_updates()
    snapshot("cut")

    sent = v3_system.ws_bridge.sent_values_for(plugin.instance_id, "band250hz")
    assert len(sent) > 0
    assert sent[-1] < 0.0


# ---------------------------------------------------------------------------
# Saga 4 — bypass button: nav → highlight → press → dim bars
# ---------------------------------------------------------------------------


def test_bypass_button_saga(v3_system: SystemFixture, nav_handler, snapshot):
    """Nav to Bypass chrome, short-press to bypass, again to re-enable."""
    handler = v3_system.handler
    plugin = open_eq(v3_system)

    # Boost a band so bars are visible for the dim check
    nav(nav_handler, 2)
    for _ in range(12):
        tweak(handler, 1, 1)
    handler.poll_lcd_updates()
    snapshot("active_pre_bypass")

    # Nav past remaining bands to Bypass (7 bands + Back + Bypass = 9 steps)
    nav(nav_handler, 9)
    handler.poll_lcd_updates()
    snapshot("bypass_focused")

    short_press(handler)
    handler.poll_lcd_updates()
    snapshot("bypassed")

    assert plugin.is_bypassed()

    short_press(handler)
    handler.poll_lcd_updates()
    snapshot("re_enabled")

    assert not plugin.is_bypassed()


# ---------------------------------------------------------------------------
# Saga 5 — Reset restores pedalboard-saved values
# ---------------------------------------------------------------------------


def test_reset_restores_pedalboard(v3_system: SystemFixture, nav_handler, snapshot):
    """Tweak a band, then Reset; final state should match opened baseline."""
    handler = v3_system.handler
    open_eq(v3_system)
    snapshot("opened")

    nav(nav_handler, 4)
    for _ in range(16):
        tweak(handler, 1, 1)
    handler.poll_lcd_updates()
    snapshot("after_tweak")

    # Nav to Reset: after band 4, remaining bands + Back + Bypass + Reset
    nav(nav_handler, 8)
    handler.poll_lcd_updates()
    snapshot("reset_focused")

    short_press(handler)
    handler.poll_lcd_updates()
    snapshot("after_reset")


# ---------------------------------------------------------------------------
# Saga 6 — long-press resets a single band to pedalboard snapshot
# ---------------------------------------------------------------------------


def test_long_press_resets_band(v3_system: SystemFixture, nav_handler, snapshot):
    """Long-press on a band resets its gain to the pedalboard snapshot."""
    handler = v3_system.handler
    plugin = open_eq(v3_system)

    # Boost band 0
    for _ in range(20):
        tweak(handler, 1, 1)
    handler.poll_lcd_updates()
    snapshot("boosted")

    # Long-press to reset
    long_press(handler)
    handler.poll_lcd_updates()
    snapshot("after_long_reset")

    sent = v3_system.ws_bridge.sent_values_for(plugin.instance_id, BAND_SPECS[0].gain_sym)
    assert sent[-1] == 0.0


# ---------------------------------------------------------------------------
# Saga 7 — Tweak2 is consumed no-op; Tweak3 has no band role, so it always
# reaches the volume encoder
# ---------------------------------------------------------------------------


def test_tweak2_noop_tweak3_volume(v3_system: SystemFixture, nav_handler):
    """Graphic EQ claims only gain (Tweak1) and absorbs Tweak2; Tweak3 has no
    band role, so it falls through to volume whether or not a band is selected."""
    handler = v3_system.handler
    open_eq(v3_system)

    def _lcd_consumes(enc_id: int) -> bool:
        event = EncoderEvent(controller=_FakeEnc(enc_id), rotations=1)
        return handler.lcd.handle(event)

    # Band selected: gain edited, Tweak2 absorbed, Tweak3 falls through.
    assert _lcd_consumes(1) is True
    assert _lcd_consumes(2) is True
    assert _lcd_consumes(3) is False

    # Chrome focused: Tweak1 now absorbs (no band), Tweak2/3 unchanged.
    nav(nav_handler, 10)
    assert _lcd_consumes(3) is False
    assert _lcd_consumes(1) is True
    assert _lcd_consumes(2) is True


def test_holding_reset_flattens_and_clicking_it_restores(v3_system: SystemFixture, snapshot):
    handler = v3_system.handler
    plugin = open_eq(v3_system)
    for band in BAND_SPECS:
        plugin.set_param_value(band.gain_sym, 6.0)
    plugin.pedalboard_snapshot = {symbol: p.value for symbol, p in plugin.parameters.items()}
    panel = handler.lcd.pstack.current
    assert isinstance(panel, CapsEq10Panel)
    panel.sel_widget(panel._btn_reset)

    nav_click(handler, long=True)
    handler.poll_lcd_updates()
    assert {plugin.parameters[band.gain_sym].value for band in BAND_SPECS} == {0.0}
    snapshot("flat")

    nav_click(handler)
    assert {plugin.parameters[band.gain_sym].value for band in BAND_SPECS} == {6.0}

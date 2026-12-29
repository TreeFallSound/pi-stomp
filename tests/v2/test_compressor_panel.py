"""NAV-only (v2, no Tweak encoders) coverage for the a-comp compressor panel.

The parameter rows are Nav selectables with their own symbol_for; CLICK opens
the formatted Parameterdialog and LONG_CLICK resets the selected row.
"""

from __future__ import annotations

from typing import cast

import pygame

from pistomp.compmeter.client import GrMeterClient
from pistomp.compmeter.engine import GrReading
from uilib.parameterdialog import Parameterdialog
from common.parameter import Symbol

from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click
from tests.v3.test_acomp_panel import _FakeMeter, current_panel, open_panel


def current_dialog(v2_system: SystemFixture) -> Parameterdialog | None:
    top = v2_system.handler.lcd.pstack.current
    return top if isinstance(top, Parameterdialog) else None


def test_acomp_nav_only_initial_render(v2_system: SystemFixture, snapshot):
    open_panel(v2_system)
    snapshot("opened")


def test_acomp_nav_only_edits_ratio(v2_system: SystemFixture, nav_handler, snapshot):
    """NAV to Ratio, CLICK opens its dialog, NAV rotates, CLICK closes."""
    handler = v2_system.handler
    plugin = open_panel(v2_system)

    nav_handler(2)  # Thresh -> Knee -> Ratio
    handler.poll_lcd_updates()
    snapshot("ratio_focused")

    nav_click(handler)
    handler.poll_lcd_updates()
    assert current_dialog(v2_system) is not None
    snapshot("ratio_dialog_open")

    nav_handler(6)
    handler.poll_lcd_updates()
    dialog = current_dialog(v2_system)
    assert dialog is not None
    surface = handler.lcd.pstack.surface
    assert surface is not None
    before = pygame.image.tobytes(surface, "RGB")
    dialog.refresh()
    handler.poll_lcd_updates()
    assert pygame.image.tobytes(surface, "RGB") == before
    snapshot("ratio_dialog_edited")

    nav_click(handler)
    handler.poll_lcd_updates()
    assert current_dialog(v2_system) is None
    snapshot("ratio_dialog_closed")

    sent = v2_system.ws_bridge.sent_values_for(plugin.instance_id, "rat")
    assert len(sent) > 0


def test_acomp_nav_only_longpress_resets(v2_system: SystemFixture, nav_handler, snapshot):
    handler = v2_system.handler
    plugin = open_panel(v2_system)

    nav_click(handler)  # focus is Thresh by default; open its dialog
    handler.poll_lcd_updates()
    nav_handler(6)
    handler.poll_lcd_updates()
    nav_click(handler)  # close, commit
    handler.poll_lcd_updates()
    snapshot("thr_edited")

    nav_click(handler, long=True)
    handler.poll_lcd_updates()
    snapshot("thr_reset")

    sent = v2_system.ws_bridge.sent_values_for(plugin.instance_id, "thr")
    assert sent[-1] == -18.0


def test_acomp_parameter_dialog_freezes_gr_painting_but_meter_keeps_running(
    v2_system: SystemFixture, monkeypatch
):
    """A dialog above the compressor freezes GR painting; the meter keeps sampling and renders on return."""
    handler = v2_system.handler
    open_panel(v2_system)
    panel = current_panel(v2_system)
    reading = GrReading(in_db=-18.0, out_db=-25.4, gr_db=7.4, gr_max_db=7.4, valid=True, ts=1000.0)
    panel._meter = cast(GrMeterClient, _FakeMeter(reading))

    nav_click(handler)
    handler.poll_lcd_updates()
    assert current_dialog(v2_system) is not None

    calls = 0
    original = panel._graph.set_gr

    def counting(gr_db, in_db, valid):
        nonlocal calls
        calls += 1
        original(gr_db, in_db, valid)

    monkeypatch.setattr(panel._graph, "set_gr", counting)
    handler.poll_lcd_updates()
    handler.poll_lcd_updates()
    assert calls == 0

    nav_click(handler)
    handler.poll_lcd_updates()
    assert current_dialog(v2_system) is None
    assert calls >= 1


def test_acomp_parameter_dialog_pauses_visual_updates_on_v2(v2_system: SystemFixture, monkeypatch):
    """v2 skips background compressor repaints while a dialog is up; widgets catch up on return."""
    handler = v2_system.handler
    open_panel(v2_system)
    panel = current_panel(v2_system)
    makeup: list[float] = []

    class FakeMeter:
        def get_reading(self):
            return None

        def set_makeup(self, value: float) -> None:
            makeup.append(value)

        def stop(self) -> None:
            pass

    panel._meter = cast(GrMeterClient, FakeMeter())
    nav_click(handler)
    handler.poll_lcd_updates()
    assert current_dialog(v2_system) is not None

    graph_calls = 0
    original_curve = panel._graph.set_curve

    def counting_curve(curve):
        nonlocal graph_calls
        graph_calls += 1
        original_curve(curve)

    monkeypatch.setattr(panel._graph, "set_curve", counting_curve)
    curve_before = panel._curve
    param = panel.plugin.parameters[Symbol("thr")]
    param.preview(-24.0)
    handler.poll_lcd_updates()
    assert panel._curve is not curve_before
    assert graph_calls == 0
    assert makeup

    nav_click(handler)
    handler.poll_lcd_updates()
    assert current_dialog(v2_system) is None
    assert graph_calls == 1

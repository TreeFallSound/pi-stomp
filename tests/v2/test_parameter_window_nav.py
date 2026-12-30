"""NAV-only (v2, no Tweak encoders) coverage for ``ParameterWindow``'s pinned
arc rings, exercised via caps_noisegate — the pinned plugin with a snapshot suite.

Single, generic (no-role) SelectionEditEffect on enc1: CLICK opens the
dialog for whichever slot is focused directly, no submenu.
"""

from __future__ import annotations

from uilib.parameterdialog import Parameterdialog
from plugins.single_value_window import SingleValueWindow
from tests.v3.test_single_value_editor import make_single, open_single

from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click
from tests.v3.test_caps_noisegate_menu import open_menu


def test_v2_direct_entry_edit_close_reset_bypass_and_back(v2_system, make_plugin, nav_handler):
    plugin, param = make_single(make_plugin, minimum=0, maximum=100, value=40)
    handler = v2_system.handler
    window = open_single(v2_system, plugin)
    assert isinstance(window, SingleValueWindow)
    assert v2_system.ws_bridge.sent_values_for("single", "value") == []

    nav_click(handler)
    assert isinstance(handler.lcd.pstack.current, Parameterdialog)
    nav_handler(3)
    assert param.value > 40
    edited = param.value
    nav_click(handler)
    assert handler.lcd.pstack.current is window
    assert param.value == edited

    nav_handler(2)
    nav_click(handler)
    assert plugin.is_bypassed()
    nav_handler(1)
    nav_click(handler)
    handler.poll_lcd_updates()
    assert param.value == 40
    assert v2_system.ws_bridge.sent_values_for("single", "value")[-1] == 40
    assert plugin.is_bypassed()
    nav_handler(-2)
    nav_click(handler)
    handler.poll_lcd_updates()
    assert handler.lcd.pstack.current is handler.lcd.main_panel


def current_dialog(v2_system: SystemFixture) -> Parameterdialog | None:
    top = v2_system.handler.lcd.pstack.current
    return top if isinstance(top, Parameterdialog) else None


def test_noisegate_nav_only_initial_render(v2_system: SystemFixture, snapshot):
    open_menu(v2_system)
    snapshot("opened")


def test_noisegate_nav_only_edits_open(v2_system: SystemFixture, nav_handler, snapshot):
    """First slot (Open) is focused at open; CLICK opens its dialog directly."""
    handler = v2_system.handler
    plugin = open_menu(v2_system)

    nav_click(handler)
    handler.poll_lcd_updates()
    assert current_dialog(v2_system) is not None
    snapshot("open_dialog_open")

    nav_handler(8)
    handler.poll_lcd_updates()
    snapshot("open_dialog_edited")

    nav_click(handler)
    handler.poll_lcd_updates()
    assert current_dialog(v2_system) is None
    snapshot("open_dialog_closed")

    sent = v2_system.ws_bridge.sent_values_for(plugin.instance_id, "open")
    assert len(sent) > 0


def test_noisegate_nav_only_longpress_resets(v2_system: SystemFixture, nav_handler, snapshot):
    handler = v2_system.handler
    plugin = open_menu(v2_system)

    nav_click(handler)
    handler.poll_lcd_updates()
    nav_handler(8)
    handler.poll_lcd_updates()
    nav_click(handler)
    handler.poll_lcd_updates()
    snapshot("open_edited")

    nav_click(handler, long=True)
    handler.poll_lcd_updates()
    snapshot("open_reset")

    sent = v2_system.ws_bridge.sent_values_for(plugin.instance_id, "open")
    assert sent[-1] == -45.0

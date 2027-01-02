"""Preset management — pure handler logic, no hardware-specific navigation."""

import json
import os
from unittest.mock import MagicMock

from modalapi.modhandler import Modhandler
from tests.types import SystemFixture


def title_snapshot(handler: Modhandler) -> str:
    assert handler.lcd.w_preset is not None
    return handler.lcd.w_preset.text


def test_board_loads_with_empty_snapshot_list(modhandler_system: SystemFixture):
    """A restarted mod-ui lists no snapshots for a board mod-host still holds."""
    handler = modhandler_system.handler
    modhandler_system.mock_get.side_effect = lambda url, **kwargs: MagicMock(status_code=200, text="{}")

    handler.set_current_pedalboard(handler.pedalboards["/path/to/new.pedalboard"])

    assert title_snapshot(handler) == ""

    modhandler_system.ws_bridge.inject("pedal_snapshot 0 Default")
    handler.poll_ws_messages()

    assert title_snapshot(handler) == "Default"


def test_loading_end_names_another_boards_snapshot(modhandler_system: SystemFixture):
    """During rapid loads, loading_end can arrive for a board other than the one last.json names."""
    handler = modhandler_system.handler
    monitor = handler.last_json_monitor
    monitor.check_for_change()

    modhandler_system.ws_bridge.inject("loading_end 5")
    with open(monitor.path, "w") as f:
        json.dump({"pedalboard": "/path/to/rig.pedalboard"}, f)
    os.utime(monitor.path, (2_000_000_000, 2_000_000_000))
    handler.poll_modui_changes()

    assert title_snapshot(handler) == ""

    modhandler_system.ws_bridge.inject("pedal_snapshot 1 Lead")
    handler.poll_ws_messages()

    assert title_snapshot(handler) == "Lead"


def test_preset_incr_and_change(modhandler_system: SystemFixture, get_urls):
    """preset_incr_and_change() advances from index 0 → 1."""
    handler = modhandler_system.handler
    mock_get = modhandler_system.mock_get

    handler.preset_incr_and_change()

    assert handler.current
    assert any("snapshot/load?id=1" in u for u in get_urls(mock_get))
    assert handler.current.preset_index == 1


def test_preset_set_and_change(modhandler_system: SystemFixture, get_urls):
    """preset_set_and_change(1) loads snapshot index 1 directly."""
    handler = modhandler_system.handler
    mock_get = modhandler_system.mock_get

    handler.preset_set_and_change(1)

    assert any("snapshot/load?id=1" in u for u in get_urls(mock_get))


def test_preset_change_out_of_range(modhandler_system: SystemFixture, get_urls):
    """preset_change() with an invalid index shows a dialog and makes no HTTP call."""
    handler = modhandler_system.handler
    mock_get = modhandler_system.mock_get

    handler.preset_change(99)

    assert not any("snapshot/load" in u for u in get_urls(mock_get))

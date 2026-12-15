"""Pedalboard switching via MOD-UI file-watch and LCD encoder navigation — v3 LCD layout."""

import json
import os
from pathlib import Path
from unittest.mock import MagicMock

from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click


def test_v3_pedalboard_change_via_modui(v3_system: SystemFixture, make_plugin, snapshot):
    """MOD-UI writes last.json → poll_modui_changes() reloads without a load_bundle POST."""
    handler = v3_system.handler
    mock_get = v3_system.mock_get
    mock_post = v3_system.mock_post

    pb2 = handler.pedalboards["/path/to/new.pedalboard"]
    pb2.plugins = [make_plugin("fuzz", category="Distortion")]

    def get_side_effect(url, **kwargs):
        resp = MagicMock()
        resp.status_code = 200
        resp.text = (
            json.dumps({"0": "Default"})
            if "snapshot/list" in url
            else json.dumps({"name": "Default"})
            if "snapshot/name" in url
            else "{}"
        )
        return resp

    mock_get.side_effect = get_side_effect

    last_json = Path(handler.data_dir) / "last.json"
    last_json.write_text(json.dumps({"pedalboard": "/path/to/new.pedalboard"}))
    os.utime(last_json, (9999, 9999))

    handler.poll_modui_changes()

    post_urls = [c.args[0] for c in mock_post.call_args_list]
    assert not any("load_bundle" in u for u in post_urls)
    assert handler.current
    assert handler.current.pedalboard.title == "New Rig"
    snapshot()


def test_v3_pedalboard_change_via_lcd(v3_system: SystemFixture, nav_handler, make_plugin, snapshot, get_urls):
    """Encoder selects the second board → POST load_bundle fires, MOD-UI confirms via last.json."""
    handler = v3_system.handler
    mock_get = v3_system.mock_get
    mock_post = v3_system.mock_post

    handler.pedalboards["/path/to/new.pedalboard"].plugins = [make_plugin("fuzz")]

    nav_handler(1)
    nav_click(handler)
    nav_handler(1)
    nav_click(handler)

    assert any("pedalboard/load_bundle" in u for u in get_urls(mock_post))
    assert any("reset" in u for u in get_urls(mock_get))

    def get_side_effect(url, **kwargs):
        resp = MagicMock()
        resp.status_code = 200
        resp.text = (
            json.dumps({"0": "Default"})
            if "snapshot/list" in url
            else json.dumps({"name": "Default"})
            if "snapshot/name" in url
            else "{}"
        )
        return resp

    mock_get.reset_mock()
    mock_get.side_effect = get_side_effect

    last_json = Path(handler.data_dir) / "last.json"
    last_json.write_text(json.dumps({"pedalboard": "/path/to/new.pedalboard"}))
    os.utime(last_json, (9999, 9999))
    handler.poll_modui_changes()

    assert handler.current
    assert handler.current.pedalboard.title == "New Rig"
    snapshot()


def test_v3_pedalboard_selection_menu_shows_all_boards(v3_system: SystemFixture, nav_handler, make_plugin, snapshot):
    """Starting from a loaded pedalboard, open the pedalboard selection menu
    showing 6 boards with distinct titles."""
    handler = v3_system.handler
    hw = v3_system.hw

    titles = ["Blues Rig", "Doom Bass", "Shoegaze", "Ambient Pad", "Metal", "Jazz Clean"]
    from unittest.mock import MagicMock

    for i, title in enumerate(titles):
        pb = MagicMock()
        pb.title = title
        pb.bundle = f"/path/to/pb{i}.pedalboard"
        handler.pedalboards[pb.bundle] = pb
        handler.pedalboard_list.append(pb)

    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()

    # Navigate from wrench to pedalboard title (1 step right)
    nav_handler(1)

    # Click to open the selection menu
    nav_click(handler)
    handler.poll_lcd_updates()

    snapshot()


def _list_side_effect(boards: list[tuple[str, str]]):
    """mock_get side effect where pedalboard/list returns exactly `boards` as (title, bundle)."""

    def side_effect(url, **_kwargs):
        resp = MagicMock()
        resp.status_code = 200
        if "pedalboard/list" in url:
            resp.text = json.dumps([{"title": t, "bundle": b} for t, b in boards])
        elif "snapshot/list" in url:
            resp.text = json.dumps({"0": "Default"})
        elif "snapshot/name" in url:
            resp.text = json.dumps({"name": "Default"})
        else:
            resp.text = "{}"
        return resp

    return side_effect


def test_v3_refetch_for_unknown_bundle_does_not_duplicate_list(v3_system: SystemFixture):
    """last.json naming a board we haven't cached refetches the list. The refetch
    rebuilds it — a board known before must not appear twice afterwards."""
    handler = v3_system.handler

    before = [pb.bundle for pb in handler.pedalboard_list]
    assert before == ["/path/to/rig.pedalboard", "/path/to/new.pedalboard"]

    v3_system.mock_get.side_effect = _list_side_effect(
        [
            ("Integration Rig", "/path/to/rig.pedalboard"),
            ("New Rig", "/path/to/new.pedalboard"),
            ("Restored Rig", "/path/to/restored.pedalboard"),
        ]
    )

    last_json = Path(handler.data_dir) / "last.json"
    last_json.write_text(json.dumps({"pedalboard": "/path/to/restored.pedalboard"}))
    os.utime(last_json, (9999, 9999))

    handler.poll_modui_changes()

    assert handler.current
    assert handler.current.pedalboard.title == "Restored Rig"

    bundles = [pb.bundle for pb in handler.pedalboard_list]
    assert bundles == [
        "/path/to/rig.pedalboard",
        "/path/to/new.pedalboard",
        "/path/to/restored.pedalboard",
    ]
    assert len(handler.pedalboards) == 3


def test_v3_refetch_drops_boards_modui_no_longer_lists(v3_system: SystemFixture):
    """A board deleted in MOD-UI leaves both the dict and the nav list on refetch."""
    handler = v3_system.handler

    v3_system.mock_get.side_effect = _list_side_effect(
        [
            ("Integration Rig", "/path/to/rig.pedalboard"),
        ]
    )

    handler.load_pedalboards()

    assert "/path/to/new.pedalboard" not in handler.pedalboards
    assert [pb.bundle for pb in handler.pedalboard_list] == ["/path/to/rig.pedalboard"]


def test_v3_outbound_ws_suppressed_during_pedalboard_change(v3_system: SystemFixture, make_plugin):
    """While a pedalboard change is in flight, outbound param_set messages are
    dropped — and the LCD does not show a bypass mod-ui never received. No echo
    comes back for a WS bypass, so a local flip here would stand uncorrected."""
    handler = v3_system.handler
    ws_bridge = v3_system.ws_bridge

    # Start with a loaded pedalboard
    old_plugin = make_plugin("old_fuzz", category="Distortion", bypassed=False)
    assert handler.current is not None
    handler.current.pedalboard.plugins = [old_plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, handler.hardware.footswitches)
    handler.lcd.draw_main_panel()
    ws_bridge.sent.clear()

    # Simulate a user tapping the bypass on the old pedalboard while a change is in flight
    handler._is_pedalboard_loading = True
    handler.toggle_plugin_bypass(old_plugin)

    # Nothing sent, and nothing shown: the commit rolls back to the last
    # value mod-ui confirmed.
    assert not old_plugin.is_bypassed()
    assert ws_bridge.sent_values_for("old_fuzz", ":bypass") == []

    # After clearing suppression, the same tap both sends and shows
    handler._is_pedalboard_loading = False
    handler.toggle_plugin_bypass(old_plugin)
    assert old_plugin.is_bypassed()
    assert ws_bridge.sent_values_for("old_fuzz", ":bypass") == [1.0]


def test_v3_loading_start_suppresses_outbound_ws(v3_system: SystemFixture):
    """Receiving loading_start from MOD-UI sets the suppression flag."""
    handler = v3_system.handler
    ws_bridge = v3_system.ws_bridge

    assert not getattr(handler, "_is_pedalboard_loading", False)
    ws_bridge.inject("loading_start 0")
    handler.poll_ws_messages()
    assert handler._is_pedalboard_loading is True


def test_v3_same_bundle_last_json_clears_suppression(v3_system: SystemFixture):
    """last.json can name the bundle that is already current: mod-ui writes it
    during its own start, and again on a save. Neither is a load, and the save
    emits no loading_start/loading_end pair (mod-ui host.py save_pedalboard).
    Nothing is loading, so nothing may suppress outbound sends."""
    handler = v3_system.handler
    assert handler.current

    last_json = Path(handler.data_dir) / "last.json"
    last_json.write_text(json.dumps({"pedalboard": handler.current.pedalboard.bundle}))
    os.utime(last_json, (9999, 9999))

    handler.poll_modui_changes()
    assert handler._is_pedalboard_loading is False


def test_v3_loading_end_clears_suppression(v3_system: SystemFixture):
    """loading_end closes the window loading_start opened. A load that names no
    new bundle never reaches set_current_pedalboard, so nothing else would."""
    handler = v3_system.handler
    ws_bridge = v3_system.ws_bridge

    ws_bridge.inject("loading_start 0")
    ws_bridge.inject("loading_end 1")
    handler.poll_ws_messages()
    assert handler._is_pedalboard_loading is False


def test_v3_set_current_pedalboard_clears_suppression(v3_system: SystemFixture, make_plugin):
    """After set_current_pedalboard completes, suppression is cleared so normal operation resumes."""
    handler = v3_system.handler
    handler._is_pedalboard_loading = True
    assert handler.current is not None

    pb = handler.current.pedalboard
    new_plugin = make_plugin("new_fuzz", category="Distortion", bypassed=False)
    pb.plugins = [new_plugin]

    handler.set_current_pedalboard(pb)

    assert handler._is_pedalboard_loading is False


def test_v3_revert_rebuilds_the_model_from_the_file(v3_system: SystemFixture, make_plugin, get_urls):
    """A revert reloads the same bundle; a plugin added since the last save must not stay on screen."""
    handler = v3_system.handler
    bundle = handler.current.pedalboard.bundle
    saved = [p.instance_id for p in handler.current.pedalboard.plugins]
    handler.current.pedalboard.plugins.append(make_plugin("added"))

    handler.revert_edits()

    assert any(u.endswith("reset") for u in get_urls(v3_system.mock_get))
    assert any("pedalboard/load_bundle" in u for u in get_urls(v3_system.mock_post))

    last_json = Path(handler.data_dir) / "last.json"
    last_json.write_text(json.dumps({"pedalboard": bundle}))
    os.utime(last_json, (9999, 9999))
    handler.poll_modui_changes()

    assert [p.instance_id for p in handler.current.pedalboard.plugins] == saved

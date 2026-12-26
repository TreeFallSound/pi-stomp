"""Unsaved edits, from mod-ui's broadcast to the asterisk's Save and Revert."""

import json
import os
import threading
from pathlib import Path
from unittest.mock import MagicMock

from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click


def _light_and_open_menu(sys: SystemFixture) -> None:
    for raw in ("loading_end 0 My Renamed Rig", "pedalboard_edited 1", "snapshot_edited 1"):
        sys.ws_bridge.inject(raw)
    sys.handler.poll_ws_messages()
    lcd = sys.handler.lcd
    assert lcd.w_edited is not None and lcd.w_edited.lit
    lcd.main_panel.sel_widget(lcd.w_edited)
    nav_click(sys.handler)


def test_save_posts_mod_uis_title_and_the_flags_clear_the_mark(v3_system: SystemFixture):
    handler = v3_system.handler
    posted = threading.Event()
    v3_system.mock_post.side_effect = lambda *_a, **_k: posted.set() or MagicMock(status_code=200)

    _light_and_open_menu(v3_system)
    nav_click(handler)

    assert posted.wait(2)
    call = v3_system.mock_post.call_args
    assert call.args[0].endswith("pedalboard/save")
    assert call.kwargs["data"] == {"asNew": "0", "title": "My Renamed Rig"}

    v3_system.ws_bridge.inject("pedalboard_edited 0")
    v3_system.ws_bridge.inject("snapshot_edited 0")
    handler.poll_ws_messages()
    assert handler.lcd.w_edited is not None and not handler.lcd.w_edited.lit


def test_revert_restores_the_file_and_the_players_snapshot(v3_system: SystemFixture, nav_handler, make_plugin, get_urls):
    handler = v3_system.handler
    saved = [p.instance_id for p in handler.current.pedalboard.plugins]
    handler.current.pedalboard.plugins.append(make_plugin("added"))
    snapshots = MagicMock(status_code=200, text=json.dumps({"0": "Clean", "1": "Lead"}))
    v3_system.mock_get.side_effect = lambda *_a, **_k: snapshots
    handler.load_current_presets()

    _light_and_open_menu(v3_system)
    handler.current.preset_index = 1
    nav_handler(1)
    nav_click(handler)
    assert any(u.endswith("/reset") for u in get_urls(v3_system.mock_get))
    assert any("pedalboard/load_bundle" in u for u in get_urls(v3_system.mock_post))

    v3_system.ws_bridge.inject("loading_end 0 Rig")
    last_json = Path(handler.data_dir) / "last.json"
    last_json.write_text(json.dumps({"pedalboard": handler.current.pedalboard.bundle}))
    os.utime(last_json, (9999, 9999))
    handler.poll_modui_changes()

    assert [p.instance_id for p in handler.current.pedalboard.plugins] == saved
    assert any(u.endswith("snapshot/load?id=1") for u in get_urls(v3_system.mock_get))
    assert handler.current.preset_index == 1
    assert handler.lcd.w_info_msg is not None and handler.lcd.w_info_msg.text == ""


def test_failed_revert_does_not_touch_the_next_load(v3_system: SystemFixture):
    handler = v3_system.handler
    board = handler.current.pedalboard
    v3_system.mock_post.side_effect = lambda *_a, **_k: MagicMock(status_code=500)

    handler.revert_edits()
    v3_system.ws_bridge.inject("loading_end 0 Other")
    handler.poll_ws_messages()

    assert handler.current.pedalboard is board

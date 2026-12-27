import json
import os
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click
from uilib.dialog import ConfirmDialog, MessageDialog


def _light_and_open_menu(sys: SystemFixture) -> None:
    for raw in ("loading_end 0 My Renamed Rig", "pedalboard_edited 1", "snapshot_edited 1"):
        sys.ws_bridge.inject(raw)
    sys.handler.poll_ws_messages()
    lcd = sys.handler.lcd
    assert lcd.w_edited is not None and lcd.w_edited.lit
    lcd.main_panel.sel_widget(lcd.w_edited)
    nav_click(sys.handler)


def test_save_posts_mod_uis_title_and_the_flags_clear_the_mark(v3_system: SystemFixture, nav_handler):
    handler = v3_system.handler
    posted = threading.Event()
    v3_system.mock_post.side_effect = lambda *_a, **_k: posted.set() or MagicMock(status_code=200)

    _light_and_open_menu(v3_system)
    nav_handler(1)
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


def _choose_another(sys: SystemFixture, nav_handler, menu: str, edited: str) -> None:
    """Pick the second row of the board or snapshot menu, with ``edited`` lit."""
    handler, lcd = sys.handler, sys.handler.lcd
    snapshots = MagicMock(status_code=200, text=json.dumps({"0": "Clean", "1": "Lead"}))
    sys.mock_get.side_effect = lambda *_a, **_k: snapshots
    handler.load_current_presets()
    sys.ws_bridge.inject(edited)
    handler.poll_ws_messages()
    lcd.main_panel.sel_widget({"board": lcd.w_pedalboard, "snapshot": lcd.w_preset}[menu])
    nav_click(handler)
    nav_handler(1)
    nav_click(handler)


def _left(sys: SystemFixture, get_urls) -> bool:
    urls = get_urls(sys.mock_post) + get_urls(sys.mock_get)
    return any("load_bundle" in u or "snapshot/load" in u for u in urls)


@pytest.mark.parametrize(
    "menu, edited, status, body, saved",
    [
        ("board", "pedalboard_edited 1", 200, "{}", True),
        ("board", "pedalboard_edited 1", 500, "", False),
        ("snapshot", "snapshot_edited 1", 200, "true", True),
        ("snapshot", "snapshot_edited 1", 200, "false", False),
    ],
)
def test_save_leaves_only_once_saved(
    v3_system: SystemFixture, nav_handler, get_urls, menu, edited, status, body, saved
):
    handler = v3_system.handler
    v3_system.mock_post.side_effect = lambda *_a, **_k: MagicMock(status_code=status, text=body)
    _choose_another(v3_system, nav_handler, menu, edited)
    assert not _left(v3_system, get_urls)
    nav_handler(1)
    nav_click(handler)

    def failed() -> bool:
        return isinstance(handler.lcd.pstack.current, MessageDialog)

    deadline = time.monotonic() + 2
    while not _left(v3_system, get_urls) and not failed() and time.monotonic() < deadline:
        handler.poll_ws_messages()
        time.sleep(0.001)
    assert _left(v3_system, get_urls) is saved
    assert failed() is not saved


@pytest.mark.parametrize("button, leaves", [(0, False), (2, True)], ids=["back", "discard"])
def test_back_and_discard_do_not_save(v3_system: SystemFixture, nav_handler, get_urls, button, leaves):
    _choose_another(v3_system, nav_handler, "board", "pedalboard_edited 1")
    for _ in range(button):
        nav_handler(1)
    nav_click(v3_system.handler)
    assert _left(v3_system, get_urls) is leaves
    assert not any(u.endswith("/save") for u in get_urls(v3_system.mock_post))


def test_a_snapshot_change_does_not_ask_about_board_edits(v3_system: SystemFixture, nav_handler, get_urls):
    _choose_another(v3_system, nav_handler, "snapshot", "pedalboard_edited 1")
    assert _left(v3_system, get_urls)


@pytest.mark.parametrize("menu, stays", [("snapshot", False), ("board", True)])
def test_a_prompt_lasts_as_long_as_the_edits_it_asks_about(v3_system: SystemFixture, nav_handler, menu, stays):
    """A snapshot load drops the snapshot's edits but leaves the board edited."""
    handler, lcd = v3_system.handler, v3_system.handler.lcd
    v3_system.ws_bridge.inject("pedalboard_edited 1")
    _choose_another(v3_system, nav_handler, menu, "snapshot_edited 1")
    prompt = lcd.pstack.current
    assert isinstance(prompt, ConfirmDialog)

    v3_system.ws_bridge.inject("snapshot_edited 0")
    handler.poll_ws_messages()
    assert (prompt in lcd.pstack.stack) is stays

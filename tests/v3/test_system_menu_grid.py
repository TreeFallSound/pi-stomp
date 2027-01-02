"""The System menu grid, its tiles, and the pages its tiles open."""

from unittest.mock import patch

import pytest

from modalapi.modhandler import USB_POLL_S
from tests.types import SystemFixture
from tests.usb_fake import drive
from tests.v3.nav_helpers import nav_click, nav_step
from ui.system_menu import SystemMenu, SystemMenuState
from uilib.menu import Menu
from uilib.text import Button


@pytest.fixture
def handler(v3_system: SystemFixture):
    h = v3_system.handler
    h.recovery_available = True
    return h


def _open(handler, drives=(drive("STICK"),)) -> SystemMenu:
    with patch.object(handler, "usb_drives", return_value=list(drives)):
        handler.lcd.draw_system_menu(None, None)
    menu = handler.lcd.pstack.current
    assert isinstance(menu, SystemMenu)
    return menu


def _select(handler, menu: SystemMenu, key) -> None:
    menu.sel_widget(menu.tiles[key])
    handler.lcd.pstack.refresh()


def _click_tile(handler, menu: SystemMenu, key) -> None:
    _select(handler, menu, key)
    nav_click(handler)


def test_grid_opens_on_close(handler, snapshot):
    menu = _open(handler)
    assert isinstance(menu.sel_ref, Button)
    assert menu.sel_ref.text == "Close"
    snapshot("normal")
    nav_click(handler)
    assert handler.lcd.pstack.current is not menu


def test_shut_down_is_one_detent_back_and_tuner_one_forward(handler, snapshot):
    menu = _open(handler)
    nav_step(handler, -1)
    assert isinstance(menu.sel_ref, Button)
    assert menu.sel_ref.text == "Shut down"
    snapshot("shut_down")
    nav_step(handler, 2)
    assert menu.sel_ref is menu.tiles["tuner"]


def test_backup_dims_without_a_stick(handler, snapshot):
    _open(handler, drives=())
    snapshot("no_stick")


def test_seven_tiles_without_recovery(handler, snapshot):
    handler.recovery_available = False
    menu = _open(handler)
    assert "recovery" not in menu.tiles
    snapshot("no_recovery")


def test_updates_turn_recovery_blue_and_cycle_its_label_while_selected(handler, snapshot):
    now = [0.0]
    state = SystemMenuState(card_name="IQaudIO", recovery=True, updates=True)
    menu = SystemMenu(
        state,
        imagedir=handler.lcd.imagedir,
        has_usb_stick=lambda: True,
        on_tile=lambda key: None,
        on_shutdown=lambda: None,
        on_reboot=lambda: None,
        clock=lambda: now[0],
    )
    handler.lcd.pstack.push_panel(menu)
    menu.tick()
    snapshot("updates")

    _select(handler, menu, "recovery")
    menu.tick()
    assert menu.tiles["recovery"].spec.label == "Recovery"
    now[0] = 1.6
    menu.tick()
    assert menu.tiles["recovery"].spec.label == "Updates"
    snapshot("updates_selected")
    now[0] = 3.1
    menu.tick()
    assert menu.tiles["recovery"].spec.label == "Recovery"

    _select(handler, menu, "about")
    now[0] = 4.7
    menu.tick()
    assert menu.tiles["recovery"].spec.label == "Recovery"


def test_tuner_tile_closes_the_menu_and_starts_the_tuner(handler):
    menu = _open(handler)
    with patch.object(handler, "toggle_tuner_enable") as tuner:
        _click_tile(handler, menu, "tuner")
    tuner.assert_called_once()
    assert handler.lcd.pstack.current is not menu


def test_recovery_tile_enters_recovery(handler):
    menu = _open(handler)
    with patch.object(handler, "system_menu_recovery_mode") as recovery:
        _click_tile(handler, menu, "recovery")
    recovery.assert_called_once()


def test_boards_page(handler, snapshot):
    menu = _open(handler)
    _click_tile(handler, menu, "boards")
    snapshot("boards")


def test_backup_page_follows_the_sticks(handler, snapshot, fake_clock):
    menu = _open(handler)
    with patch.object(handler, "usb_drives", return_value=[drive("STICK")]) as drives:
        _click_tile(handler, menu, "backup")
        snapshot("stick")

        # The cursor must not slide from Restore to Backup, which would overwrite the archive.
        nav_step(handler, 1)
        drives.return_value = [drive("OTHER"), drive("STICK")]
        fake_clock.advance(USB_POLL_S)
        handler.poll_lcd_updates()
        page = handler.lcd.pstack.current
        assert isinstance(page, Menu)
        assert page.selected_label() == "Restore Backup data"

        drives.return_value = [drive("OTHER", archive=False)]
        fake_clock.advance(USB_POLL_S)
        handler.poll_lcd_updates()
        page = handler.lcd.pstack.current
        assert isinstance(page, Menu)
        assert page.selected_label() == "⬅"

        drives.return_value = []
        fake_clock.advance(USB_POLL_S)
        handler.poll_lcd_updates()
        handler.poll_lcd_updates()
        assert menu.tiles["backup"].spec.dim
        snapshot("no_stick")


def test_audio_page_restarts_sound(handler, snapshot):
    menu = _open(handler)
    _click_tile(handler, menu, "audio")
    page = handler.lcd.pstack.current
    assert isinstance(page, Menu)
    snapshot("audio")
    page.sel_prev()
    handler.lcd.pstack.refresh()
    snapshot("restart_focus")
    with patch.object(handler, "system_menu_restart_sound") as restart:
        nav_click(handler)
    restart.assert_called_once()
    assert handler.lcd.pstack.current is menu


def test_about_dialog(handler, snapshot):
    menu = _open(handler)
    _click_tile(handler, menu, "about")
    snapshot("about")

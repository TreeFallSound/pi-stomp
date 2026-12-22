"""File picker: the parameter window's file rows, browsing, auditioning, cancel/apply."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from unittest.mock import MagicMock, patch

import pytest

from common.parameter import BYPASS_SYMBOL, Parameter, Ranges, Symbol
from modalapi.modhandler import Modhandler
from modalapi.plugin import Plugin
from pistomp.controller import Controller, ControlType
from pistomp.input.event import EncoderEvent
from plugins.customization import lookup
from plugins.file_picker import SETTLE_S, FilePickerPanel
from plugins.parameter_window import ParameterWindow
from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click, nav_step
from uilib.menu import Menu
from uilib.misc import InputEvent

NAM = "http://github.com/mikeoliphant/neural-amp-modeler-lv2"
MODEL = f"{NAM}#model"
ROOT = "/u/NAM Models"
TS9 = [f"Ibanez TS9 Tube Screamer Drive {d} Tone {t} Level {v}" for d, t, v in (
    (0, 6, 6), (0, 9, 9), (2, 7, 10), (7, 7, 9), (8, 4, 5), (8, 8, 8), (9, 9, 7), (9, 9, 9),
)]  # fmt: skip


def _path(folder: str, name: str) -> str:
    return "/".join(p for p in (ROOT, folder, f"{name}.nam") if p)


def _entry(folder: str, name: str) -> dict:
    return {
        "fullname": _path(folder, name),
        "dirname": folder,
        "basename": f"{name}.nam",
        "basepath": ROOT,
        "filetype": "nammodel",
    }


LIBRARY = [_entry("", "Root"), _entry("Boost", "Grind"), _entry("Boost", "Spark"), *(_entry("TS9", n) for n in TS9)]


class _Enc(Controller):
    def __init__(self, id: int) -> None:
        super().__init__(midi_channel=0, midi_CC=None)
        self.id = id
        self.type = ControlType.KNOB


class Clock:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now = 1000.0
        monkeypatch.setattr("time.monotonic", lambda: self.now)


@pytest.fixture
def clock(freeze_monotonic, monkeypatch) -> Clock:
    return Clock(monkeypatch)


@pytest.fixture
def listing():
    """mod-ui's /files/list reply; tests may replace `text` or `status_code`."""
    reply = MagicMock(status_code=200, text=json.dumps({"ok": True, "files": LIBRARY}))
    with patch("modalapi.user_files.req.get", return_value=reply):
        yield reply


def _plugin(path: str = "", *, uri: str = NAM, files: tuple[tuple[str, str, list[str]], ...] | None = None) -> Plugin:
    ranges: Ranges = {"minimum": 0.0, "maximum": 1.0, "default": 0.5}
    params = {
        BYPASS_SYMBOL: Parameter({"shortName": "bypass", "symbol": ":bypass", "ranges": ranges}, 0.0, None, "nam")
    }
    for symbol, label in (("input_level", "Input"), ("output_level", "Output"), ("quality_scale", "Quality")):
        params[Symbol(symbol)] = Parameter({"shortName": label, "symbol": symbol, "ranges": ranges}, 0.5, None, "nam")
    files = files or ((MODEL, "Neural Model", ["nam", "nammodel"]),)
    info = {
        "name": "NAM",
        "parameters": [
            {"uri": u, "label": label, "writable": True, "type": "http://lv2plug.in/ns/ext/atom#Path", "fileTypes": t}
            for u, label, t in files
        ],
    }
    plugin = Plugin("nam", params, info, "Simulator", uri=uri, customization=lookup(uri))
    plugin.pedalboard_snapshot = {s: 0.5 for s in params if s != BYPASS_SYMBOL}
    if path:
        plugin.restore_saved_files({files[0][0]: path})
    return plugin


def _open_window(system: SystemFixture, plugin: Plugin) -> ParameterWindow:
    handler = system.handler
    assert handler.current
    handler.current.pedalboard.plugins = [plugin]
    handler.current.pedalboard.connections = []
    lcd = handler.lcd
    lcd.link_data(handler.pedalboard_list, handler.current, system.hw.footswitches)
    lcd.draw_main_panel()
    lcd.main_panel.sel_widget(lcd.w_plugins[0])
    lcd.main_panel.input_event(InputEvent.LONG_CLICK)
    window = lcd.pstack.current
    assert isinstance(window, ParameterWindow)
    return window


def _wait_for(handler: Modhandler, done: Callable[[], bool]) -> None:
    for _ in range(500):
        handler.poll_lcd_updates()
        if done():
            return
        time.sleep(0.005)
    raise AssertionError("the listing never arrived")


def _open_picker(system: SystemFixture, plugin: Plugin) -> tuple[ParameterWindow, FilePickerPanel]:
    window = _open_window(system, plugin)
    window.sel_widget(window._file_rows[0])
    nav_click(system.handler)
    picker = system.handler.lcd.pstack.current
    assert isinstance(picker, FilePickerPanel)
    _wait_for(system.handler, lambda: picker._list._message != "Loading…")
    return window, picker


def _turn(system: SystemFixture, encoder: int, rotations: int) -> None:
    assert system.handler.handle(EncoderEvent(controller=_Enc(encoder), rotations=rotations))


def _settle(system: SystemFixture, clock: Clock) -> None:
    clock.now += SETTLE_S + 0.01
    system.handler.poll_lcd_updates()


def _sent(system: SystemFixture, uri: str = MODEL) -> list[str]:
    return system.ws_bridge.sent_paths_for("nam", uri)


def _press(system: SystemFixture, picker: FilePickerPanel, button) -> None:
    picker.sel_widget(button)
    nav_click(system.handler)


def test_visuals(v3_system, listing, clock, snapshot) -> None:
    handler = v3_system.handler
    plugin = _plugin(_path("TS9", TS9[3]))
    window, picker = _open_picker(v3_system, plugin)
    snapshot("opened")

    nav_step(handler, 2)
    # The audition name ping-pongs; list rows stay put, shortened in the middle.
    for _ in range(36):
        clock.now += 0.1
        picker.tick()
    snapshot("browsing_while_audition_scrolls")

    _turn(v3_system, 1, 2)
    snapshot("turned_past_the_fold_pending")
    _settle(v3_system, clock)
    snapshot("settled")

    _press(v3_system, picker, picker._title)
    snapshot("folder_menu")
    nav_step(handler, -1)
    nav_click(handler)
    snapshot("other_folder")

    _press(v3_system, picker, picker._btn_apply)
    assert handler.lcd.pstack.current is window
    handler.poll_lcd_updates()
    snapshot("back_in_window")


def test_nav_browses_silently_and_click_loads(v3_system, listing) -> None:
    window, picker = _open_picker(v3_system, _plugin(_path("Boost", "Grind")))
    nav_step(v3_system.handler, 1)
    assert picker._list.files[picker._list.cursor].name == "Spark"
    assert _sent(v3_system) == []
    nav_click(v3_system.handler)
    assert _sent(v3_system) == [_path("Boost", "Spark")]
    nav_click(v3_system.handler)  # already loaded
    assert len(_sent(v3_system)) == 1

    # NAV walks off the end of the list onto the footer, and back.
    nav_step(v3_system.handler, 1)
    assert picker.sel_ref is picker._btn_cancel
    nav_step(v3_system.handler, -1)
    assert picker.sel_ref is picker._list
    assert picker._list.cursor == 1

    _press(v3_system, picker, picker._btn_apply)
    v3_system.handler.poll_lcd_updates()
    assert window._dialog_decorator().title.text == "Spark"


def test_long_press_on_a_file_jumps_to_the_folder_without_loading(v3_system, listing) -> None:
    _, picker = _open_picker(v3_system, _plugin(_path("TS9", TS9[0])))
    nav_step(v3_system.handler, 5)
    nav_click(v3_system.handler, long=True)
    assert picker.sel_ref is picker._title
    assert _sent(v3_system) == []

    nav_step(v3_system.handler, 1)  # back where we were in the list
    assert picker.sel_ref is picker._list
    assert picker._list.cursor == 5

    nav_click(v3_system.handler, long=True)
    nav_click(v3_system.handler)
    assert isinstance(v3_system.handler.lcd.pstack.current, Menu)


def test_fast_spin_loads_only_where_it_rests(v3_system, listing, clock) -> None:
    _, picker = _open_picker(v3_system, _plugin(_path("TS9", TS9[0])))
    for _ in range(5):
        _turn(v3_system, 1, 1)
        clock.now += SETTLE_S / 2
        v3_system.handler.poll_lcd_updates()
    assert _sent(v3_system) == []
    assert picker._audition.text == TS9[5]
    pending_color = picker._audition.fgnd_color
    _settle(v3_system, clock)
    assert _sent(v3_system) == [_path("TS9", TS9[5])]
    assert picker._audition.fgnd_color != pending_color


def test_apply_keeps_a_file_the_knob_just_landed_on(v3_system, listing) -> None:
    _, picker = _open_picker(v3_system, _plugin(_path("Boost", "Grind")))
    _turn(v3_system, 1, 1)
    _press(v3_system, picker, picker._btn_apply)
    assert _sent(v3_system) == [_path("Boost", "Spark")]


def test_changing_folder_loads_nothing(v3_system, listing, clock) -> None:
    _, picker = _open_picker(v3_system, _plugin(_path("Boost", "Grind")))
    _turn(v3_system, 1, 1)
    _turn(v3_system, 2, 1)  # abandons the pending file too
    _settle(v3_system, clock)
    assert picker._folders[picker._folder].label == "TS9"
    assert _sent(v3_system) == []
    _turn(v3_system, 2, 1)
    assert picker._folders[picker._folder].label == "NAM Models"


def test_soundfonts_load_only_on_click(v3_system, listing, clock) -> None:
    sf2 = "urn:synth#sf2"
    _, picker = _open_picker(v3_system, _plugin(uri="urn:synth", files=((sf2, "SF2 File", ["sf2"]),)))
    _turn(v3_system, 2, 1)
    _turn(v3_system, 1, 1)
    _settle(v3_system, clock)
    assert _sent(v3_system, sf2) == []
    nav_click(v3_system.handler)
    assert _sent(v3_system, sf2) == [_path("Boost", "Spark")]


def test_cancel_restores_what_was_loaded_on_opening(v3_system, listing) -> None:
    original = _path("Boost", "Grind")
    window, picker = _open_picker(v3_system, _plugin(original))
    nav_step(v3_system.handler, 1)
    nav_click(v3_system.handler)
    _press(v3_system, picker, picker._btn_cancel)
    assert _sent(v3_system) == [_path("Boost", "Spark"), original]
    assert v3_system.handler.lcd.pstack.current is window


def test_cancel_drops_a_pending_file(v3_system, listing) -> None:
    _, picker = _open_picker(v3_system, _plugin(_path("Boost", "Grind")))
    _turn(v3_system, 1, 1)
    _press(v3_system, picker, picker._btn_cancel)
    assert _sent(v3_system) == []


def test_cancel_after_apply_returns_to_the_applied_file(v3_system, listing) -> None:
    window, picker = _open_picker(v3_system, _plugin(_path("Boost", "Grind")))
    nav_step(v3_system.handler, 1)
    nav_click(v3_system.handler)
    _press(v3_system, picker, picker._btn_apply)
    v3_system.handler.open_file_picker(window.plugin, window._file_rows[0].prop)
    again = v3_system.handler.lcd.pstack.current
    assert isinstance(again, FilePickerPanel)
    _wait_for(v3_system.handler, lambda: bool(again._list.files))
    nav_step(v3_system.handler, -1)
    nav_click(v3_system.handler)
    _press(v3_system, again, again._btn_cancel)
    assert _sent(v3_system)[-1] == _path("Boost", "Spark")


def test_cancel_empties_a_slot_that_was_empty(v3_system, listing) -> None:
    plugin = _plugin()
    generic = plugin.display_name
    _, picker = _open_picker(v3_system, plugin)
    assert picker._audition.text == "None"
    picker.sel_widget(picker._list)
    nav_click(v3_system.handler)
    assert plugin.display_name == "Root"
    _press(v3_system, picker, picker._btn_cancel)
    assert _sent(v3_system) == [_path("", "Root"), ""]
    assert plugin.display_name == generic


def test_cancel_that_cannot_be_sent_stays_open(v3_system, listing) -> None:
    _, picker = _open_picker(v3_system, _plugin(_path("Boost", "Grind")))
    nav_step(v3_system.handler, 1)
    nav_click(v3_system.handler)
    v3_system.ws_bridge.connected = False
    _press(v3_system, picker, picker._btn_cancel)
    assert v3_system.handler.lcd.pstack.current is picker
    v3_system.ws_bridge.connected = True
    nav_click(v3_system.handler)
    assert _sent(v3_system)[-1] == _path("Boost", "Grind")


def _modui_loads(system: SystemFixture, path: str) -> None:
    system.ws_bridge.inject(f"patch_set /graph/nam 1 {MODEL} p {path}")
    system.handler.poll_ws_messages()
    system.handler.poll_lcd_updates()


def test_cancel_does_not_undo_a_snapshot_change(v3_system, listing) -> None:
    _, picker = _open_picker(v3_system, _plugin(_path("Boost", "Grind")))
    _modui_loads(v3_system, _path("", "Root"))
    assert picker._audition.text == "Root"
    nav_step(v3_system.handler, 1)
    nav_click(v3_system.handler)
    _press(v3_system, picker, picker._btn_cancel)
    assert _sent(v3_system) == [_path("Boost", "Spark"), _path("", "Root")]


def test_a_late_echo_of_an_audition_is_not_what_cancel_restores(v3_system, listing) -> None:
    _, picker = _open_picker(v3_system, _plugin(_path("TS9", TS9[0])))
    for _ in range(2):
        nav_step(v3_system.handler, 1)
        nav_click(v3_system.handler)
    _modui_loads(v3_system, _path("TS9", TS9[1]))
    _press(v3_system, picker, picker._btn_cancel)
    assert _sent(v3_system)[-1] == _path("TS9", TS9[0])


def test_a_file_the_plugin_refuses_is_reported_and_cancel_still_restores(v3_system, listing) -> None:
    original = _path("Boost", "Grind")
    plugin = _plugin(original)
    _, picker = _open_picker(v3_system, plugin)
    nav_step(v3_system.handler, 1)
    nav_click(v3_system.handler)
    _modui_loads(v3_system, "None")  # how Ratatouille reports a model it can't read
    assert picker._audition.text == "Couldn't load file"
    assert plugin.file_paths[MODEL] == ""
    _press(v3_system, picker, picker._btn_cancel)
    assert _sent(v3_system)[-1] == original


@pytest.mark.parametrize("announced_first", [True, False])
@pytest.mark.parametrize("snapshot_file", ["", _path("Boost", "Spark"), _path("", "Root")])
def test_cancel_keeps_the_file_of_a_new_snapshot(v3_system, listing, snapshot_file, announced_first) -> None:
    """Even an empty slot, or a file already auditioned, and in either message order."""
    _, picker = _open_picker(v3_system, _plugin(_path("Boost", "Grind")))
    nav_step(v3_system.handler, 1)
    nav_click(v3_system.handler)
    changes = [
        "pedal_snapshot 1 Lead",
        f"patch_set /graph/nam 1 {MODEL} p {snapshot_file}",
    ]
    for message in changes if announced_first else reversed(changes):
        v3_system.ws_bridge.inject(message)
        v3_system.handler.poll_ws_messages()
        v3_system.handler.poll_lcd_updates()
    assert picker._audition.text != "Couldn't load file"
    _press(v3_system, picker, picker._btn_cancel)
    assert _sent(v3_system) == [_path("Boost", "Spark")]
    assert picker.plugin.file_paths[MODEL] == snapshot_file


def test_a_snapshot_change_abandons_a_pending_file(v3_system, listing, clock) -> None:
    _open_picker(v3_system, _plugin(_path("Boost", "Grind")))
    _turn(v3_system, 1, 1)
    v3_system.ws_bridge.inject("pedal_snapshot 1 Lead")
    v3_system.handler.poll_ws_messages()
    _settle(v3_system, clock)
    assert _sent(v3_system) == []


def test_window_reset_restores_the_saved_file(v3_system, listing) -> None:
    saved = _path("Boost", "Grind")
    window = _open_window(v3_system, _plugin(saved))
    v3_system.handler.load_plugin_file(window.plugin, MODEL, _path("", "Root"))
    window._on_reset()
    assert _sent(v3_system)[-1] == saved


def test_a_load_that_cannot_be_sent_is_reported_and_can_be_retried(v3_system, listing) -> None:
    _, picker = _open_picker(v3_system, _plugin(_path("Boost", "Grind")))
    nav_step(v3_system.handler, 1)
    v3_system.ws_bridge.connected = False
    nav_click(v3_system.handler)
    assert picker._audition.text == "Couldn't load file"
    assert picker._list._loaded_path == _path("Boost", "Grind")
    v3_system.ws_bridge.connected = True
    nav_click(v3_system.handler)
    assert picker._audition.text == "Spark"


def test_nothing_is_sent_while_a_board_loads(v3_system, listing) -> None:
    _, picker = _open_picker(v3_system, _plugin(_path("Boost", "Grind")))
    v3_system.ws_bridge.inject("loading_start 0")
    v3_system.handler.poll_ws_messages()
    nav_step(v3_system.handler, 1)
    nav_click(v3_system.handler)
    assert _sent(v3_system) == []


@pytest.mark.parametrize(
    ("status", "text", "message"), [(200, '{"files": []}', "No files"), (500, "", "Files unavailable")]
)
def test_nothing_to_list(v3_system, listing, status, text, message) -> None:
    listing.status_code, listing.text = status, text
    _, picker = _open_picker(v3_system, _plugin())
    assert picker._list._message == message
    _turn(v3_system, 1, 1)
    _turn(v3_system, 2, 1)
    nav_click(v3_system.handler)
    nav_step(v3_system.handler, 1)
    assert picker.sel_ref is picker._btn_cancel


def test_removing_the_plugin_closes_everything_on_top_of_it(v3_system, listing) -> None:
    _, picker = _open_picker(v3_system, _plugin(_path("Boost", "Grind")))
    _press(v3_system, picker, picker._title)
    pstack = v3_system.handler.lcd.pstack
    assert isinstance(pstack.current, Menu)
    v3_system.ws_bridge.inject("remove /graph/nam")
    v3_system.handler.poll_ws_messages()
    assert pstack.current is v3_system.handler.lcd.main_panel


def test_listing_that_arrives_after_leaving_is_ignored(v3_system, listing) -> None:
    window = _open_window(v3_system, _plugin())
    window.sel_widget(window._file_rows[0])
    nav_click(v3_system.handler)
    picker = v3_system.handler.lcd.pstack.current
    assert isinstance(picker, FilePickerPanel)
    _press(v3_system, picker, picker._btn_apply)
    picker._on_listed(())
    assert picker._list._message == "Loading…"


def test_every_file_property_gets_its_own_row(v3_system, listing, snapshot) -> None:
    plugin = _plugin(
        uri="urn:rata",
        files=(("urn:a", "Neural Model", ["nammodel"]), ("urn:b", "IR File", ["cabsim", "ir"])),
    )
    window = _open_window(v3_system, plugin)
    assert [r.prop.uri for r in window._file_rows] == ["urn:a", "urn:b"]
    plugin.set_file_path("urn:b", "/u/Speaker Cabinets IRs/Marshall 1960A SM57 Cap Edge 1in.wav")
    v3_system.handler.poll_lcd_updates()
    snapshot()

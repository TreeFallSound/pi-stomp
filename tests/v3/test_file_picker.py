from __future__ import annotations

import json
import time
from collections.abc import Callable
from unittest.mock import MagicMock, patch

import pygame
import pytest

from common.parameter import BYPASS_SYMBOL, Parameter, Ranges, Symbol
from modalapi.file_loads import REPORT_TIMEOUT_S
from modalapi.modhandler import Modhandler
from modalapi.plugin import Plugin
from pistomp.controller import Controller, ControlType
from pistomp.input.event import EncoderEvent
from plugins.customization import lookup
from plugins.file_picker import SETTLE_S, FilePickerPanel
from plugins.parameter_window import ParameterWindow
from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click, nav_step
from tests.v3.test_tuner import FakeTuner
from uilib.dialog import MessageDialog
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
T = [_path("TS9", n) for n in TS9]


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
    plugin.restore_saved_files({files[0][0]: path} if path else {})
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


def _from_modui(system: SystemFixture, *messages: str) -> None:
    for message in messages:
        system.ws_bridge.inject(message)
        system.handler.poll_ws_messages()
        system.handler.poll_lcd_updates()


def _report(path: str) -> str:
    return f"patch_set /graph/nam 1 {MODEL} p {path}"


def _pick(system: SystemFixture, picker: FilePickerPanel, index: int) -> None:
    picker.sel_widget(picker._list)
    nav_step(system.handler, len(picker._list.folders) + index - picker._list.cursor)
    nav_click(system.handler)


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


def test_nav_browses_and_click_loads(v3_system, listing) -> None:
    handler = v3_system.handler
    window, picker = _open_picker(v3_system, _plugin(T[0]))
    nav_step(handler, 7)
    nav_click(handler, long=True)  # jumps to the folder name, loading nothing
    assert picker.sel_ref is picker._title
    nav_step(handler, 1)
    assert (picker.sel_ref, picker._list.cursor) == (picker._list, 8)
    assert _sent(v3_system) == []
    nav_click(handler)
    nav_click(handler)  # already loaded
    assert _sent(v3_system) == [T[7]]

    nav_step(handler, 1)  # off the end of the list, and back
    assert picker.sel_ref is picker._btn_cancel
    nav_step(handler, -1)
    assert (picker.sel_ref, picker._list.cursor) == (picker._list, 8)

    _press(v3_system, picker, picker._btn_apply)
    handler.poll_lcd_updates()
    assert TS9[7].startswith(window._dialog_decorator().title.text.split("…")[0])
    # Back on the main screen, the player is still on the renamed tile.
    tile = handler.lcd.w_plugins[0]
    assert handler.lcd.main_panel.sel_ref is tile
    assert TS9[7] in tile.subtitle


def test_knobs_load_only_where_they_rest(v3_system, listing, clock) -> None:
    _, picker = _open_picker(v3_system, _plugin(T[0]))
    for _ in range(5):
        _turn(v3_system, 1, 1)
        clock.now += SETTLE_S / 2
        v3_system.handler.poll_lcd_updates()
    assert _sent(v3_system) == []
    _settle(v3_system, clock)
    assert _sent(v3_system) == [T[5]]

    _turn(v3_system, 1, 1)
    _turn(v3_system, 2, 1)  # changing folder abandons the pending file
    _settle(v3_system, clock)
    assert picker._folders[picker._folder].label == "NAM Models"
    assert len(_sent(v3_system)) == 1

    _turn(v3_system, 1, 1)
    _press(v3_system, picker, picker._btn_apply)  # does not wait for the knob
    assert _sent(v3_system)[-1] == _path("", "Root")


def test_folders_open_from_the_list(v3_system, listing, clock, snapshot) -> None:
    handler = v3_system.handler
    listing.text = json.dumps({"files": [*LIBRARY, _entry("Amps/Vox", "Clean"), _entry("Amps/Vox", "Crunch")]})
    _, picker = _open_picker(v3_system, _plugin(_path("", "Root")))
    snapshot("root")

    nav_step(handler, -3)
    nav_click(handler)  # Amps holds only another folder, so there is nothing to audition
    _turn(v3_system, 1, 1)
    _settle(v3_system, clock)
    assert _sent(v3_system) == []
    nav_click(handler)
    snapshot("nested")

    nav_step(handler, -1)
    _turn(v3_system, 1, -1)  # from Parent folder, to the last file
    _settle(v3_system, clock)
    assert _sent(v3_system) == [_path("Amps/Vox", "Crunch")]

    for left in ("Vox", "Amps"):
        nav_step(handler, -picker._list.cursor)
        nav_click(handler)
        assert picker._list.folders[picker._list.cursor].name == left

    seen = []
    for _ in range(4):
        _turn(v3_system, 2, 1)
        seen.append(picker._folders[picker._folder].label)
    assert seen == ["Amps/Vox", "Boost", "TS9", "NAM Models"]


FLUID = "urn:distrho:a-fluidsynth"
SF2 = f"{FLUID}:sf2file"


def _report_sf2(path: str) -> str:
    return f"patch_set /graph/nam 1 {SF2} p {path}"


def _fluid(path: str = "") -> Plugin:
    return _plugin(path, uri=FLUID, files=((SF2, "SF2 File", ["sf2"]),))


def test_a_plugin_that_drops_overlapping_loads_gets_one_at_a_time(v3_system, listing, clock) -> None:
    _, picker = _open_picker(v3_system, _fluid(T[0]))
    for _ in range(3):
        _turn(v3_system, 1, 1)
        _settle(v3_system, clock)
    assert _sent(v3_system, SF2) == [T[1]]
    _from_modui(v3_system, _report_sf2(T[1]))
    assert _sent(v3_system, SF2) == [T[1], T[3]]  # only the newest
    assert picker._loaded_path == T[3]  # the late report did not flash the old name

    _press(v3_system, picker, picker._btn_cancel)
    assert _sent(v3_system, SF2) == [T[1], T[3]]
    _from_modui(v3_system, _report_sf2(T[3]))
    assert _sent(v3_system, SF2) == [T[1], T[3], T[0]]
    _from_modui(v3_system, _report_sf2(T[0]))
    assert picker.plugin.file_paths[SF2] == T[0]


@pytest.mark.parametrize(
    ("message", "sent"),
    [
        pytest.param(None, [T[1], T[2]], id="never-reported"),
        pytest.param("pedal_snapshot 1 Lead", [T[1]], id="snapshot-change"),
        pytest.param(_report_sf2(T[5]), [T[1]], id="web-ui-loaded-another"),
        pytest.param("remove /graph/nam", [T[1]], id="removed"),
        pytest.param("loading_start 0", [T[1]], id="board-change"),
    ],
)
def test_a_held_load_is_sent_only_while_it_is_still_wanted(v3_system, listing, clock, message, sent) -> None:
    _, picker = _open_picker(v3_system, _fluid(T[0]))
    _pick(v3_system, picker, 1)
    _pick(v3_system, picker, 2)
    if message is not None:
        _from_modui(v3_system, message)
    clock.now += REPORT_TIMEOUT_S
    v3_system.handler.poll_lcd_updates()
    assert _sent(v3_system, SF2) == sent


def test_a_load_that_is_never_reported_says_so(v3_system, listing, clock, snapshot) -> None:
    handler = v3_system.handler
    _, picker = _open_picker(v3_system, _fluid(T[0]))
    _pick(v3_system, picker, 1)
    clock.now += REPORT_TIMEOUT_S
    handler.poll_lcd_updates()
    assert isinstance(handler.lcd.pstack.current, MessageDialog)
    snapshot()
    nav_click(handler)
    assert handler.lcd.pstack.current is picker
    assert picker._audition.text == "Couldn't load file"
    _press(v3_system, picker, picker._btn_cancel)
    assert _sent(v3_system, SF2) == [T[1], T[0]]


def test_row_steps_through_the_folder(v3_system, listing, clock, snapshot) -> None:
    window = _open_window(v3_system, _plugin(T[6]))
    row = window._file_rows[0]
    window.sel_widget(row)
    _turn(v3_system, 1, 1)
    _turn(v3_system, 1, 1)  # neither is lost while the listing loads
    _wait_for(v3_system.handler, lambda: row._pending is not None)
    assert row._pending is not None and row._pending.path == T[0]  # wraps within the folder
    _turn(v3_system, 1, 1)
    snapshot("pending")
    assert _sent(v3_system) == []
    _settle(v3_system, clock)
    v3_system.handler.poll_lcd_updates()
    snapshot("loaded")
    assert _sent(v3_system) == [T[1]]

    _turn(v3_system, 1, 1)
    window._on_reset()
    _settle(v3_system, clock)
    assert _sent(v3_system) == [T[1], T[6]]

    _turn(v3_system, 1, 1)
    window.sel_widget(window._btn_back)
    nav_click(v3_system.handler)  # does not wait for the knob
    assert _sent(v3_system)[-1] == T[7]


def test_a_settled_row_does_not_flash_the_old_name(v3_system, listing, clock, fake_lcd) -> None:
    window = _open_window(v3_system, _plugin(T[6]))
    row = window._file_rows[0]
    window.sel_widget(row)
    _turn(v3_system, 1, 1)
    _wait_for(v3_system.handler, lambda: row._pending is not None)
    shown = len(fake_lcd.frames)
    _settle(v3_system, clock)
    v3_system.handler.poll_lcd_updates()
    assert row.box is not None
    area = (window.box.x0, window.box.y0 + window.content_box.y0 + row.box.y0, row.box.width, row.box.height)
    rows = [pygame.image.tobytes(f.subsurface(area), "RGB") for f in fake_lcd.frames[shown:]]
    assert rows and set(rows) == {rows[-1]}


def test_row_turn_on_an_empty_slot_and_across_a_snapshot(v3_system, listing, clock) -> None:
    listing.text = json.dumps({"files": LIBRARY[1:]})  # the top folder holds only folders
    window = _open_window(v3_system, _plugin())
    row = window._file_rows[0]
    window.sel_widget(row)
    _turn(v3_system, 1, 1)
    _wait_for(v3_system.handler, lambda: row._pending is not None)
    _from_modui(v3_system, "pedal_snapshot 1 Lead")
    _settle(v3_system, clock)
    assert _sent(v3_system) == []
    _turn(v3_system, 1, 1)
    _settle(v3_system, clock)
    assert _sent(v3_system) == [_path("Boost", "Grind")]


SNAPSHOT = "pedal_snapshot 1 Lead"
TURN, SETTLE = "turn", "settle"


@pytest.mark.parametrize(
    ("steps", "sent", "ends_on"),
    [
        pytest.param([1], [T[1], T[0]], T[0], id="audition"),
        pytest.param([TURN], [], T[0], id="pending"),
        pytest.param([1, _report("None")], [T[1], T[0]], T[0], id="refused"),
        pytest.param([1, 2, _report(T[1])], [T[1], T[2], T[0]], T[0], id="late-report-of-audition"),
        pytest.param([1, 0, 2, _report(T[0])], [T[1], T[0], T[2], T[0]], T[0], id="late-report-of-original"),
        pytest.param([_report(T[3]), 1], [T[1], T[3]], T[3], id="web-ui-loaded-another"),
        pytest.param([TURN, SNAPSHOT, SETTLE], [], T[0], id="snapshot-abandons-pending"),
        pytest.param([1, SNAPSHOT, _report(T[1])], [T[1]], T[1], id="snapshot-holds-audition"),
        pytest.param([1, SNAPSHOT, _report("")], [T[1]], "", id="snapshot-empties"),
        pytest.param([1, _report(""), SNAPSHOT], [T[1]], "", id="snapshot-empties-first"),
    ],
)
def test_cancel(v3_system, listing, clock, steps, sent, ends_on) -> None:
    """A step is a file to click, a knob action, or a message from mod-ui."""
    window, picker = _open_picker(v3_system, _plugin(T[0]))
    for step in steps:
        if isinstance(step, int):
            _pick(v3_system, picker, step)
        elif step == TURN:
            _turn(v3_system, 1, 1)
        elif step == SETTLE:
            _settle(v3_system, clock)
        else:
            _from_modui(v3_system, step)
    _press(v3_system, picker, picker._btn_cancel)
    assert _sent(v3_system) == sent
    assert picker.plugin.file_paths[MODEL] == ends_on
    assert v3_system.handler.lcd.pstack.current is window


def test_empty_slot_and_a_slow_listing(v3_system, listing) -> None:
    plugin = _plugin()
    generic = plugin.display_name
    window = _open_window(v3_system, plugin)
    with patch.object(v3_system.handler, "list_user_files") as request:
        v3_system.handler.open_file_picker(plugin, window._file_rows[0].prop)
    picker = v3_system.handler.lcd.pstack.current
    assert isinstance(picker, FilePickerPanel)
    picker.sel_widget(picker._btn_cancel)
    v3_system.handler.list_user_files(*request.call_args.args)
    _wait_for(v3_system.handler, lambda: bool(picker._list.files))
    assert picker.sel_ref is picker._btn_cancel  # not pulled onto a file under the player's thumb

    _pick(v3_system, picker, 0)
    assert plugin.display_name == "Root"
    _press(v3_system, picker, picker._btn_cancel)
    assert _sent(v3_system) == [_path("", "Root"), ""]
    assert plugin.display_name == generic


def test_failures_are_shown_and_recoverable(v3_system, listing) -> None:
    _, picker = _open_picker(v3_system, _plugin(T[0]))
    v3_system.ws_bridge.connected = False
    _pick(v3_system, picker, 1)
    assert picker._audition.text == "Couldn't load file"
    v3_system.ws_bridge.connected = True
    nav_click(v3_system.handler)
    assert picker._audition.text == TS9[1]
    _from_modui(v3_system, _report("None"))  # how Ratatouille reports a model it can't read
    assert picker._audition.text == "Couldn't load file"
    _from_modui(v3_system, _report(T[2]))
    assert picker._audition.text == TS9[2]
    v3_system.ws_bridge.connected = False
    _press(v3_system, picker, picker._btn_cancel)
    assert v3_system.handler.lcd.pstack.current is picker


def test_nothing_is_sent_while_a_board_loads(v3_system, listing) -> None:
    _, picker = _open_picker(v3_system, _plugin(T[0]))
    _from_modui(v3_system, "loading_start 0")
    _pick(v3_system, picker, 1)
    assert _sent(v3_system) == []


@pytest.mark.parametrize("readable", [True, False])
def test_reset_restores_what_the_board_was_saved_with(v3_system, listing, readable) -> None:
    """Even when only mod-ui, not the saved state, can tell us what that was."""
    window = _open_window(v3_system, _plugin(T[0] if readable else ""))
    _from_modui(v3_system, *([] if readable else [_report(T[0])]), _report(T[1]))
    window._on_reset()
    assert _sent(v3_system) == [T[0]]


@pytest.mark.parametrize(
    ("status", "text", "message"),
    [(200, '{"files": []}', "No files"), (200, "nope", "Files unavailable"), (500, "", "Files unavailable")],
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


def test_removing_the_plugin_closes_its_panels_but_not_the_tuner(v3_system, listing) -> None:
    handler = v3_system.handler
    _, picker = _open_picker(v3_system, _plugin(T[0]))
    _press(v3_system, picker, picker._title)
    assert isinstance(handler.lcd.pstack.current, Menu)
    handler.set_tuner_backend_factory(lambda port: FakeTuner(None))
    handler.toggle_tuner_enable()
    _from_modui(v3_system, "remove /graph/nam")
    assert handler.lcd.pstack.current is handler._tuner_panel  # which alone can unmute the output
    handler.toggle_tuner_enable()
    assert handler.lcd.pstack.current is handler.lcd.main_panel
    picker._on_listed(())  # a listing that arrives too late is ignored
    assert picker._list.files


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

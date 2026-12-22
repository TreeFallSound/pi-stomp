"""NAM model picker: parameter-window entry point, browsing, audition, cancel/apply."""

from __future__ import annotations

import os
from pathlib import Path
from typing import cast

import pytest

from common.parameter import BYPASS_SYMBOL, Parameter, PortInfo, Symbol
from modalapi.plugin import Plugin
from plugins.customization import lookup
from plugins.nam import NAM_URIS, NamData, nam_model_property
from plugins.nam.model_picker import ModelPickerPanel, ModelRow
from plugins.parameter_window import ParameterWindow
from pistomp.controller import ControlType, Controller
from pistomp.input.event import EncoderEvent, SwitchEvent, SwitchEventKind
from tests.types import SystemFixture
from tests.v3.nav_helpers import nav_click, nav_step
from uilib.menu import Menu
from uilib.misc import InputEvent

NAM_URI = NAM_URIS[0]
NAM_MODEL = f"{NAM_URI}#model"
ATOM_PATH = "http://lv2plug.in/ns/ext/atom#Path"


class _Enc(Controller):
    def __init__(self, id: int, typ: ControlType | None = None) -> None:
        super().__init__(midi_channel=0, midi_CC=None)
        self.id = id
        self.type = typ


def _nam_plugin(
    instance_id: str = "nam",
    model_path: str = "",
    *,
    info: dict | None = None,
    bundle_path: str | None = None,
    instance_number: int | None = None,
) -> Plugin:
    params: dict[Symbol, Parameter] = {
        BYPASS_SYMBOL: Parameter(
            {"shortName": "bypass", "symbol": ":bypass", "ranges": {"minimum": 0, "maximum": 1}},
            0.0,
            None,
            instance_id,
        )
    }
    for symbol, label in (("input_level", "Input"), ("output_level", "Output"), ("quality_scale", "Quality")):
        info_port: PortInfo = {
            "shortName": label,
            "symbol": symbol,
            "ranges": {"minimum": 0.0, "maximum": 1.0, "default": 0.5},
        }
        params[Symbol(symbol)] = Parameter(info_port, 0.5, None, instance_id)
    if info is None:
        info = {
            "name": "NAM",
            "category": ["Simulator"],
            "parameters": [
                {
                    "valid": True,
                    "readable": False,
                    "writable": True,
                    "uri": NAM_MODEL,
                    "label": "Neural Model",
                    "type": ATOM_PATH,
                    "fileTypes": ["nam", "nammodel"],
                }
            ],
        }
    plugin = Plugin(
        instance_id,
        params,
        info,
        "Simulator",
        uri=NAM_URI,
        customization=lookup(NAM_URI),
        extra_data=NamData(model_path=model_path),
        instance_number=instance_number,
        bundle_path=bundle_path,
    )
    plugin.pedalboard_snapshot = {k: float(v.value) for k, v in params.items()}
    return plugin


def _install(v3_system: SystemFixture, plugin: Plugin) -> None:
    handler = v3_system.handler
    assert handler.current
    handler.current.pedalboard.plugins = [plugin]
    handler.current.pedalboard.connections = []
    handler.lcd.link_data(handler.pedalboard_list, handler.current, v3_system.hw.footswitches)
    handler.lcd.draw_main_panel()


def _open_window(v3_system: SystemFixture) -> ParameterWindow:
    handler = v3_system.handler
    lcd = handler.lcd
    lcd.main_panel.sel_widget(lcd.w_plugins[0])
    lcd.main_panel.input_event(InputEvent.LONG_CLICK)
    handler.poll_lcd_updates()
    panel = lcd.pstack.current
    assert isinstance(panel, ParameterWindow)
    return panel


def _open_picker(v3_system: SystemFixture) -> tuple[ParameterWindow, ModelPickerPanel]:
    handler = v3_system.handler
    win = _open_window(v3_system)
    assert win._file_row is not None
    win.sel_widget(win._file_row)
    nav_click(handler)
    handler.poll_lcd_updates()
    picker = handler.lcd.pstack.current
    assert isinstance(picker, ModelPickerPanel)
    return win, picker


def _library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("MOD_USER_FILES_DIR", str(tmp_path))
    root = tmp_path / "NAM Models"
    (root / "Boost Pedal Pack").mkdir(parents=True)
    (root / "Empty").mkdir()
    for name in ("TC Spark Booster.nam", "FORTIN GRIND.nam", "IBANEZ TS 808 (MOD).nam"):
        (root / "Boost Pedal Pack" / name).write_text("model")
    (root / "Root.nam").write_text("model")
    return root


def _tweak(handler, index: int, rotations: int) -> bool:
    return handler.handle(EncoderEvent(controller=_Enc(index), rotations=rotations))


def _tweak_click(handler, index: int) -> bool:
    return handler.handle(SwitchEvent(controller=_Enc(index), kind=SwitchEventKind.PRESS, timestamp=0.0))


def test_parameter_window_has_model_row_and_refreshes_on_external_patch(
    v3_system: SystemFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _library(tmp_path, monkeypatch)
    plugin = _nam_plugin("nam", "")
    _install(v3_system, plugin)
    win = _open_window(v3_system)
    assert win._file_row is not None
    assert [w.slot.label for w in win._slot_widgets] == ["Input", "Output", "Quality"]
    assert win._file_row._value == ""
    snapshot_title = win.decorator.title.text if win.decorator is not None else ""
    assert snapshot_title != "Marshall JCM800"

    v3_system.ws_bridge.inject(f"patch_set /graph/nam 1 {NAM_MODEL} p /models/Marshall JCM800.nam")
    v3_system.handler.poll_ws_messages()
    win.tick()
    assert win._file_row._value == "Marshall JCM800"
    assert plugin.display_name == "Marshall JCM800"
    assert win.decorator is not None and win.decorator.title.text == "Marshall JCM800"

    v3_system.ws_bridge.inject(f"patch_set /graph/nam 1 {NAM_MODEL} p ")
    v3_system.handler.poll_ws_messages()
    win.tick()
    assert win._file_row._value == ""


def test_nav_selection_does_not_send_and_clicks_and_tweaks_audition(
    v3_system: SystemFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library(tmp_path, monkeypatch)
    original = root / "Boost Pedal Pack" / "IBANEZ TS 808 (MOD).nam"
    plugin = _nam_plugin("nam", str(original))
    _install(v3_system, plugin)
    _, picker = _open_picker(v3_system)
    bridge = v3_system.ws_bridge
    assert picker._files == ["FORTIN GRIND.nam", "IBANEZ TS 808 (MOD).nam", "TC Spark Booster.nam"]
    assert picker._cursor == original.name
    assert bridge.sent_paths_for("nam", NAM_MODEL) == []

    nav_step(v3_system.handler, 1)
    assert picker._cursor == "TC Spark Booster.nam"
    assert bridge.sent_paths_for("nam", NAM_MODEL) == []

    nav_click(v3_system.handler)
    assert bridge.sent_paths_for("nam", NAM_MODEL)[-1] == str(root / "Boost Pedal Pack" / "TC Spark Booster.nam")

    _tweak(v3_system.handler, 1, 1)
    assert bridge.sent_paths_for("nam", NAM_MODEL)[-1] == str(root / "Boost Pedal Pack" / "FORTIN GRIND.nam")

    _tweak_click(v3_system.handler, 1)
    assert bridge.sent_paths_for("nam", NAM_MODEL)[-1] == str(root / "Boost Pedal Pack" / "FORTIN GRIND.nam")

    # Tweak2 cycles folders and auditions the first file; empty folder sends nothing.
    before = len(bridge.sent)
    _tweak(v3_system.handler, 2, 1)
    assert picker._current_folder == "Empty"
    assert picker._cursor is None
    assert len(bridge.sent) == before

    _tweak(v3_system.handler, 2, -1)
    assert picker._current_folder == "Boost Pedal Pack"
    assert picker._cursor == "FORTIN GRIND.nam"
    assert bridge.sent_paths_for("nam", NAM_MODEL)[-1] == str(root / "Boost Pedal Pack" / "FORTIN GRIND.nam")

    _tweak(v3_system.handler, 2, -1)
    assert picker._current_folder == ""
    assert bridge.sent_paths_for("nam", NAM_MODEL)[-1] == str(root / "Root.nam")


def test_folder_menu_reselect_preserves_cursor_and_audition(
    v3_system: SystemFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library(tmp_path, monkeypatch)
    plugin = _nam_plugin("nam", str(root / "Boost Pedal Pack" / "FORTIN GRIND.nam"))
    _install(v3_system, plugin)
    handler = v3_system.handler
    _, picker = _open_picker(v3_system)
    before = list(v3_system.ws_bridge.sent)
    cursor, folder, auditioned = picker._cursor, picker._current_folder, picker._auditioned_path

    picker.sel_widget(picker._title)
    nav_click(handler)
    handler.poll_lcd_updates()
    menu = handler.lcd.pstack.current
    assert isinstance(menu, Menu)
    nav_click(handler)  # default_item is the current folder; selecting it dismisses.
    handler.poll_lcd_updates()
    assert handler.lcd.pstack.current is picker
    assert picker._cursor == cursor
    assert picker._current_folder == folder
    assert picker._auditioned_path == auditioned
    assert v3_system.ws_bridge.sent == before


def test_nav_click_file_auditions_and_apply_cancel_restore(
    v3_system: SystemFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library(tmp_path, monkeypatch)
    original = root / "Boost Pedal Pack" / "IBANEZ TS 808 (MOD).nam"
    plugin = _nam_plugin("nam", str(original))
    _install(v3_system, plugin)
    handler = v3_system.handler
    bridge = v3_system.ws_bridge
    win, picker = _open_picker(v3_system)
    picker._load_folder("Boost Pedal Pack", audition_first=False)
    picker.sel_widget(picker._rows_by_filename["FORTIN GRIND.nam"])
    nav_click(handler)
    latest = str(root / "Boost Pedal Pack" / "FORTIN GRIND.nam")
    assert bridge.sent_paths_for("nam", NAM_MODEL)[-1] == latest

    picker.sel_widget(picker._apply_btn)
    nav_click(handler)
    assert handler.lcd.pstack.current is win
    assert win.decorator is not None and win.decorator.title.text == "FORTIN GRIND"
    assert plugin.display_name == "FORTIN GRIND"

    # Reopen: original is now the applied model; audition another and Cancel restores it.
    win.sel_widget(win._file_row)
    nav_click(handler)
    picker = cast(ModelPickerPanel, handler.lcd.pstack.current)
    picker._load_folder("", audition_first=False)
    picker.sel_widget(picker._rows_by_filename["Root.nam"])
    nav_click(handler)
    assert bridge.sent_paths_for("nam", NAM_MODEL)[-1] == str(root / "Root.nam")
    picker.sel_widget(picker._cancel_btn)
    nav_click(handler)
    assert bridge.sent_paths_for("nam", NAM_MODEL)[-1] == latest
    assert plugin.display_name == "FORTIN GRIND"
    assert handler.lcd.pstack.current is win
    assert picker not in handler.lcd.pstack.stack


def test_cancel_restores_empty_and_outside_library_and_ttl_escaped(
    v3_system: SystemFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library(tmp_path, monkeypatch)
    bridge = v3_system.ws_bridge
    handler = v3_system.handler

    # Originally empty slot.
    plugin = _nam_plugin("nam", "")
    _install(v3_system, plugin)
    win, picker = _open_picker(v3_system)
    picker._load_folder("Boost Pedal Pack", audition_first=False)
    picker.sel_widget(picker._rows_by_filename["FORTIN GRIND.nam"])
    nav_click(handler)
    picker.sel_widget(picker._cancel_btn)
    nav_click(handler)
    assert bridge.sent_paths_for("nam", NAM_MODEL)[-1] == ""
    assert handler.lcd.pstack.current is win

    # Original outside the library, private copy in the pedalboard bundle.
    outside = tmp_path / "Private Model.nam"
    outside.write_text("model")
    plugin = _nam_plugin("nam", str(outside))
    _install(v3_system, plugin)
    win, picker = _open_picker(v3_system)
    assert picker._current_folder == ""
    picker.sel_widget(picker._rows_by_filename["Root.nam"])
    nav_click(handler)
    picker.sel_widget(picker._cancel_btn)
    nav_click(handler)
    assert bridge.sent_paths_for("nam", NAM_MODEL)[-1] == str(outside)

    # Saved effect TTL only: relative URI-escaped path resolves through the bundle.
    bundle = tmp_path / "Board.pedalboard"
    effect = bundle / "effect-7"
    effect.mkdir(parents=True)
    os.symlink(root / "Boost Pedal Pack" / "IBANEZ TS 808 (MOD).nam", effect / "IBANEZ TS 808 (MOD).nam")
    (effect / "effect.ttl").write_text(
        "<http://github.com/mikeoliphant/neural-amp-modeler-lv2#model> <IBANEZ%20TS%20808%20(MOD).nam> .\n"
    )
    ttl_custom = lookup(NAM_URI, str(bundle), 7)
    assert ttl_custom.extra_data == NamData(model_path=os.path.realpath(root / "Boost Pedal Pack" / "IBANEZ TS 808 (MOD).nam"))
    plugin = Plugin(
        "nam",
        {BYPASS_SYMBOL: Parameter({"shortName": "bypass", "symbol": ":bypass", "ranges": {"minimum": 0, "maximum": 1}}, 0.0, None, "nam")},
        {},
        "Simulator",
        uri=NAM_URI,
        customization=ttl_custom,
        bundle_path=str(bundle),
        instance_number=7,
    )
    _install(v3_system, plugin)
    _, picker = _open_picker(v3_system)
    assert picker._current_folder == "Boost Pedal Pack"
    picker.sel_widget(picker._rows_by_filename["FORTIN GRIND.nam"])
    nav_click(handler)
    picker.sel_widget(picker._cancel_btn)
    nav_click(handler)
    assert bridge.sent_paths_for("nam", NAM_MODEL)[-1] == os.path.realpath(
        root / "Boost Pedal Pack" / "IBANEZ TS 808 (MOD).nam"
    )


def test_rejected_send_keeps_previous_audition_and_allows_cancel_retry(
    v3_system: SystemFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library(tmp_path, monkeypatch)
    original = root / "Boost Pedal Pack" / "IBANEZ TS 808 (MOD).nam"
    plugin = _nam_plugin("nam", str(original))
    _install(v3_system, plugin)
    handler = v3_system.handler
    bridge = v3_system.ws_bridge
    _, picker = _open_picker(v3_system)

    bridge.connected = False
    picker.sel_widget(picker._rows_by_filename["FORTIN GRIND.nam"])
    nav_click(handler)
    assert picker._error
    assert picker._auditioned_path == str(original)
    assert bridge.sent_paths_for("nam", NAM_MODEL) == []

    # Restoring the original cannot be sent either: stay open, then retry after reconnect.
    bridge.connected = True
    picker.sel_widget(picker._rows_by_filename["FORTIN GRIND.nam"])
    nav_click(handler)
    latest = str(root / "Boost Pedal Pack" / "FORTIN GRIND.nam")
    assert bridge.sent_paths_for("nam", NAM_MODEL)[-1] == latest
    bridge.connected = False
    picker.sel_widget(picker._cancel_btn)
    nav_click(handler)
    assert handler.lcd.pstack.current is picker
    assert picker._error
    assert picker._auditioned_path == latest
    bridge.connected = True
    nav_click(handler)
    assert handler.lcd.pstack.current is not picker
    assert bridge.sent_paths_for("nam", NAM_MODEL)[-1] == str(original)


def test_external_update_and_plugin_removal_and_two_instances_independent(
    v3_system: SystemFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library(tmp_path, monkeypatch)
    handler = v3_system.handler
    bridge = v3_system.ws_bridge
    one = _nam_plugin("nam1", str(root / "Root.nam"))
    two = _nam_plugin("nam2", str(root / "Boost Pedal Pack" / "FORTIN GRIND.nam"))
    _install(v3_system, one)
    win, picker = _open_picker(v3_system)
    picker._load_folder("Boost Pedal Pack", audition_first=False)
    picker.sel_widget(picker._rows_by_filename["FORTIN GRIND.nam"])
    nav_click(handler)
    picker.sel_widget(picker._apply_btn)
    nav_click(handler)
    assert bridge.sent_paths_for("nam1", NAM_MODEL)[-1] == str(root / "Boost Pedal Pack" / "FORTIN GRIND.nam")
    assert bridge.sent_paths_for("nam2", NAM_MODEL) == []

    # Second instance edits independently, and an external web-UI update reconciles it.
    _install(v3_system, two)
    win, picker = _open_picker(v3_system)
    external = str(root / "Boost Pedal Pack" / "TC Spark Booster.nam")
    bridge.inject(f"patch_set /graph/nam2 1 {NAM_MODEL} p {external}")
    handler.poll_ws_messages()
    picker.tick()
    assert two.display_name == "TC Spark Booster"
    assert picker._auditioned_path == external
    assert picker._rows_by_filename["TC Spark Booster.nam"]._auditioned
    assert bridge.sent_paths_for("nam1", NAM_MODEL)[-1] == str(root / "Boost Pedal Pack" / "FORTIN GRIND.nam")

    # Plugin removal dismisses the picker and parameter window without sending a stale change.
    before = len(bridge.sent)
    bridge.inject("remove /graph/nam2")
    handler.poll_ws_messages()
    handler.poll_lcd_updates()
    assert picker not in handler.lcd.pstack.stack
    assert win not in handler.lcd.pstack.stack
    assert len(bridge.sent) == before


def test_picker_visuals_scroll_and_long_name_ping_pong(
    v3_system: SystemFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, snapshot
) -> None:
    _library(tmp_path, monkeypatch)
    root = tmp_path / "NAM Models"
    long_folder = root / "Long Folder Name For The Picker Header"
    long_folder.mkdir()
    long_names = [
        f"Very Long Model Name With Many Words {i:02d} To Scroll Across The Row.nam" for i in range(12)
    ]
    for name in long_names:
        (long_folder / name).write_text("model")
    original = str(long_folder / long_names[0])
    plugin = _nam_plugin("nam", original)
    _install(v3_system, plugin)
    handler = v3_system.handler
    _, picker = _open_picker(v3_system)
    handler.poll_lcd_updates()
    snapshot("initial")

    # More files than fit scrolls; the selected long name ping-pongs while the check stays right.
    for _ in range(9):
        nav_step(handler, 1)
        handler.poll_lcd_updates()
    snapshot("scrolled")
    assert picker._listing is not None and picker._listing.virtual
    selected = cast(ModelRow, picker.sel_ref)
    assert selected.selected
    start_x = selected._check.box.x0 if selected._check.box is not None else 0
    with monkeypatch.context() as patch_ctx:
        for tick in range(35):
            patch_ctx.setattr("time.monotonic", lambda t=tick: 1000.0 + t / 10.0)
            picker.tick()
    assert selected.name.scroll_offset > 0
    assert selected._check.box is not None and selected._check.box.x0 == start_x
    snapshot("scrolling")

    # Long folder menu remains readable and has no back row.
    picker.sel_widget(picker._title)
    nav_click(handler)
    handler.poll_lcd_updates()
    menu = cast(Menu, handler.lcd.pstack.current)
    assert menu.items and menu.items[-1][0] != "\u2b05"
    snapshot("folder_menu")


def test_parameter_window_empty_model_and_numeric_dials_behavior(
    v3_system: SystemFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _library(tmp_path, monkeypatch)
    plugin = _nam_plugin("nam", "")
    _install(v3_system, plugin)
    handler = v3_system.handler
    win = _open_window(v3_system)
    assert win._file_row is not None
    assert win._file_row._value == ""
    # Tweak1 edits the selected numeric ring; the Model row remains present and NAV-reachable.
    assert win.sel_ref in win._slot_widgets
    before = plugin.parameters[Symbol("input_level")].value
    _tweak(handler, 1, 1)
    assert plugin.parameters[Symbol("input_level")].value != before
    win.sel_widget(win._file_row)
    nav_click(handler)
    assert isinstance(handler.lcd.pstack.current, ModelPickerPanel)


def test_board_change_and_disconnect_do_not_send_stale_model(
    v3_system: SystemFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library(tmp_path, monkeypatch)
    plugin = _nam_plugin("nam", str(root / "Boost Pedal Pack" / "IBANEZ TS 808 (MOD).nam"))
    _install(v3_system, plugin)
    handler = v3_system.handler
    bridge = v3_system.ws_bridge
    _, picker = _open_picker(v3_system)
    picker._load_folder("Boost Pedal Pack", audition_first=False)
    picker.sel_widget(picker._rows_by_filename["FORTIN GRIND.nam"])
    nav_click(handler)
    before = len(bridge.sent)

    # External board switch dismisses the picker without restoring the stale original.
    other = handler.pedalboards["/path/to/new.pedalboard"]
    other.plugins = [_nam_plugin("other", "")]
    handler.set_current_pedalboard(other)
    handler.poll_lcd_updates()
    assert picker not in handler.lcd.pstack.stack
    assert len(bridge.sent) == before

    # Loading window blocks outbound path sends until loading_end.
    bridge.inject("loading_start 0")
    handler.poll_ws_messages()
    assert not handler.send_plugin_path_property(other.plugins[0], NAM_MODEL, "/tmp/x.nam")
    assert len(bridge.sent) == before
    bridge.inject("loading_end 0")
    handler.poll_ws_messages()


def test_picker_uses_metadata_property_uri_when_auditioning(
    v3_system: SystemFixture, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _library(tmp_path, monkeypatch)
    custom_uri = "http://example.com/nam#modelFile"
    info = {
        "name": "NAM",
        "category": ["Simulator"],
        "parameters": [
            {"valid": True, "readable": False, "writable": True, "uri": custom_uri, "type": ATOM_PATH},
        ],
    }
    original = str(root / "Boost Pedal Pack" / "IBANEZ TS 808 (MOD).nam")
    plugin = _nam_plugin("nam", original, info=info)
    _install(v3_system, plugin)
    handler = v3_system.handler
    _, picker = _open_picker(v3_system)
    picker._load_folder("Boost Pedal Pack", audition_first=False)
    picker.sel_widget(picker._rows_by_filename["FORTIN GRIND.nam"])
    nav_click(handler)
    assert v3_system.ws_bridge.sent_paths_for("nam", custom_uri)[-1] == str(
        root / "Boost Pedal Pack" / "FORTIN GRIND.nam"
    )
    # Incoming feedback on the metadata URI updates the tile and open picker.
    external = str(root / "Boost Pedal Pack" / "TC Spark Booster.nam")
    v3_system.ws_bridge.inject(f"patch_set /graph/nam 1 {custom_uri} p {external}")
    handler.poll_ws_messages()
    picker.tick()
    assert plugin.display_name == "TC Spark Booster"
    assert picker._auditioned_path == external


def test_metadata_property_uri_and_literal_percent_path(tmp_path: Path) -> None:
    custom = "http://example.com/nam#modelFile"
    info = {
        "name": "NAM",
        "parameters": [
            {"writable": True, "uri": custom, "type": ATOM_PATH, "fileTypes": ["nammodel"]},
        ],
    }
    plugin = _nam_plugin("nam", "", info=info)
    assert nam_model_property(plugin) == custom
    path = tmp_path / "100% real (model).nam"
    path.write_text("model")
    plugin.set_extra_data(NamData(model_path=str(path)))
    assert plugin.display_name == "100% real (model)"

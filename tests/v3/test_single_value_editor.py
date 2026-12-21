"""Single-value plugin editing through the real panel and input dispatch."""

import pygame
import pytest

from common.parameter import Parameter, PortInfo
from pistomp.input.event import EncoderEvent
from plugins.parameter_window import ParameterWindow
from plugins.single_value_window import SingleValueWindow, eligible_parameter
from tests.v3.nav_helpers import nav_click, nav_step
from uilib.menu import Menu
from uilib.misc import InputEvent
from uilib.parameterdialog import Parameterdialog


def make_single(make_plugin, *, properties=(), choices=(), minimum=0.0, maximum=1.0, value=0.0):
    port: PortInfo = {
        "symbol": "value",
        "name": "Value",
        "properties": list(properties),
        "ranges": {"minimum": minimum, "maximum": maximum, "default": minimum},
        "scalePoints": [{"label": label, "value": n} for label, n in choices],
    }
    parameter = Parameter(port, value, None, "single")
    plugin = make_plugin("single", parameters={parameter.symbol: parameter})
    plugin.info = {"ports": {"control": {"input": [port]}}, "parameters": []}
    plugin.pedalboard_snapshot = {symbol: p.value for symbol, p in plugin.parameters.items()}
    return plugin, parameter


def open_single(system, plugin):
    handler = system.handler
    assert handler.current
    handler.current.pedalboard.plugins = [plugin]
    handler.current.pedalboard.connections = []
    handler.lcd.link_data(handler.pedalboard_list, handler.current, system.hw.footswitches)
    handler.lcd.draw_main_panel()
    handler.lcd.main_panel.sel_widget(handler.lcd.w_plugins[0])
    handler.lcd.main_panel.input_event(InputEvent.LONG_CLICK)
    handler.poll_lcd_updates()
    return handler.lcd.pstack.current


def tweak_one(system, rotations=1):
    controller = next(c for c in system.hw.encoders if c.id == 1)
    system.handler.handle(EncoderEvent(controller=controller, rotations=rotations))
    system.handler.poll_lcd_updates()


def test_grid_focus_is_independent_and_tweak_edits_applied_value(v3_system, make_plugin, snapshot):
    plugin, param = make_single(make_plugin, properties=("enumeration",),
                                choices=(("One", 0), ("Two", 7), ("Three", 42)), maximum=42)
    window = open_single(v3_system, plugin)
    assert isinstance(window, SingleValueWindow)
    snapshot("grid")
    assert v3_system.ws_bridge.sent_values_for("single", "value") == []
    nav_step(v3_system.handler, 1)
    assert param.value == 0
    nav_click(v3_system.handler)
    assert param.value == 7
    nav_step(v3_system.handler, 3)
    tweak_one(v3_system)
    assert param.value == 42
    assert v3_system.ws_bridge.sent_values_for("single", "value")[-1] == 42
    selection = window.sel_ref
    sent = list(v3_system.ws_bridge.sent)
    param.reconcile(0)
    v3_system.handler.poll_lcd_updates()
    assert window.sel_ref is selection
    assert v3_system.ws_bridge.sent == sent


@pytest.mark.parametrize("count,grid", [(2, True), (6, True), (7, False)])
def test_enum_grid_boundary(v3_system, make_plugin, count, grid, snapshot):
    choices = tuple((str(i), i) for i in range(count))
    plugin, _ = make_single(make_plugin, properties=("enumeration",), choices=choices, maximum=count - 1)
    window = open_single(v3_system, plugin)
    assert isinstance(window, SingleValueWindow)
    assert (window.kind == "grid") is grid
    if count == 6:
        snapshot("six_choices")


@pytest.mark.parametrize("sentinel", ["Any", "Off"])
def test_channel_graph_tracks_external_edits(v3_system, make_plugin, snapshot, sentinel):
    choices = ((sentinel, 0), *((f"{i:02d}", i) for i in range(1, 17)))
    plugin, param = make_single(make_plugin, properties=("enumeration",), choices=choices, maximum=16, value=8)
    window = open_single(v3_system, plugin)
    assert isinstance(window, SingleValueWindow)
    assert window.kind == "enum_graph"
    snapshot("channel_midpoint")
    param.reconcile(0)
    v3_system.handler.poll_lcd_updates()
    snapshot("channel_any")
    param.reconcile(16)
    v3_system.handler.poll_lcd_updates()
    snapshot("channel_max")
    nav_click(v3_system.handler)
    assert isinstance(v3_system.handler.lcd.pstack.current, Parameterdialog)
    snapshot("channel_dialog")
    nav_click(v3_system.handler)
    selection = window.sel_ref
    sent = list(v3_system.ws_bridge.sent)
    param.reconcile(12)
    v3_system.handler.poll_lcd_updates()
    assert window.sel_ref is selection
    assert v3_system.ws_bridge.sent == sent
    regions = []
    refresh = window.body.refresh

    def capture(box=None):
        regions.append(box)
        refresh(box)

    window.body.refresh = capture
    tweak_one(v3_system)
    assert param.value == 13
    assert window.body.box is not None
    width = window.body.box.width
    assert regions and all(box is not None and box.width < width for box in regions)
    surface = v3_system.handler.lcd.pstack.surface
    before = pygame.image.tobytes(surface, "RGB")
    refresh()
    assert pygame.image.tobytes(surface, "RGB") == before


def test_large_categorical_enum_uses_existing_choice_picker(v3_system, make_plugin):
    choices = tuple((f"Mode {i}", i) for i in range(7))
    plugin, _ = make_single(make_plugin, properties=("enumeration",), choices=choices, maximum=6)
    assert isinstance(open_single(v3_system, plugin), ParameterWindow)
    nav_click(v3_system.handler)
    assert isinstance(v3_system.handler.lcd.pstack.current, Menu)


def test_integer_parameter_uses_graph(v3_system, make_plugin, snapshot):
    plugin, param = make_single(make_plugin, properties=("integer",), minimum=0, maximum=100, value=50)
    window = open_single(v3_system, plugin)
    assert isinstance(window, SingleValueWindow)
    snapshot("integer_graph")
    nav_click(v3_system.handler)
    snapshot("integer_dialog")
    nav_step(v3_system.handler, 1)
    assert param.value == 51


def test_asset_plugin_uses_overview(v3_system, make_plugin):
    plugin, _ = make_single(make_plugin)
    assert plugin.info is not None
    plugin.info["parameters"] = [{"writable": True}]
    assert isinstance(open_single(v3_system, plugin), ParameterWindow)


def test_ordered_enum_dialog_uses_declared_sparse_values(v3_system, make_plugin):
    choices = tuple((str(i), i * 7) for i in range(7))
    plugin, param = make_single(make_plugin, properties=("enumeration",), choices=choices, maximum=42)
    window = open_single(v3_system, plugin)
    assert isinstance(window, SingleValueWindow)
    nav_click(v3_system.handler)
    dialog = v3_system.handler.lcd.pstack.current
    assert isinstance(dialog, Parameterdialog)
    assert v3_system.ws_bridge.sent_values_for("single", "value") == []
    nav_step(v3_system.handler, 1)
    assert param.value == 7
    tweak_one(v3_system)
    assert param.value == 14
    nav_click(v3_system.handler)
    assert v3_system.handler.lcd.pstack.current is window


def test_toggle_click_uses_declared_endpoints(v3_system, make_plugin, snapshot):
    plugin, param = make_single(make_plugin, properties=("toggled",), minimum=-2, maximum=5, value=-2)
    window = open_single(v3_system, plugin)
    assert isinstance(window, SingleValueWindow)
    snapshot("off")
    nav_click(v3_system.handler)
    assert param.value == 5
    v3_system.handler.poll_lcd_updates()
    snapshot("toggle")
    nav_step(v3_system.handler, 1)
    v3_system.handler.poll_lcd_updates()
    snapshot("footer_focus")
    nav_step(v3_system.handler, -1)
    nav_click(v3_system.handler)
    assert param.value == -2


def test_numeric_tweak_does_not_repaint_the_whole_body(v3_system, make_plugin):
    plugin, _ = make_single(make_plugin, value=0.5)
    window = open_single(v3_system, plugin)
    assert isinstance(window, SingleValueWindow)
    regions = []
    refresh = window.body.refresh

    def capture(box=None):
        regions.append(box)
        refresh(box)

    window.body.refresh = capture
    tweak_one(v3_system, 3)
    assert regions
    assert window.body.box is not None
    width = window.body.box.width
    assert all(box is not None and box.width < width for box in regions)


def test_numeric_open_close_is_read_only(v3_system, make_plugin, snapshot):
    plugin, param = make_single(make_plugin, value=0.5)
    window = open_single(v3_system, plugin)
    assert isinstance(window, SingleValueWindow)
    snapshot("numeric")
    nav_click(v3_system.handler)
    assert isinstance(v3_system.handler.lcd.pstack.current, Parameterdialog)
    nav_click(v3_system.handler)
    assert v3_system.handler.lcd.pstack.current is window
    assert param.value == 0.5
    assert v3_system.ws_bridge.sent_values_for("single", "value") == []


@pytest.mark.parametrize("properties", [("trigger", "toggled"), ("tapTempo", "logarithmic"), ("sampleRate",)])
def test_special_ports_do_not_open_direct_editor(make_plugin, properties):
    plugin, _ = make_single(make_plugin, properties=properties)
    assert eligible_parameter(plugin) is None


def test_assets_and_unhydrated_ports_block_direct_editor(make_plugin):
    plugin, _ = make_single(make_plugin)
    assert eligible_parameter(plugin) is not None
    assert plugin.info is not None
    plugin.info["parameters"] = [{"writable": True}]
    assert eligible_parameter(plugin) is None
    plugin.info["parameters"] = []
    plugin.info["ports"]["control"]["input"].append({"symbol": "missing"})
    assert eligible_parameter(plugin) is None


def test_fixed_range_does_not_open_direct_editor(make_plugin):
    plugin, _ = make_single(make_plugin, minimum=1, maximum=1, value=1)
    assert eligible_parameter(plugin) is None

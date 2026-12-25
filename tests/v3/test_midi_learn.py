"""MIDI learn in mod-ui (midi_map WS broadcast) binds a hardware control to a
plugin parameter live, so the LCD reflects it without a pedalboard reload."""

import pytest

import common.util as util
from common.contexts import ControlClass, EventKind, MidiCcEffect, ParamEffect
from common.parameter import BYPASS_SYMBOL, Parameter, PortInfo, Symbol
from common.parameter_editing import EditContext
from tests.types import SystemFixture
from plugins.parameter_window import ParameterWindow
from uilib.misc import InputEvent
from uilib.parameterdialog import Parameterdialog

LOG_PORT: PortInfo = {
    "shortName": "HP",
    "symbol": "hpfreq",
    "ranges": {"minimum": 30.0, "maximum": 800.0},
    "properties": ["logarithmic"],
}


def _binding_for(hw, controller):
    """The 'channel:cc' key under which a controller is registered."""
    return next(k for k, v in hw.controllers.items() if v is controller)


def test_v3_midi_learn_binds_footswitch_live(v3_system: SystemFixture, make_plugin, snapshot):
    """A midi_map for a footswitch's CC binds it to the plugin :bypass and updates
    just that footswitch on the LCD — no reload, plugin tiles untouched."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current and handler.lcd

    fs0 = hw.footswitches[0]
    channel, cc = _binding_for(hw, fs0).split(":")

    plugin = make_plugin("noise", category="Utility", bypassed=False)
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()
    snapshot("unbound")

    ws_bridge.inject(f"midi_map /graph/noise :bypass {channel} {cc} 0.0 1.0")
    handler.poll_ws_messages()

    assert fs0.parameter is plugin.parameters[BYPASS_SYMBOL]
    assert fs0 in plugin.controllers
    snapshot("bound")


def test_v3_midi_learn_replay_is_idempotent(v3_system: SystemFixture, make_plugin):
    """The connect-dump rebroadcasts midi_map for existing mappings; a replay that
    matches the current binding is a no-op (no duplicate controllers)."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current

    fs0 = hw.footswitches[0]
    channel, cc = _binding_for(hw, fs0).split(":")

    plugin = make_plugin("noise", bypassed=False)
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()

    msg = f"midi_map /graph/noise :bypass {channel} {cc} 0.0 1.0"
    ws_bridge.inject(msg)
    ws_bridge.inject(msg)
    handler.poll_ws_messages()

    assert plugin.controllers.count(fs0) == 1


def test_v3_param_set_syncs_bound_footswitch(v3_system: SystemFixture, make_plugin, make_parameter):
    """A non-:bypass param_set (e.g. connect-dump or external change) syncs the
    footswitch bound to that param — its toggled state mirrors mod-ui's value."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current

    fs0 = hw.footswitches[0]
    channel, cc = _binding_for(hw, fs0).split(":")

    solo = make_parameter("Solo", "mixer", value=0.0)
    plugin = make_plugin("mixer", bypassed=False, parameters={"solo": solo})
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()

    ws_bridge.inject(f"midi_map /graph/mixer solo {channel} {cc} 0.0 1.0")
    handler.poll_ws_messages()
    assert fs0.parameter is solo
    assert fs0.toggled is False  # value 0.0 → off

    ws_bridge.inject("param_set /graph/mixer solo 1.0")
    handler.poll_ws_messages()
    assert solo.value == 1.0
    assert fs0.toggled is True  # synced on → LED/keycap on


def test_v3_midi_learn_updates_physical_extents(v3_system: SystemFixture, make_plugin, make_parameter):
    """A custom MIDI mapping range changes physical CC conversion; the UI keeps the declared range."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current

    enc1 = next(e for e in hw.encoders if getattr(e, "id", None) == 1)
    channel, cc = _binding_for(hw, enc1).split(":")

    gain = make_parameter("Gain", "noise", value=0.25)
    assert (gain.minimum, gain.maximum) == (0.0, 1.0)
    plugin = make_plugin("noise", bypassed=False, parameters={"gain": gain})
    handler.current.pedalboard.plugins = [plugin]
    ws_bridge.inject(f"midi_map /graph/noise gain {channel} {cc} 0.0 0.5")
    handler.poll_ws_messages()

    assert (gain.minimum, gain.maximum) == (0.0, 0.5)


def test_v3_midi_learn_uses_mapping_for_physical_grid_and_declared_ui_range(
    v3_system: SystemFixture, make_plugin, make_parameter, snapshot
):
    """A physical control uses the mapping range while the UI uses the declared range."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current

    enc1 = next(e for e in hw.encoders if getattr(e, "id", None) == 1)
    channel, cc = _binding_for(hw, enc1).split(":")

    gain = make_parameter("Gain", "noise", value=0.15)
    plugin = make_plugin("noise", bypassed=False, parameters={"gain": gain})
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()

    ws_bridge.inject(f"midi_map /graph/noise gain {channel} {cc} 0.1 0.2")
    handler.poll_ws_messages()
    assert enc1.parameter is gain
    assert (gain.minimum, gain.maximum) == (0.1, 0.2)

    physical_context = EditContext(
        gain,
        handler.parameter_value_commit,
        grid_range=(gain.minimum, gain.maximum),
    )
    handler.lcd.display_parameter_value(physical_context, gain.value)
    snapshot("bound_0p15")

    for _ in range(200):
        enc1.refresh(1)
    assert gain.value == 0.2
    assert enc1.bar_midi_value() == 127
    snapshot("max_0p20")

    for _ in range(200):
        enc1.refresh(-1)
    assert gain.value == 0.1
    assert enc1.bar_midi_value() == 0
    snapshot("min_0p10")


def test_v3_log_parameter_dialog_paints_geometric_curve(v3_system: SystemFixture, make_plugin, snapshot):
    """The dial for a log port paints the geometric envelope — the same curve
    the step grid and mod-host's CC lattice use — with the current value's fill
    matching where a detent puts it."""
    handler = v3_system.handler
    hw = v3_system.hw

    assert handler.current and handler.lcd

    freq = Parameter(LOG_PORT, 155.0, None, "eq")  # geometric midpoint: half the bars fill
    plugin = make_plugin("eq", bypassed=False, parameters={"hpfreq": freq})
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()

    handler.lcd.open_parameter_editor(EditContext(freq, handler.parameter_ui_value_commit))
    snapshot("log_dialog_midpoint")


def test_v3_midi_learn_logarithmic_cc_round_trips(v3_system: SystemFixture, make_plugin):
    """A logarithmic port (x42-eq highpass, 30..800 Hz) bound to a tweak must emit
    a CC that inverts mod-host's *geometric* CC->value map, so MOD-UI lands on the
    dialed value — not a much smaller one. bar_midi_value used to map linearly,
    which for a log taper collapses toward the bottom of the range."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current

    enc1 = next(e for e in hw.encoders if e.id == 1)
    channel, cc = _binding_for(hw, enc1).split(":")

    freq = Parameter(LOG_PORT, 400.0, None, "eq")
    plugin = make_plugin("eq", bypassed=False, parameters={"hpfreq": freq})
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()

    ws_bridge.inject(f"midi_map /graph/eq hpfreq {channel} {cc} 30.0 800.0")
    handler.poll_ws_messages()
    assert enc1.parameter is freq

    # mod-host decodes the CC we emit geometrically over [30, 800]. Feeding our CC
    # back through that map must return ~400 Hz (within one CC step), the value the
    # user set — a linear emit would decode to ~145 Hz.
    emitted_cc = enc1.bar_midi_value()
    mod_host_value = util.from_normalized(emitted_cc / 127.0, 30.0, 800.0, logarithmic=True)
    assert abs(mod_host_value - 400.0) < 12.0
    # Guard the regression explicitly: the old linear CC would land far too low.
    assert emitted_cc > 90


def test_v3_log_parameter_commit_emits_tapered_cc(v3_system: SystemFixture, make_plugin):
    """A committed edit of a mapped log port rides its encoder's CC sink, and that
    sink applies the same geometric inverse the bar does — the wire value, not just
    the display, has to invert mod-host's taper."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current

    enc1 = next(e for e in hw.encoders if e.id == 1)
    channel, cc = _binding_for(hw, enc1).split(":")

    freq = Parameter(LOG_PORT, 30.0, None, "eq")
    plugin = make_plugin("eq", bypassed=False, parameters={"hpfreq": freq})
    handler.current.pedalboard.plugins = [plugin]
    handler.bind_current_pedalboard()

    ws_bridge.inject(f"midi_map /graph/eq hpfreq {channel} {cc} 30.0 800.0")
    handler.poll_ws_messages()

    hw.midiout.send_message.reset_mock()
    handler.parameter_value_commit(freq, 400.0)

    sent_cc = hw.midiout.send_message.call_args[0][0][2]
    assert sent_cc == enc1.to_midi(400.0)
    assert abs(util.from_normalized(sent_cc / 127.0, 30.0, 800.0, logarithmic=True) - 400.0) < 12.0


def test_v3_midi_learn_external_controller_is_not_wired(v3_system: SystemFixture, make_plugin, make_parameter):
    """A midi_map whose channel:CC collides with an externally-routed control is
    recorded but not wired, matching the board-load guard (_bind_plugin_parameters).
    Wiring it would replace the control's synthetic external parameter, and a
    dialog commit would go out the external port instead of updating mod-host."""
    from pistomp.controller import RoutingInfo

    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current

    enc1 = next(e for e in hw.encoders if getattr(e, "id", None) == 1)
    key = _binding_for(hw, enc1)
    channel, cc = key.split(":")
    hw.external_routing[enc1] = RoutingInfo.external("My MIDI Device")

    gain = make_parameter("Gain", "noise", value=0.5)
    plugin = make_plugin("noise", bypassed=False, parameters={"gain": gain})
    handler.current.pedalboard.plugins = [plugin]

    ws_bridge.inject(f"midi_map /graph/noise gain {channel} {cc} 0.0 1.0")
    handler.poll_ws_messages()

    assert gain.binding == key
    assert handler.current.control_for(gain) is None
    assert enc1.parameter is not gain
    assert enc1 not in plugin.controllers
    rows = handler.effective_table.layers[0].rows.get((ControlClass.ANALOG, EventKind.ROTATE), [])
    assert not any(r.control.id == key and isinstance(r.effects[0], ParamEffect) for r in rows)


def test_v3_midi_learn_external_expression_cc_shows_tile(
    v3_system: SystemFixture, make_plugin, make_parameter, snapshot
):
    """CC 11 learned onto a parameter with no control of ours is an external pedal.
    Its tile survives the connect-dump replay and clears when the map is removed."""
    handler = v3_system.handler
    ws_bridge = v3_system.ws_bridge
    assert handler.current

    gain = make_parameter("Gain", "noise", value=0.5)
    plugin = make_plugin("noise", bypassed=False, parameters={"gain": gain})
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, v3_system.hw.footswitches)
    handler.lcd.draw_main_panel()
    snapshot("unmapped")

    ws_bridge.inject("midi_map /graph/noise gain 0 11 0.0 1.0")
    handler.poll_ws_messages()
    key = f"noise:{gain.name}"
    assert handler.current.analog_controllers[key].get("id") == 0
    assert gain.binding == "0:11"
    snapshot("mapped")

    ws_bridge.inject("midi_map /graph/noise gain 0 11 0.0 1.0")
    handler.poll_ws_messages()
    assert key in handler.current.analog_controllers
    snapshot("mapped")

    ws_bridge.inject("param_set /graph/noise gain 0.800000")
    handler.poll_ws_messages()
    snapshot("pedal_moved")

    ws_bridge.inject("midi_map /graph/noise gain -1 -1 0.0 1.0")
    handler.poll_ws_messages()
    assert key not in handler.current.analog_controllers
    snapshot("unmapped")


def test_v3_midi_learn_external_expression_to_external_controller_clears_tile(
    v3_system: SystemFixture, make_plugin, make_parameter
):
    """Moving the map from the pedal to an externally-routed control drops the tile."""
    from pistomp.controller import RoutingInfo

    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge
    assert handler.current

    enc1 = next(e for e in hw.encoders if e.id == 1)
    channel, cc = _binding_for(hw, enc1).split(":")
    hw.external_routing[enc1] = RoutingInfo.external("My MIDI Device")

    gain = make_parameter("Gain", "noise", value=0.5)
    plugin = make_plugin("noise", bypassed=False, parameters={"gain": gain})
    handler.current.pedalboard.plugins = [plugin]

    ws_bridge.inject("midi_map /graph/noise gain 0 11 0.0 1.0")
    handler.poll_ws_messages()
    assert f"noise:{gain.name}" in handler.current.analog_controllers

    ws_bridge.inject(f"midi_map /graph/noise gain {channel} {cc} 0.0 1.0")
    handler.poll_ws_messages()
    assert f"noise:{gain.name}" not in handler.current.analog_controllers


def test_v3_midi_learn_external_expression_log_bar(v3_system: SystemFixture, make_plugin):
    """The expression tile's bar projects a logarithmic port geometrically,
    the same way a bound analog control's or encoder's bar does."""
    handler = v3_system.handler
    ws_bridge = v3_system.ws_bridge
    param = Parameter(LOG_PORT, 30.0, None, "noise")
    plugin = make_plugin("noise", bypassed=False, parameters={"hpfreq": param})
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, v3_system.hw.footswitches)
    handler.lcd.draw_main_panel()
    ws_bridge.inject("midi_map /graph/noise hpfreq 0 11 30.0 800.0")
    handler.poll_ws_messages()

    icon = next(w for w in handler.lcd.w_controls if w.object is None and w.progress is not None)
    param.reconcile(util.from_normalized(0.5, 30.0, 800.0, True))
    assert icon.progress == pytest.approx(0.5)


def test_v3_midi_learn_unknown_instance_is_ignored(v3_system: SystemFixture, make_plugin):
    """A midi_map for an instance we don't have is a safe no-op."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current

    fs0 = hw.footswitches[0]
    channel, cc = _binding_for(hw, fs0).split(":")

    plugin = make_plugin("noise", bypassed=False)
    handler.current.pedalboard.plugins = [plugin]

    ws_bridge.inject(f"midi_map /graph/other :bypass {channel} {cc} 0.0 1.0")
    handler.poll_ws_messages()

    assert fs0.parameter is None
    assert fs0 not in plugin.controllers


def test_v3_midi_learn_adds_table_row_for_encoder(v3_system: SystemFixture, make_plugin, make_parameter):
    """A midi_map for an encoder's CC adds a ParamEffect ROTATE row to the
    pedalboard layer so _handle_encoder dispatch and badges reflect the
    live-learned binding without a pedalboard reload."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current

    enc1 = next(e for e in hw.encoders if getattr(e, "id", None) == 1)
    channel, cc = _binding_for(hw, enc1).split(":")

    gain = make_parameter("Gain", "noise", value=0.5)
    plugin = make_plugin("noise", bypassed=False, parameters={"gain": gain})
    handler.current.pedalboard.plugins = [plugin]

    ws_bridge.inject(f"midi_map /graph/noise gain {channel} {cc} 0.0 1.0")
    handler.poll_ws_messages()

    rows = handler.effective_table.layers[0].rows.get((ControlClass.ANALOG, EventKind.ROTATE), [])
    matched = [r for r in rows if r.control.id == _binding_for(hw, enc1)]
    assert len(matched) == 1
    effect = matched[0].effects[0]
    assert isinstance(effect, ParamEffect)
    assert effect.plugin is plugin
    assert effect.symbol == Symbol("gain")


def test_v3_midi_learn_updates_open_plugin_menu_badge(v3_system: SystemFixture, make_plugin, make_parameter):
    """An open ParameterWindow reflects MIDI learn and unlearn without reopening."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge
    lcd = handler.lcd

    assert handler.current and lcd

    enc1 = next(e for e in hw.encoders if e.id == 1)
    channel, cc = _binding_for(hw, enc1).split(":")

    params = {
        "gain": make_parameter("Gain", "noise"),
        "tone": make_parameter("Tone", "noise"),
        "mix": make_parameter("Mix", "noise"),
        "drive": make_parameter("Drive", "noise"),
    }
    target = make_parameter("Depth", "noise")
    params["depth"] = target
    plugin = make_plugin("noise", bypassed=False, parameters=params)
    handler.current.pedalboard.plugins = [plugin]
    lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    lcd.draw_main_panel()

    lcd.main_panel.sel_widget(lcd.w_plugins[0])
    lcd.main_panel.input_event(InputEvent.LONG_CLICK)
    handler.poll_lcd_updates()
    panel = lcd.pstack.current
    assert isinstance(panel, ParameterWindow)
    row = next(row for row in panel._list_rows if row.symbol == target.symbol)
    assert row._badge_char is None

    ws_bridge.inject(f"midi_map /graph/noise depth {channel} {cc} 0.0 1.0")
    handler.poll_ws_messages()
    handler.poll_lcd_updates()
    assert row._badge_char == "1"

    ws_bridge.inject("midi_map /graph/noise depth -1 -1 0.0 1.0")
    handler.poll_ws_messages()
    handler.poll_lcd_updates()
    assert row._badge_char is None


def test_v3_midi_unlearn_and_relearn_updates_open_plugin_menu_badge(
    v3_system: SystemFixture, make_plugin, make_parameter
):
    """An open ParameterWindow drops and restores a badge as MIDI learn changes."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge
    lcd = handler.lcd

    assert handler.current and lcd

    enc1 = next(e for e in hw.encoders if e.id == 1)
    channel, cc = _binding_for(hw, enc1).split(":")

    params = {
        "gain": make_parameter("Gain", "noise"),
        "tone": make_parameter("Tone", "noise"),
        "mix": make_parameter("Mix", "noise"),
        "drive": make_parameter("Drive", "noise"),
    }
    target = make_parameter("Depth", "noise")
    params["depth"] = target
    plugin = make_plugin("noise", bypassed=False, parameters=params)
    handler.current.pedalboard.plugins = [plugin]
    lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    lcd.draw_main_panel()

    learn = f"midi_map /graph/noise depth {channel} {cc} 0.0 1.0"
    ws_bridge.inject(learn)
    handler.poll_ws_messages()

    lcd.main_panel.sel_widget(lcd.w_plugins[0])
    lcd.main_panel.input_event(InputEvent.LONG_CLICK)
    handler.poll_lcd_updates()
    panel = lcd.pstack.current
    assert isinstance(panel, ParameterWindow)
    row = next(row for row in panel._list_rows if row.symbol == target.symbol)
    assert row._badge_char == "1"

    ws_bridge.inject("midi_map /graph/noise depth -1 -1 0.0 1.0")
    handler.poll_ws_messages()
    handler.poll_lcd_updates()
    assert row._badge_char is None

    ws_bridge.inject(learn)
    handler.poll_ws_messages()
    handler.poll_lcd_updates()
    assert row._badge_char == "1"


def test_v3_midi_unlearn_updates_open_parameter_dialog_badge(v3_system: SystemFixture, make_plugin, make_parameter):
    """An open Parameterdialog drops and restores its MIDI-learn badge live."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge
    lcd = handler.lcd

    assert handler.current and lcd

    enc1 = next(e for e in hw.encoders if e.id == 1)
    channel, cc = _binding_for(hw, enc1).split(":")
    gain = make_parameter("Gain", "noise")
    plugin = make_plugin("noise", bypassed=False, parameters={"gain": gain})
    handler.current.pedalboard.plugins = [plugin]
    lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    lcd.draw_main_panel()

    learn = f"midi_map /graph/noise gain {channel} {cc} 0.0 1.0"
    ws_bridge.inject(learn)
    handler.poll_ws_messages()

    dialog = lcd.open_parameter_editor(EditContext(gain, handler.parameter_ui_value_commit))
    assert isinstance(dialog, Parameterdialog)
    assert dialog._tweak_id == 1

    ws_bridge.inject("midi_map /graph/noise gain -1 -1 0.0 1.0")
    handler.poll_ws_messages()
    handler.poll_lcd_updates()
    assert dialog._tweak_id is None

    ws_bridge.inject(learn)
    handler.poll_ws_messages()
    handler.poll_lcd_updates()
    assert dialog._tweak_id == 1


def test_v3_midi_learn_reroutes_an_already_bound_pedalboard(v3_system: SystemFixture, make_plugin, make_parameter):
    """A parameter changes from WebSocket transport to encoder CC after MOD learns a mapping.
    The route is derived per commit, so a binding learned after bind cannot leave a stale route."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current

    enc1 = next(e for e in hw.encoders if e.id == 1)
    channel, cc = _binding_for(hw, enc1).split(":")

    gain = make_parameter("Gain", "noise", value=0.5)
    plugin = make_plugin("noise", bypassed=False, parameters={"gain": gain})
    handler.current.pedalboard.plugins = [plugin]
    handler.bind_current_pedalboard()

    # Unmapped: the WebSocket is the only way out.
    handler.parameter_value_commit(gain, 0.6)
    assert ws_bridge.sent_values_for("noise", Symbol("gain")) == [0.6]
    hw.midiout.send_message.reset_mock()

    ws_bridge.inject(f"midi_map /graph/noise gain {channel} {cc} 0.0 1.0")
    handler.poll_ws_messages()

    # Mapped: the CC is the whole send, and param_set must not double it up.
    handler.parameter_value_commit(gain, 0.8)
    assert ws_bridge.sent_values_for("noise", Symbol("gain")) == [0.6]
    hw.midiout.send_message.assert_called_once()


def test_v3_midi_unlearn_encoder_clears_binding_and_updates_lcd(
    v3_system: SystemFixture, make_plugin, make_parameter, snapshot
):
    """Removing a MIDI mapping in MOD-UI (channel=-1, controller=-1) unbinds the encoder,
    removes the analog controller assignment, drops the binding row, and reverts LCD displays."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current and handler.lcd

    enc1 = next(e for e in hw.encoders if e.id == 1)
    binding_id = _binding_for(hw, enc1)
    channel, cc = binding_id.split(":")

    gain = make_parameter("Gain", "noise", value=0.5)
    plugin = make_plugin("noise", bypassed=False, parameters={"gain": gain})
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()

    # Learn binding to Tweak1
    ws_bridge.inject(f"midi_map /graph/noise gain {channel} {cc} 0.0 1.0")
    handler.poll_ws_messages()

    assert gain.binding == binding_id
    assert enc1.parameter is gain
    assert f"noise:{gain.name}" in handler.current.analog_controllers
    snapshot("bound")

    # Unmap binding in MOD-UI
    ws_bridge.inject("midi_map /graph/noise gain -1 -1 0.0 1.0")
    handler.poll_ws_messages()

    assert gain.binding is None
    assert enc1.parameter is None
    assert f"noise:{gain.name}" not in handler.current.analog_controllers

    rows = handler.effective_table.layers[0].rows.get((ControlClass.ANALOG, EventKind.ROTATE), [])
    matched = [r for r in rows if r.control.id == binding_id]
    assert len(matched) == 0
    snapshot("unbound")


def test_v3_midi_unlearn_footswitch_clears_binding(v3_system: SystemFixture, make_plugin, snapshot):
    """Removing a footswitch MIDI mapping in MOD-UI clears the footswitch state
    and detaches it from the plugin."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current and handler.lcd

    fs0 = hw.footswitches[0]
    binding_id = _binding_for(hw, fs0)
    channel, cc = binding_id.split(":")

    plugin = make_plugin("noise", bypassed=False)
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()

    ws_bridge.inject(f"midi_map /graph/noise :bypass {channel} {cc} 0.0 1.0")
    handler.poll_ws_messages()
    assert fs0.parameter is plugin.parameters[BYPASS_SYMBOL]
    assert fs0 in plugin.controllers
    snapshot("bound")

    # Unmap in MOD-UI
    ws_bridge.inject("midi_map /graph/noise :bypass -1 -1 0.0 1.0")
    handler.poll_ws_messages()
    assert fs0.parameter is None
    assert fs0.display_label is None
    assert fs0.category is None
    assert fs0 not in plugin.controllers
    snapshot("unbound")


def test_v3_midi_unlearn_restores_footswitch_default_action(v3_system: SystemFixture, make_plugin):
    """A footswitch must still work after its mapping is removed in MOD-UI.

    While plugin-bound it has a ParamEffect PRESS row and no default CC-toggle
    row, so dropping the learned row on its own leaves it with no PRESS row at
    all — pressing it does nothing, and its keycap stays lit at the plugin's
    last reported value."""
    import pistomp.switchstate as switchstate

    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current and handler.lcd

    fs0 = hw.footswitches[0]
    assert fs0.midi_CC is not None
    binding_id = _binding_for(hw, fs0)
    channel, cc = binding_id.split(":")

    def press_rows():
        rows = handler.effective_table.layers[0].rows.get((ControlClass.FOOTSWITCH, EventKind.PRESS), [])
        return [r for r in rows if r.control.id == binding_id]

    plugin = make_plugin("noise", bypassed=False)
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()

    ws_bridge.inject(f"midi_map /graph/noise :bypass {channel} {cc} 0.0 1.0")
    handler.poll_ws_messages()
    bound = press_rows()
    assert len(bound) == 1
    assert any(isinstance(e, ParamEffect) for e in bound[0].effects)
    assert fs0.toggled is True

    ws_bridge.inject("midi_map /graph/noise :bypass -1 -1 0.0 1.0")
    handler.poll_ws_messages()

    # The default CC-toggle row is back, and the learned row is gone.
    unbound = press_rows()
    assert len(unbound) == 1
    assert any(isinstance(e, MidiCcEffect) for e in unbound[0].effects)
    assert not any(isinstance(e, ParamEffect) for e in unbound[0].effects)

    # No echo reaches an unbound switch, so it must not stay lit.
    assert fs0.toggled is False

    # And it dispatches again.
    fs0._on_switch(switchstate.Value.RELEASED)
    assert fs0.toggled is True


def test_v3_midi_learn_updates_physical_extents_on_same_parameter(
    v3_system: SystemFixture, make_plugin, make_parameter
):
    """Re-addressing one CC updates its physical extents without changing the parameter value."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current

    enc1 = next(e for e in hw.encoders if e.id == 1)
    channel, cc = _binding_for(hw, enc1).split(":")

    gain = make_parameter("Gain", "noise", value=0.9)
    plugin = make_plugin("noise", bypassed=False, parameters={"gain": gain})
    handler.current.pedalboard.plugins = [plugin]

    # Initial mapping: sub-range 0.0 .. 0.5
    ws_bridge.inject(f"midi_map /graph/noise gain {channel} {cc} 0.0 0.5")
    handler.poll_ws_messages()

    assert gain.binding == f"{channel}:{cc}"
    assert (gain.minimum, gain.maximum) == (0.0, 0.5)
    assert gain.value == 0.9
    assert enc1.parameter is gain
    assert plugin.controllers.count(enc1) == 1

    # Updated mapping on SAME binding: sub-range 0.2 .. 0.8
    ws_bridge.inject(f"midi_map /graph/noise gain {channel} {cc} 0.2 0.8")
    handler.poll_ws_messages()

    assert gain.binding == f"{channel}:{cc}"
    assert (gain.minimum, gain.maximum) == (0.2, 0.8)
    assert gain.value == 0.9
    assert enc1.parameter is gain
    assert plugin.controllers.count(enc1) == 1


def test_v3_midi_unlearn_restores_declared_physical_extents(v3_system: SystemFixture, make_plugin, make_parameter):
    """Unmapping restores the declared extents after the physical mapping is removed."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current

    enc1 = next(e for e in hw.encoders if e.id == 1)
    channel, cc = _binding_for(hw, enc1).split(":")

    gain = make_parameter("Gain", "noise", value=0.5)
    plugin = make_plugin("noise", bypassed=False, parameters={"gain": gain})
    handler.current.pedalboard.plugins = [plugin]

    ws_bridge.inject(f"midi_map /graph/noise gain {channel} {cc} 0.1 0.9")
    handler.poll_ws_messages()
    assert (gain.minimum, gain.maximum) == (0.1, 0.9)

    ws_bridge.inject("midi_map /graph/noise gain -1 -1 0.0 1.0")
    handler.poll_ws_messages()
    assert gain.binding is None
    assert (gain.minimum, gain.maximum) == (gain.declared_minimum, gain.declared_maximum)


def test_v3_midi_learn_free_cc_preserves_physical_extents(v3_system: SystemFixture, make_plugin, make_parameter):
    """A free external CC keeps its physical mapping range without a pi-Stomp control."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge

    assert handler.current

    used = set(hw.controllers)
    binding = next("%d:%d" % (ch, cc) for ch in range(1, 16) for cc in range(0, 127) if "%d:%d" % (ch, cc) not in used)
    channel, cc = binding.split(":")

    gain = make_parameter("Gain", "noise", value=0.5)
    plugin = make_plugin("noise", bypassed=False, parameters={"gain": gain})
    handler.current.pedalboard.plugins = [plugin]

    ws_bridge.inject(f"midi_map /graph/noise gain {channel} {cc} 0.0 0.5")
    handler.poll_ws_messages()

    # The mapping is recorded with no physical control to wire...
    assert gain.binding == binding
    assert handler.current.control_for(gain) is None
    # ...and the external sub-range is preserved, not clobbered by 0..1 or dropped.
    assert (gain.minimum, gain.maximum) == (0.0, 0.5)


def test_v3_midi_learn_moving_footswitch_binding_clears_old_lcd_display(v3_system: SystemFixture, make_plugin):
    """A live move of a footswitch :bypass binding (FS0 -> FS1) repaints FS0 as
    unmapped grey on the LCD -- not just in memory. update_footswitch repaints a
    single widget, so without redrawing the displaced controller FS0 would keep a
    stale green badge until the next pedalboard load."""
    handler = v3_system.handler
    hw = v3_system.hw
    ws_bridge = v3_system.ws_bridge
    lcd = handler.lcd

    assert handler.current and lcd

    fs0, fs1 = hw.footswitches[0], hw.footswitches[1]
    ch0, cc0 = _binding_for(hw, fs0).split(":")
    ch1, cc1 = _binding_for(hw, fs1).split(":")

    plugin = make_plugin("noise", bypassed=False)
    handler.current.pedalboard.plugins = [plugin]
    lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    lcd.draw_main_panel()

    # Bind :bypass to FS0 -> its widget lights with the category accent
    ws_bridge.inject(f"midi_map /graph/noise :bypass {ch0} {cc0} 0.0 1.0")
    handler.poll_ws_messages()
    assert fs0.parameter is plugin.parameters[BYPASS_SYMBOL]
    assert plugin.controllers.count(fs0) == 1
    w0 = next(w for w in lcd.w_footswitches if w.object is fs0)
    assert w0.color is not None

    # Move the binding live to FS1
    ws_bridge.inject(f"midi_map /graph/noise :bypass {ch1} {cc1} 0.0 1.0")
    handler.poll_ws_messages()

    # Model state fully transferred to FS1
    assert fs1.parameter is plugin.parameters[BYPASS_SYMBOL]
    assert fs0.parameter is None
    assert fs0.display_label is None
    assert fs0.category is None
    assert plugin.controllers.count(fs0) == 0
    assert plugin.controllers.count(fs1) == 1

    # LCD: FS0 reverted to unbound grey; FS1 active. Re-fetch — a re-derive
    # rebuilds the footswitch widgets, so the earlier reference is detached.
    w0 = next(w for w in lcd.w_footswitches if w.object is fs0)
    assert w0.color is None
    assert w0.action is None
    w1 = next(w for w in lcd.w_footswitches if w.object is fs1)
    assert w1.color is not None

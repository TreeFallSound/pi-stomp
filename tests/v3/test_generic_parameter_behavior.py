"""Checks for shared generic-menu classification and geometry."""

from common.parameter import Parameter, Type
from plugins.parameter_window import ParameterWindow
from uilib.container import ContainerWidget


def parameter(symbol, properties=(), points=(), value=0.7, name=None):
    return Parameter(
        {
            "symbol": symbol,
            "name": name or symbol,
            "properties": list(properties),
            "ranges": {"minimum": 0, "maximum": 1},
            "scalePoints": list(points),
        },
        value,
        None,
        "plugin",
    )


def test_integer_toggle_is_binary_and_trigger_is_distinct():
    toggle = parameter("clean", ("integer", "toggled"))
    trigger = parameter("fire", ("integer", "toggled", "trigger"))
    assert toggle.type == Type.TOGGLED and not toggle.is_trigger
    assert trigger.type == Type.TOGGLED and trigger.is_trigger


def test_generic_pins_skip_choices_and_triggers(make_plugin):
    choice = parameter(
        "choice", ("integer", "enumeration"), ({"label": "One", "value": 0}, {"label": "Two", "value": 1})
    )
    trigger = parameter("fire", ("integer", "toggled", "trigger"))
    toggle = parameter("clean", ("integer", "toggled"))
    number = parameter("gain")
    window = ParameterWindow.__new__(ParameterWindow)
    window.plugin = make_plugin("plugin", parameters={p.symbol: p for p in (choice, trigger, toggle, number)})
    assert [s.symbol for s in window.build_slots()] == ["clean", "gain"]


def test_wider_minimum_only_applies_with_rows(v3_system, make_plugin):
    window = ParameterWindow.__new__(ParameterWindow)
    window.plugin = make_plugin("plugin", parameters={"gain": parameter("gain")})
    assert window._window_size()[0] == 240
    choice = parameter("choice", ("enumeration",), ({"label": "A", "value": 0}, {"label": "B", "value": 1}))
    window.plugin = make_plugin("plugin", parameters={"gain": parameter("gain"), "choice": choice})
    assert window._window_size()[0] == 256


def test_dials_and_three_rows_fit_without_scrolling(v3_system, make_plugin):
    def content(rows: int) -> ContainerWidget:
        points = ({"label": "A", "value": 0}, {"label": "B", "value": 1})
        dials = [parameter(f"dial{i}") for i in range(4)]
        choices = [parameter(f"choice{i}", ("enumeration",), points) for i in range(rows)]
        plugin = make_plugin("plugin", parameters={p.symbol: p for p in (*dials, *choices)})
        window = ParameterWindow(plugin=plugin, handler=v3_system.handler, on_dismiss=lambda: None)
        parent = window._list_rows[0].parent
        assert isinstance(parent, ContainerWidget)
        return parent

    assert not content(3).virtual
    assert content(4).virtual


def test_string_machine_uses_registry_pins_and_names(make_plugin):
    uri = "http://jpcima.sdf1.org/lv2/string-machine"
    ports = {
        "osc_detune": "Oscillator detune",
        "env_attack": "Envelope attack",
        "env_release": "Envelope release",
        "cho_depth": "Chorus global depth",
        "master_gain": "Master Gain",
    }
    params = {symbol: parameter(symbol, name=name) for symbol, name in ports.items()}
    window = ParameterWindow.__new__(ParameterWindow)
    window.plugin = make_plugin("plugin", parameters=params, uri=uri)
    window._window_size()
    assert [(slot.symbol, slot.label) for slot in window.slots] == [
        ("env_attack", "ATTACK"),
        ("env_release", "RELEASE"),
        ("cho_depth", "CHORUS"),
        ("master_gain", "LEVEL"),
    ]


def test_four_dial_labels_use_available_cell_width(v3_system, make_plugin):
    uri = "http://moddevices.com/plugins/mda/Degrade"
    params = {name: parameter(name) for name in ("quant", "rate", "headroom", "post_filt")}
    window = ParameterWindow.__new__(ParameterWindow)
    window.plugin = make_plugin("plugin", parameters=params, uri=uri)
    window._window_size()
    assert [slot.label for slot in window.slots] == ["QUANT", "RATE", "HEADROOM", "POST"]


def test_valve_character_label_fits_dial(v3_system, make_plugin, snapshot):
    uri = "http://plugin.org.uk/swh-plugins/valve"
    params = {
        "q_p": parameter("q_p", name="Distortion level"),
        "dist_p": parameter("dist_p", name="Distortion character"),
    }
    window = ParameterWindow(plugin=make_plugin("plugin", parameters=params, uri=uri),
                             handler=v3_system.handler, on_dismiss=lambda: None)
    assert window.slots[1].label == "CHARACTER"
    dial = window._slot_widgets[1]
    assert dial.box is not None
    from uilib.misc import get_text_size
    assert get_text_size("CHARACTER", dial._label_font)[0] <= dial.box.width - 4
    v3_system.handler.lcd.pstack.push_panel(window)
    v3_system.handler.poll_lcd_updates()
    snapshot("valve")
    v3_system.handler.lcd.pstack.pop_panel(window)


def test_musical_delay_pins_crossover_and_damping(v3_system, make_plugin, snapshot):
    uri = "http://rakarrack.sourceforge.net/effects.html#delm"
    names = ("TEMPO", "WETDRY", "LRCr", "DAMP")
    params = {name: parameter(name) for name in names}
    params["DAMP"] = parameter("DAMP", name="Damping")
    for name in ("DEL1", "DEL2"):
        params[name] = parameter(name, ("enumeration",), ({"label": "1", "value": 0}, {"label": "1/2", "value": 1}))
    window = ParameterWindow(plugin=make_plugin("plugin", parameters=params, uri=uri),
                             handler=v3_system.handler, on_dismiss=lambda: None)
    assert [dial.slot.symbol for dial in window._slot_widgets] == list(names)
    assert {symbol for symbol, _ in window._list_params()} == {"DEL1", "DEL2"}
    v3_system.handler.lcd.pstack.push_panel(window)
    v3_system.handler.poll_lcd_updates()
    snapshot("musical_delay")
    v3_system.handler.lcd.pstack.pop_panel(window)


def test_row_refits_when_badge_changes(v3_system, make_plugin):
    handler = v3_system.handler
    ports = [parameter(f"dial{i}") for i in range(4)]
    ports.append(parameter("threshold", name="Input gain threshold"))
    plugin = make_plugin("plugin", parameters={p.symbol: p for p in ports})
    window = ParameterWindow(plugin=plugin, handler=handler, on_dismiss=lambda: None)
    handler.lcd.pstack.push_panel(window)
    try:
        handler.poll_lcd_updates()
        row = window._list_rows[0]
        assert row._label == "Input gain threshold"
        row.set_badge_char("1")
        handler.poll_lcd_updates()
        assert row._label == "Input gain Thresh"
        row.set_badge_char(None)
        handler.poll_lcd_updates()
        assert row._label == "Input gain threshold"
    finally:
        handler.lcd.pstack.pop_panel(window)

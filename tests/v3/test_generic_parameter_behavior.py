"""Checks for shared generic-menu classification and geometry."""

from common.parameter import Parameter, Type
from plugins.parameter_window import ParameterWindow


def parameter(symbol, properties=(), points=(), value=0.7):
    return Parameter(
        {
            "symbol": symbol,
            "name": symbol,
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


def test_string_machine_uses_registry_pins_and_names(make_plugin):
    uri = "http://jpcima.sdf1.org/lv2/string-machine"
    params = {name: parameter(name) for name in ("osc_detune", "env_attack", "env_release", "cho_depth", "master_gain")}
    window = ParameterWindow.__new__(ParameterWindow)
    window.plugin = make_plugin("plugin", parameters=params, uri=uri)
    slots = window.build_slots()
    assert [(slot.symbol, slot.label) for slot in slots] == [
        ("env_attack", "Attack"),
        ("env_release", "Release"),
        ("cho_depth", "Chorus"),
        ("master_gain", "Level"),
    ]


def test_four_dial_labels_use_available_cell_width(v3_system, make_plugin):
    uri = "http://moddevices.com/plugins/mda/Degrade"
    params = {name: parameter(name) for name in ("quant", "rate", "headroom", "post_filt")}
    window = ParameterWindow.__new__(ParameterWindow)
    window.plugin = make_plugin("plugin", parameters=params, uri=uri)
    window._window_size()
    assert [slot.label for slot in window.slots] == ["QUANT", "RATE", "HEADROOM", "POST"]

"""ControllerManager.bind() — controller→parameter binding, version-flagged."""

from pathlib import Path
from typing import cast
from unittest.mock import MagicMock

from pistomp.controller import ControlType
from common.contexts import ControlClass, EventKind, MidiCcEffect, ShadowState
from common.parameter import Parameter, PortInfo, Symbol
from modalapi.plugin import Plugin
from pistomp.analogmidicontrol import AnalogMidiControl
from pistomp.controller import Controller
from pistomp.controller_manager import ControllerManager
from pistomp.current import Current


def _make_current() -> Current:
    """A Current with an empty (truthy) pedalboard — no plugin bindings."""
    current = Current(MagicMock())
    current.pedalboard.plugins = []
    return current


class _Ctl:
    """Minimal internally-routed controller — v1 config supplies no VOLUME control
    to use directly."""

    def __init__(self, type):
        self.type = type
        self.parameter = "bound"
        self.midi_CC = None
        self._unsub_param = None

    def unbind_from_parameter(self) -> None:
        self.parameter = None


def test_bind_preserves_volume_binding_clears_others():
    vol = _Ctl(ControlType.VOLUME)
    knob = _Ctl(ControlType.KNOB)
    current = _make_current()
    current.track(cast(Controller, knob))
    hw = MagicMock()
    hw.controllers = {"0:7": vol, "0:8": knob}
    hw.encoders = []
    hw.is_external.return_value = False

    ControllerManager(hw, Path("unused")).bind(current)

    assert vol.parameter == "bound"
    assert knob.parameter is None


def _external_analog(midi_cc=75, midi_channel=0, ctrl_id=3):
    return AnalogMidiControl(MagicMock(), 0, 16, midi_cc, midi_channel, ControlType.KNOB, id=ctrl_id)


def test_external_controller_bound_and_displayed():
    """An externally-routed control isn't bound to any plugin parameter, so the
    plugin loop skips it. The external block binds a synthetic parameter and adds
    an "External" display entry — otherwise it'd be invisible on the LCD. Routing
    is read from the hardware registry, not the control."""
    ctrl = _external_analog()
    hw = MagicMock()
    hw.controllers = {"0:75": ctrl}
    hw.encoders = []
    hw.is_external.return_value = True
    hw.external_port_name.return_value = "c4"
    hw.create_external_parameter.return_value = "SYNTH_PARAM"

    current = _make_current()
    manager = ControllerManager(hw, Path("unused"))
    manager.bind(current)

    assert ctrl.parameter == "SYNTH_PARAM"
    entry = current.analog_controllers["0:75"]
    assert entry.get("category") == "External"
    assert entry.get("port_name") == "c4"
    assert entry.get("midi_cc") == 75

    rows = manager.effective_table.layers[0].rows.get((ControlClass.ANALOG, EventKind.ROTATE), [])
    cc_rows = [r for r in rows if any(isinstance(e, MidiCcEffect) for e in r.effects)]
    assert len(cc_rows) == 1
    assert cc_rows[0].control.id == "0:75"

    rows = manager.effective_table.layers[0].rows.get((ControlClass.ANALOG, EventKind.ROTATE), [])
    cc_rows = [r for r in rows if any(isinstance(e, MidiCcEffect) for e in r.effects)]
    assert len(cc_rows) == 1
    assert cc_rows[0].control.id == "0:75"


def test_orphaned_ttl_binding_recorded_in_effective_table():
    """A TTL param.binding with no matching physical controller is dropped
    silently by the legacy path but must surface as an ORPHANED table row."""
    info: PortInfo = {"shortName": "gain", "symbol": "gain", "ranges": {"minimum": 0, "maximum": 1}}
    param = Parameter(info, 0.5, "0:99", "dist")
    plugin = Plugin("dist", {Symbol("gain"): param}, {}, "Distortion")

    hw = MagicMock()
    hw.controllers = {}
    hw.encoders = []
    hw.is_external.return_value = False

    current = _make_current()
    current.pedalboard.plugins = cast(list[Plugin], [plugin])
    manager = ControllerManager(hw, Path("unused"))
    manager.bind(current)

    rows = manager.effective_table.layers[0].rows[(ControlClass.ANALOG, EventKind.ROTATE)]
    orphaned = [r for r in rows if r.control.id == "0:99"]
    assert len(orphaned) == 1
    assert orphaned[0].shadow_state == ShadowState.ORPHANED


def _bind_orphan(binding: str, properties=None, symbol="gain", analog_controls=()):
    info: PortInfo = {"shortName": symbol, "symbol": symbol, "ranges": {"minimum": 0, "maximum": 1}}
    if properties:
        info["properties"] = properties
    param = Parameter(info, 0.5, binding, "nam")
    plugin = Plugin("nam", {Symbol(symbol): param}, {}, "Simulator")

    hw = MagicMock()
    hw.controllers = {}
    hw.encoders = []
    hw.analog_controls = list(analog_controls)
    hw.is_external.return_value = False

    current = _make_current()
    current.pedalboard.plugins = cast(list[Plugin], [plugin])
    ControllerManager(hw, Path("unused")).bind(current)
    return current


def test_orphaned_cc11_surfaces_as_expression_tile():
    current = _bind_orphan("0:11")
    entry = current.analog_controllers["nam:gain"]
    assert entry.get("type") == ControlType.EXPRESSION
    assert entry.get("id") == 0
    assert entry.get("category") == "Simulator"
    assert entry.get("parameter") is not None


def test_orphaned_non_expression_cc_or_toggle_not_surfaced():
    assert _bind_orphan("0:12").analog_controllers == {}
    assert _bind_orphan("0:11", properties=["toggled"]).analog_controllers == {}
    assert _bind_orphan("0:11", symbol=":bypass").analog_controllers == {}


def test_orphaned_cc11_not_surfaced_when_expression_configured():
    exp = MagicMock()
    exp.type = ControlType.EXPRESSION
    exp.disabled = False
    exp.id = 1  # leaves slot 0 free, so only the EXPRESSION check can refuse
    assert _bind_orphan("0:11", analog_controls=[exp]).analog_controllers == {}


def test_orphaned_cc11_not_surfaced_when_slot_zero_taken():
    knob = MagicMock()
    knob.type = ControlType.KNOB
    knob.disabled = False
    knob.id = 0
    assert _bind_orphan("0:11", analog_controls=[knob]).analog_controllers == {}


def test_encoder_longpress_builds_callback_effect_row():
    """An encoder with a configured longpress produces a CallbackEffect
    LONGPRESS row in the PEDALBOARD layer."""
    from common.contexts import CallbackEffect
    from pistomp.encoder_controller import EncoderController

    enc = MagicMock(spec=EncoderController)
    enc.midi_channel = 0
    enc.midi_CC = 70
    enc.longpress = "next_snapshot"

    vol = MagicMock(spec=EncoderController)
    vol.midi_channel = 0
    vol.midi_CC = None  # volume encoder has no midi_CC
    vol.longpress = None

    hw = MagicMock()
    hw.controllers = {}
    hw.encoders = [enc, vol]
    hw.is_external.return_value = False

    current = _make_current()
    manager = ControllerManager(hw, Path("unused"))
    manager.bind(current)

    rows = manager.effective_table.layers[0].rows.get((ControlClass.ANALOG, EventKind.LONGPRESS), [])
    assert len(rows) == 1
    assert rows[0].control.id == "0:70"
    effects = [e for e in rows[0].effects if isinstance(e, CallbackEffect)]
    assert len(effects) == 1
    assert effects[0].name == "next_snapshot"


def test_one_control_on_two_params_answers_for_the_last_only():
    """Two plugin parameters can name one CC. The address does not say which of
    them the control ended up on, so Current records the binder's decision and
    the loser must not still resolve to that control."""
    info: PortInfo = {"shortName": "Gain", "symbol": "gain", "ranges": {"minimum": 0.0, "maximum": 1.0}}
    first = Parameter(info, 0.5, "13:60", "amp")
    second = Parameter(info, 0.5, "13:60", "drive")
    knob = _external_analog()
    current = _make_current()

    current.bind(cast(Controller, knob), first)
    current.bind(cast(Controller, knob), second)

    assert current.control_for(second) is knob
    assert current.control_for(first) is None
    assert knob.parameter is second

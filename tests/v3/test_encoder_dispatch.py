"""Characterization tests for the v3 encoder dispatch fall-through.

These pin the CURRENT behavior of ``Modhandler._handle_encoder`` for the
main-panel case (no fullscreen panel mounted). The top-of-stack input-routing
refactor must preserve this bit-for-bit:

  * tweak encoders (id 1/2, type KNOB, CC 70/71) → ``_emit_midi`` absolute CC
    on ``hardware.midiout``.
  * volume encoder (id 3, type VOLUME) → ``audiocard.set_volume_parameter(MASTER)``.
  * with no fullscreen panel mounted, ``lcd.handle`` returns False so the event
    falls through to the handler cascade.

Driven through the *real* encoders (correct id/type/CC from config) via the
public ``handler.handle`` sink entry point. The complementary fullscreen-panel
seam (``lcd.handle`` consuming ids 1-3) is pinned by ``test_graphic_eq_panel``.
"""

from typing import cast
from unittest.mock import MagicMock

from pistomp.controller import ControlType
from common.contexts import (
    BindingDecl,
    ContextKind,
    ContextLayer,
    ContextRef,
    ContextStack,
    ControlClass,
    ControlRef,
    EventKind,
    MidiCcEffect,
)
from common.parameter_editing import EditContext
from pistomp.encoder_controller import EncoderController
from pistomp.input.event import EncoderEvent
from rtmidi.midiconstants import CONTROL_CHANGE
from tests.types import SystemFixture
from uilib.misc import InputEvent


def _enc(hw, enc_id: int) -> EncoderController:
    enc = next((e for e in hw.encoders if getattr(e, "id", None) == enc_id), None)
    assert enc is not None, f"no encoder with id={enc_id}"
    return enc


def _prime_main_panel(v3_system: SystemFixture) -> None:
    """Draw the main panel with no fullscreen panel mounted."""
    handler = v3_system.handler
    hw = v3_system.hw
    assert handler.current
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()
    assert handler.lcd.pstack.current is handler.lcd.main_panel


# ---------------------------------------------------------------------------
# Encoder id/type mapping sanity — the premise of the routing refactor
# ---------------------------------------------------------------------------


def test_v3_encoder_id_type_mapping(v3_system: SystemFixture):
    """Default v3 config: nav=NAV/id None, 1&2=KNOB CC70/71, 3=VOLUME."""
    hw = v3_system.hw
    by_id = {getattr(e, "id", None): e for e in hw.encoders}

    assert by_id[1].type == ControlType.KNOB
    assert by_id[1].midi_CC == 70
    assert by_id[2].type == ControlType.KNOB
    assert by_id[2].midi_CC == 71
    assert by_id[3].type == ControlType.VOLUME

    nav = next(e for e in hw.encoders if e.type == ControlType.NAV)
    assert nav.id is None


# ---------------------------------------------------------------------------
# Gap 1 — main-panel tweak encoders emit an absolute MIDI CC
# ---------------------------------------------------------------------------


def test_main_panel_tweak1_emits_cc70(v3_system: SystemFixture):
    _prime_main_panel(v3_system)
    hw = v3_system.hw

    enc1 = _enc(hw, 1)
    # Unbound tweak seeds its fallback CC at 64; one detent advances it to 65.
    enc1.refresh(1)

    hw.midiout.send_message.assert_called_with([enc1.midi_channel | CONTROL_CHANGE, 70, 65])


def test_main_panel_tweak2_emits_cc71(v3_system: SystemFixture):
    _prime_main_panel(v3_system)
    hw = v3_system.hw

    enc2 = _enc(hw, 2)
    # Seed 64; one CCW detent advances the fallback CC to 63.
    enc2.refresh(-1)

    hw.midiout.send_message.assert_called_with([enc2.midi_channel | CONTROL_CHANGE, 71, 63])


# ---------------------------------------------------------------------------
# Gap 2 — main-panel volume encoder drives the audio card, not MIDI
# ---------------------------------------------------------------------------


def test_main_panel_volume_encoder_sets_audiocard_master(v3_system: SystemFixture):
    _prime_main_panel(v3_system)
    handler = v3_system.handler
    hw = v3_system.hw

    # VOLUME branch requires the encoder to be bound to a parameter.
    handler.bind_volume_encoder()
    enc3 = _enc(hw, 3)
    assert enc3.parameter is not None

    from common.parameter_editing import ParameterSteps

    expected = ParameterSteps.for_parameter(enc3.parameter).move(1)
    enc3.refresh(1)

    cast(MagicMock, handler.audiocard.set_volume_parameter).assert_called_with(handler.audiocard.MASTER, expected)
    assert enc3.parameter.value == expected
    # Volume goes to the audio card, never to MIDI.
    hw.midiout.send_message.assert_not_called()


def test_main_panel_volume_encoder_commits(v3_system: SystemFixture):
    """The volume turn is one commit through the audio sink, so _confirmed
    tracks the card and a keycap-class observer sees committed values."""
    from common.parameter_editing import ParameterSteps

    _prime_main_panel(v3_system)
    handler = v3_system.handler
    handler.bind_volume_encoder()
    enc3 = _enc(v3_system.hw, 3)
    param = enc3.parameter
    assert param is not None
    expected = ParameterSteps.for_parameter(param).move(1)
    committed: list[float] = []
    param.on_commit(lambda p: committed.append(p.value))

    enc3.refresh(1)

    assert committed == [expected]
    assert param._confirmed == expected
    cast(MagicMock, handler.audiocard.set_volume_parameter).assert_called_with(handler.audiocard.MASTER, expected)


# ---------------------------------------------------------------------------
# Gap 1 (seam) — with no fullscreen panel, lcd.handle does not consume
# ---------------------------------------------------------------------------


def test_lcd_handle_falls_through_without_fullscreen_panel(v3_system: SystemFixture):
    _prime_main_panel(v3_system)
    handler = v3_system.handler
    hw = v3_system.hw

    for enc_id in (1, 2, 3):
        event = EncoderEvent(controller=_enc(hw, enc_id), rotations=1)
        assert handler.lcd.handle(event) is False, f"enc {enc_id} should fall through on main panel"


# ---------------------------------------------------------------------------
# Gap 3 — the ParameterDialog's NAV-driven value change must still emit CC
# ---------------------------------------------------------------------------


def test_parameter_dialog_nav_change_emits_cc_for_external_param(v3_system: SystemFixture):
    """Turning the physical tweak encoder emits a CC via Modhandler._handle_encoder
    (see test_main_panel_tweak1_emits_cc70). But opening that same external-CC
    parameter's dialog and changing its value with NAV goes through
    Parameterdialog.parameter_value_change -> Lcd.parameter_commit ->
    Modhandler.parameter_value_commit, which historically short-circuited on
    EXTERNAL_INSTANCE_ID as "local-only" and never sent the CC."""
    _prime_main_panel(v3_system)
    handler = v3_system.handler
    hw = v3_system.hw

    enc1 = _enc(hw, 1)
    ext_param = hw.create_external_parameter("virtual", enc1.midi_channel, enc1.midi_CC)
    handler.current.bind(enc1, ext_param)
    binding = f"{enc1.midi_channel}:{enc1.midi_CC}"
    hw.controllers[binding] = enc1
    handler._controller_manager.effective_table = ContextStack(
        layers=[
            ContextLayer(
                ref=ContextRef(kind=ContextKind.PEDALBOARD),
                rows={
                    (ControlClass.ANALOG, EventKind.ROTATE): [
                        BindingDecl(
                            control=ControlRef(cls=ControlClass.ANALOG, id=binding),
                            event_kind=EventKind.ROTATE,
                            effects=(MidiCcEffect(cc_ref=binding),),
                            context=ContextRef(kind=ContextKind.PEDALBOARD),
                        )
                    ]
                },
            )
        ]
    )

    d = handler.lcd.open_parameter_editor(EditContext(ext_param, handler.parameter_ui_value_commit))
    hw.midiout.send_message.reset_mock()

    d.input_event(InputEvent.RIGHT)

    hw.midiout.send_message.assert_called_once()
    sent_cc = hw.midiout.send_message.call_args[0][0]
    assert sent_cc[0] == (enc1.midi_channel | CONTROL_CHANGE)
    assert sent_cc[1] == enc1.midi_CC


# ---------------------------------------------------------------------------
# Dialogs preserve the routes of the underlying context.
# ---------------------------------------------------------------------------


def _open_dialog_for_param(v3_system, param):
    handler = v3_system.handler
    return handler.lcd.open_parameter_editor(EditContext(param, handler.parameter_ui_value_commit))


def test_tweak_bound_to_different_param_remains_active_in_dialog(v3_system: SystemFixture):
    """A dialog does not intercept an encoder bound to another parameter."""
    _prime_main_panel(v3_system)
    handler = v3_system.handler
    hw = v3_system.hw

    enc1 = _enc(hw, 1)
    # Param B: the pedalboard-bound param tweak1 normally drives.
    bound_param = hw.create_external_parameter("virtual", enc1.midi_channel, enc1.midi_CC)
    handler.current.bind(enc1, bound_param)
    binding = f"{enc1.midi_channel}:{enc1.midi_CC}"
    hw.controllers[binding] = enc1
    handler._controller_manager.effective_table = ContextStack(
        layers=[
            ContextLayer(
                ref=ContextRef(kind=ContextKind.PEDALBOARD),
                rows={
                    (ControlClass.ANALOG, EventKind.ROTATE): [
                        BindingDecl(
                            control=ControlRef(cls=ControlClass.ANALOG, id=binding),
                            event_kind=EventKind.ROTATE,
                            effects=(MidiCcEffect(cc_ref=binding),),
                            context=ContextRef(kind=ContextKind.PEDALBOARD),
                        )
                    ]
                },
            )
        ]
    )

    # Param A: a different plugin parameter.
    from tests.conftest import PortInfo
    from common.parameter import Parameter

    info: PortInfo = {"shortName": "tone", "symbol": "tone", "ranges": {"minimum": 0.0, "maximum": 1.0}}
    dialog_param = Parameter(info, 0.5, None, "other_plugin")
    handler.lcd.w_parameter_dialogs[dialog_param.name] = None  # avoid dedup
    d = _open_dialog_for_param(v3_system, dialog_param)
    from uilib.parameterdialog import Parameterdialog as _PD

    assert isinstance(d, _PD) and d._badge is None

    bound_before = bound_param.value
    dialog_before = dialog_param.value
    hw.midiout.send_message.reset_mock()

    # Drive the REAL path: refresh() is where the old shadow-accumulator leak
    # lived (it wrote c.parameter.value before dispatch). A hand-built event
    # can't catch that; enc1.refresh(1) can.
    enc1.refresh(1)

    assert dialog_param.value == dialog_before
    assert bound_param.value > bound_before
    hw.midiout.send_message.assert_called_once()


def test_unbound_tweak_with_dialog_open_still_emits_cc(v3_system: SystemFixture):
    """An unbound tweak still emits its CC while a dialog is open."""
    _prime_main_panel(v3_system)
    handler = v3_system.handler
    hw = v3_system.hw

    enc2 = _enc(hw, 2)  # tweak2, unbound
    from tests.conftest import PortInfo
    from common.parameter import Parameter

    info: PortInfo = {"shortName": "tone", "symbol": "tone", "ranges": {"minimum": 0.0, "maximum": 1.0}}
    dialog_param = Parameter(info, 0.5, None, "some_plugin")
    handler.lcd.w_parameter_dialogs[dialog_param.name] = None
    _open_dialog_for_param(v3_system, dialog_param)

    dialog_before = dialog_param.value
    hw.midiout.send_message.reset_mock()

    enc2.refresh(1)

    assert dialog_param.value == dialog_before
    # CC still emitted (MIDI-learn axiom — unbound tweak must reach mod-ui).
    hw.midiout.send_message.assert_called_once()
    sent_cc = hw.midiout.send_message.call_args[0][0]
    assert sent_cc[1] == 71  # enc2's CC


def test_generic_window_tweak_continues_through_value_dialog(v3_system: SystemFixture, make_plugin, make_parameter):
    from common.parameter import Symbol
    from plugins.parameter_window import ParameterWindow
    from tests.v3.nav_helpers import nav_click, nav_step
    from uilib.parameterdialog import Parameterdialog

    handler = v3_system.handler
    hw = v3_system.hw
    assert handler.current
    gain = make_parameter("Gain", "window_test", value=0.5)
    tone = make_parameter("Tone", "window_test", value=0.5)
    plugin = make_plugin("window_test", parameters={"gain": gain, "tone": tone})
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()
    enc2 = _enc(hw, 2)
    binding = next(key for key, control in hw.controllers.items() if control is enc2)
    channel, cc = binding.split(":")
    v3_system.ws_bridge.inject(f"midi_map /graph/window_test tone {channel} {cc} 0.0 1.0")
    handler.poll_ws_messages()
    handler.lcd.main_panel.sel_widget(handler.lcd.w_plugins[0])
    handler.lcd.main_panel.input_event(InputEvent.LONG_CLICK)
    handler.poll_lcd_updates()
    assert isinstance(handler.lcd.pstack.current, ParameterWindow)

    nav_click(handler)
    gain_dialog = handler.lcd.pstack.current
    assert isinstance(gain_dialog, Parameterdialog)
    before = gain.value
    _enc(hw, 1).refresh(1)
    assert gain.value > before
    assert tone.value == 0.5
    handler.poll_lcd_updates()
    assert v3_system.ws_bridge.sent_values_for(plugin.instance_id, Symbol("gain"))[-1] == gain.value

    after_tweak = gain.value
    enc2.refresh(1)
    assert tone.value > 0.5
    assert gain.value == after_tweak
    hw.midiout.send_message.assert_called()
    tone_after_tweak = tone.value
    tone_dialog = handler.lcd.pstack.current
    assert isinstance(tone_dialog, Parameterdialog)
    assert tone_dialog is not gain_dialog
    assert gain_dialog in handler.lcd.pstack.stack
    nav_click(handler)
    assert handler.lcd.pstack.current is gain_dialog

    nav_step(handler, 1)
    assert gain.value > after_tweak
    assert tone.value == tone_after_tweak


def test_dialog_nav_uses_declared_range_while_physical_mapping_stays_bounded(
    v3_system: SystemFixture, make_plugin, make_parameter
):
    from tests.v3.nav_helpers import nav_step

    handler = v3_system.handler
    hw = v3_system.hw
    assert handler.current
    enc = _enc(hw, 1)
    binding = next(key for key, control in hw.controllers.items() if control is enc)
    channel, cc = binding.split(":")
    gain = make_parameter("Gain", "range_test", value=0.15)
    plugin = make_plugin("range_test", parameters={"gain": gain})
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()
    v3_system.ws_bridge.inject(f"midi_map /graph/range_test gain {channel} {cc} 0.1 0.2")
    handler.poll_ws_messages()

    _open_dialog_for_param(v3_system, gain)
    for _ in range(200):
        enc.refresh(1)
    assert gain.value == 0.2

    for _ in range(40):
        nav_step(handler, 1)
    assert gain.value > 0.2
    assert gain.value <= 1.0
 
 
def test_dialog_badge_follows_blend_interception(blend_system: SystemFixture, make_plugin, make_parameter):
    handler = blend_system.handler
    hw = blend_system.hw
    assert handler.current
    assert handler.active_blend_mode is not None
    enc = _enc(hw, 1)
    binding = next(key for key, control in hw.controllers.items() if control is enc)
    channel, cc = binding.split(":")
    gain = make_parameter("Gain", "badge_test", value=0.5)
    plugin = make_plugin("badge_test", parameters={"gain": gain})
    handler.current.pedalboard.plugins.append(plugin)
    blend_system.ws_bridge.inject(f"midi_map /graph/badge_test gain {channel} {cc} 0.0 1.0")
    handler.poll_ws_messages()

    dialog = _open_dialog_for_param(blend_system, gain)
    assert dialog._badge is None
    position = handler.active_blend_mode.input_controller.position
    enc.refresh(1)
    assert handler.active_blend_mode.input_controller.position > position
    assert gain.value == 0.5

    blend_system.ws_bridge.inject("pedal_snapshot 0 Clean")
    handler.poll_modui_changes()
    handler.poll_lcd_updates()
    assert dialog._badge is not None
    assert dialog._badge.char == "1"

    blend_system.ws_bridge.inject("pedal_snapshot 2 Blend")
    handler.poll_modui_changes()
    handler.poll_lcd_updates()
    assert dialog._badge is None


def test_tweak_bound_to_same_param_as_dialog_edits_once(v3_system: SystemFixture):
    """A mapped tweak edits the displayed parameter once."""
    _prime_main_panel(v3_system)
    handler = v3_system.handler
    hw = v3_system.hw

    enc1 = _enc(hw, 1)
    ext_param = hw.create_external_parameter("virtual", enc1.midi_channel, enc1.midi_CC)
    handler.current.bind(enc1, ext_param)
    binding = f"{enc1.midi_channel}:{enc1.midi_CC}"
    hw.controllers[binding] = enc1
    handler._controller_manager.effective_table = ContextStack(
        layers=[
            ContextLayer(
                ref=ContextRef(kind=ContextKind.PEDALBOARD),
                rows={
                    (ControlClass.ANALOG, EventKind.ROTATE): [
                        BindingDecl(
                            control=ControlRef(cls=ControlClass.ANALOG, id=binding),
                            event_kind=EventKind.ROTATE,
                            effects=(MidiCcEffect(cc_ref=binding),),
                            context=ContextRef(kind=ContextKind.PEDALBOARD),
                        )
                    ]
                },
            )
        ]
    )

    handler.lcd.open_parameter_editor(EditContext(ext_param, handler.parameter_ui_value_commit))
    # open_parameter_editor already badges it to tweak1 via tweak_badge_number.
    hw.midiout.send_message.reset_mock()
    before = ext_param.value

    enc1.refresh(1)

    assert ext_param.value != before
    assert hw.midiout.send_message.call_count == 1
    sent_cc = hw.midiout.send_message.call_args[0][0]
    assert sent_cc[0] == (enc1.midi_channel | CONTROL_CHANGE)
    assert sent_cc[1] == enc1.midi_CC

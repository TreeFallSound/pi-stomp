# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of pi-stomp.
#
# pi-stomp is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# pi-stomp is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with pi-stomp.  If not, see <https://www.gnu.org/licenses/>.

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from common.contexts import (
    BindingDecl,
    CallbackEffect,
    ContextKind,
    ContextLayer,
    ContextRef,
    ContextStack,
    ControlClass,
    ControlRef,
    Effect,
    EventKind,
    MidiCcEffect,
    ParamEffect,
    PedalboardEffect,
    PresetEffect,
    RawMidiCcEffect,
    RelayEffect,
    ShadowState,
    SnapshotEffect,
    TapTempoEffect,
)
from pistomp.config.model import (
    ControlType,
    LongpressAction,
    LongpressBoard,
    LongpressMidiCC,
    LongpressPreset,
    SnapshotName,
)
from common.parameter import BYPASS_SYMBOL, Parameter, PortInfo, Symbol, TTL_INTEGER, Type
from modalapi.external_midi import EXTERNAL_INSTANCE_ID
from pistomp.analogmidicontrol import AnalogMidiControl
from pistomp.controller import AnalogDisplayInfo, Controller
from pistomp.current import Current
from pistomp.encoder_controller import ENCODER_FALLBACK_DEFAULT, EncoderController, encoder_longpress_key
from pistomp.footswitch import Footswitch
from pistomp.footswitch_chords import chord_key

if TYPE_CHECKING:
    from pistomp.hardware import Hardware

# MIDI Expression Controller; what an external expression pedal sends by default.
EXTERNAL_EXPRESSION_CC = 11
EXTERNAL_EXPRESSION_SLOT = 0


class ControllerManager:
    """Build the runtime bindings of the active pedalboard: the per-pedalboard
    config over the base config."""

    def __init__(self, hardware: "Hardware"):
        self._hw = hardware
        self.effective_table = ContextStack(layers=[])
        self._binding_revision = 0

    @property
    def binding_revision(self) -> int:
        return self._binding_revision

    def bind(self, current: Current | None, output_volume: Parameter | None = None) -> None:
        """Create the runtime associations of the active pedalboard."""
        self.effective_table = ContextStack(layers=[])
        if current is None:
            self._binding_revision += 1
            return

        current.close()
        layer = ContextLayer(ref=ContextRef(kind=ContextKind.PEDALBOARD))

        if current.pedalboard:
            self._bind_plugin_parameters(current, layer)
            self._bind_volume_encoders(current, output_volume)

        self._bind_external_controllers(current, layer)
        if current.pedalboard:
            self._surface_external_expression(current)
        self._bind_encoder_longpress(layer)
        self._bind_footswitch_longpress(layer)
        self._bind_footswitch_actions(layer)
        self.effective_table = ContextStack(layers=[layer])
        self._binding_revision += 1

    def _bind_plugin_parameters(self, current: Current, pedalboard_layer: ContextLayer) -> None:
        """Bind controllers referenced by plugin parameters."""
        # The transport pseudo-plugin carries :bpm/:bpb/:rolling; it's not in
        # pedalboard.plugins (the effect-graph render) but its bindings route
        # through the same machinery.
        plugins = list(current.pedalboard.plugins)
        tp = current.pedalboard.transport_plugin
        if tp is not None:
            plugins.append(tp)
        for plugin in plugins:
            if plugin is None or plugin.parameters is None:
                continue
            for param in plugin.parameters.values():
                if param.binding is None:
                    continue
                controller = self._hw.controllers.get(param.binding)
                if controller is None:
                    pedalboard_layer.add(
                        BindingDecl(
                            control=ControlRef(cls=ControlClass.ANALOG, id=param.binding),
                            event_kind=EventKind.ROTATE,
                            effects=(ParamEffect(plugin=plugin, symbol=param.symbol),),
                            context=pedalboard_layer.ref,
                            shadow_state=ShadowState.ORPHANED,
                        )
                    )
                    continue

                # External controllers aren't bound to plugin parameters.
                if self._hw.is_external(controller):
                    logging.warning(
                        f"Plugin parameter {plugin.name}:{param.name} is bound to external controller "
                        f"{param.binding} (routed to {self._hw.external_port_name(controller)}) - ignoring plugin binding"
                    )
                    continue

                current.bind(controller, param)
                plugin.controllers.append(controller)
                current.track_plugin_binding(plugin, controller)

                if isinstance(controller, Footswitch):
                    controller.set_category(plugin.category)
                    event_kind = EventKind.PRESS
                    cls = ControlClass.FOOTSWITCH
                else:
                    key = "%s:%s" % (plugin.instance_id, param.name)
                    display_info = controller.get_display_info()
                    display_info["category"] = plugin.category
                    current.analog_controllers[key] = display_info
                    event_kind = EventKind.ROTATE
                    cls = ControlClass.ANALOG

                # the ParamEffect row must defer when tap tempo is active
                # N.B. closure captures the right taptempo instance for each row
                enabled_when = None
                if isinstance(controller, Footswitch) and controller.taptempo is not None:
                    _tap = controller.taptempo
                    enabled_when = lambda _tap=_tap: not _tap.is_enabled()  # noqa: E731

                pedalboard_layer.add(
                    BindingDecl(
                        control=ControlRef(cls=cls, id=param.binding),
                        event_kind=event_kind,
                        effects=(ParamEffect(plugin=plugin, symbol=param.symbol),),
                        context=pedalboard_layer.ref,
                        enabled_when=enabled_when,
                    )
                )

    def _surface_external_expression(self, current: Current) -> None:
        """With no expression pedal of ours, a continuous parameter that mod-ui
        has MIDI-learned to CC 11 is an external pedal (e.g. a BLE EV-1-WL) whose
        CC goes straight to mod-host. Show it in the expression slot; display only."""
        if any(c.type == ControlType.EXPRESSION and not c.disabled for c in self._hw.analog_controls):
            return
        slot_taken = any(
            c.id == EXTERNAL_EXPRESSION_SLOT and c.type != ControlType.NAV and not c.disabled
            for c in (*self._hw.analog_controls, *self._hw.encoders)
        )
        if slot_taken:
            return
        for plugin in current.pedalboard.plugins:
            if plugin.parameters is None:
                continue
            for param in plugin.parameters.values():
                if param.binding is None or param.binding in self._hw.controllers:
                    continue
                if param.symbol == BYPASS_SYMBOL or param.type in (Type.TOGGLED, Type.TAPTEMPO):
                    continue
                if param.binding.split(":")[1] != str(EXTERNAL_EXPRESSION_CC):
                    continue
                current.analog_controllers[f"{plugin.instance_id}:{param.name}"] = {
                    "type": ControlType.EXPRESSION,
                    "id": EXTERNAL_EXPRESSION_SLOT,
                    "category": plugin.category,
                    "parameter": param,
                }
                return

    def _bind_volume_encoders(self, current: Current, output_volume: Parameter | None) -> None:
        """Bind the VOLUME-type encoder to the audio card's volume and surface it
        in the assignment display (v3 only in practice — v1 has no VOLUME-typed
        encoder)."""
        for e in self._hw.encoders:
            if e.type == ControlType.VOLUME:
                if output_volume is not None and current.control_for(output_volume) is None:
                    current.bind(e, output_volume)
                current.analog_controllers[ControlType.VOLUME] = e.get_display_info()

    def _bind_external_controllers(self, current: Current, pedalboard_layer: ContextLayer) -> None:
        """Externally-routed controllers: bind a synthetic parameter and show
        them under an "External" category."""
        for controller in self._hw.controllers.values():
            if not self._hw.is_external(controller) or controller.midi_CC is None:
                continue
            port_name = self._hw.external_port_name(controller)
            key = f"{controller.midi_channel}:{controller.midi_CC}"

            if controller.parameter is None:
                if isinstance(controller, AnalogMidiControl):
                    current.attach(
                        controller,
                        self._hw.create_external_parameter(
                            port_name, controller.midi_channel, controller.midi_CC, controller.midi_value
                        ),
                    )
                else:
                    ext_info = PortInfo(
                        name=f"{port_name} CC{controller.midi_CC}",
                        symbol=Symbol(f"external_{controller.midi_CC}"),
                        ranges={"minimum": 0, "maximum": 127},
                        properties=[TTL_INTEGER],
                    )
                    current.bind(
                        controller,
                        Parameter(ext_info, ENCODER_FALLBACK_DEFAULT, key, EXTERNAL_INSTANCE_ID),
                    )

            pedalboard_layer.add(
                BindingDecl(
                    control=ControlRef(cls=ControlClass.ANALOG, id=key),
                    event_kind=EventKind.ROTATE,
                    effects=(MidiCcEffect(cc_ref=key),),
                    context=pedalboard_layer.ref,
                )
            )

            if isinstance(controller, Footswitch):
                # External footswitch: a CC toggle on PRESS, alongside the ROTATE
                # row above. Lives here (not in _bind_footswitch_actions) so the
                # external-routing boundary owns both rows for the same control.
                pedalboard_layer.add(
                    BindingDecl(
                        control=ControlRef(cls=ControlClass.FOOTSWITCH, id=key),
                        event_kind=EventKind.PRESS,
                        effects=(MidiCcEffect(cc_ref=key, toggle=True),),
                        context=pedalboard_layer.ref,
                    )
                )
                continue  # footswitches don't appear in the analog/encoder display

            entry: AnalogDisplayInfo = {
                **controller.get_display_info(),
                "port_name": port_name,
                "midi_cc": controller.midi_CC,
                "category": "External",
            }
            current.analog_controllers[key] = entry

    def _bind_encoder_longpress(self, pedalboard_layer: ContextLayer) -> None:
        """Encoders with a configured longpress callback get a LONGPRESS row keyed
        by encoder_longpress_key: "channel:CC", the same key the ROTATE rows use,
        or the slot of an encoder without a CC."""
        for enc in self._hw.encoders:
            if not isinstance(enc, EncoderController):
                continue
            if enc.longpress is None:
                continue
            pedalboard_layer.add(
                BindingDecl(
                    control=ControlRef(cls=ControlClass.ANALOG, id=encoder_longpress_key(enc)),
                    event_kind=EventKind.LONGPRESS,
                    effects=(self._longpress_effect(enc.longpress, enc),),
                    context=pedalboard_layer.ref,
                )
            )

    def _bind_footswitch_longpress(self, pedalboard_layer: ContextLayer) -> None:
        """A LONGPRESS row for each footswitch held alone and for each chord.
        FootswitchChords decides which key a longpress resolves against. The
        relay row comes first, so it wins over a configured longpress."""

        def add(key: str, effects: tuple[Effect, ...]) -> None:
            pedalboard_layer.add(
                BindingDecl(
                    control=ControlRef(cls=ControlClass.FOOTSWITCH, id=key),
                    event_kind=EventKind.LONGPRESS,
                    effects=effects,
                    context=pedalboard_layer.ref,
                )
            )

        for fs in self._hw.footswitches:
            # One relay today; the relays tuple is future schema.
            if fs.relay_list:
                add(fs.longpress_key, (RelayEffect(relays=("LEFT",)),))
            spec = self._hw.longpress(fs)
            if spec is not None:
                actions = spec if isinstance(spec, tuple) else (spec,)
                add(fs.longpress_key, tuple(self._longpress_effect(a, fs) for a in actions))

        for chord, members in self._hw.chords.items():
            add(chord_key(chord.switches), (self._longpress_effect(chord.action, members[0]),))

    def _bind_footswitch_actions(self, pedalboard_layer: ContextLayer) -> None:
        """Footswitch short-press actions (other than plugin-:bypass, which
        _bind_plugin_parameters already rows) become table rows so dispatch and
        badges share one authority. External footswitches are rowed in
        _bind_external_controllers and skipped here.

        A footswitch with midi_CC is keyed by "channel:CC" (the same identity
        the ParamEffect PRESS rows use). A preset footswitch whose midi_CC was
        cleared by config is keyed by "fs:<slot>" — the dispatcher builds the
        same fallback from fs.id."""
        for fs in self._hw.footswitches:
            if self._hw.is_external(fs):
                continue  # owned by _bind_external_controllers

            def add(effect: Effect, enabled_when: Callable[[], bool] | None = None, key: str = fs.dispatch_key) -> None:
                pedalboard_layer.add(
                    BindingDecl(
                        control=ControlRef(cls=ControlClass.FOOTSWITCH, id=key),
                        event_kind=EventKind.PRESS,
                        effects=(effect,),
                        context=pedalboard_layer.ref,
                        enabled_when=enabled_when,
                    )
                )

            press = self._press_effect(fs)
            if fs.taptempo is not None:
                # Two modes: stamp while tap tempo is on, the ordinary press while
                # it is off. Must come before the plugin-:bypass guard so a
                # footswitch with both still gets its TapTempoEffect row.
                tap = fs.taptempo
                add(TapTempoEffect(), tap.is_enabled)
                if press is not None:
                    add(press, lambda tap=tap: not tap.is_enabled())
                continue

            if fs.parameter is not None:
                continue  # plugin :bypass — _bind_plugin_parameters rowed it

            if press is not None:
                add(press)

    @staticmethod
    def _press_effect(fs: Footswitch) -> Effect | None:
        if fs.preset_direction is not None:
            return PresetEffect(direction=fs.preset_direction)
        if isinstance(fs.preset_callback_arg, str):
            return SnapshotEffect(name=fs.preset_callback_arg)
        if fs.midi_CC is not None:
            return MidiCcEffect(cc_ref=fs.dispatch_key, toggle=True)
        return None

    @staticmethod
    def _longpress_effect(action: str | LongpressAction, control: Controller) -> Effect:
        match action:
            case str():
                return CallbackEffect(name=action)
            case LongpressMidiCC():
                channel = action.midi_channel if action.midi_channel is not None else control.midi_channel
                return RawMidiCcEffect(channel=channel, cc=action.cc, port=action.midi_port)
            case LongpressPreset(preset=SnapshotName(name)):
                return SnapshotEffect(name=name)
            case LongpressPreset():
                return PresetEffect(direction=str(action.preset))
            case LongpressBoard():
                return PedalboardEffect(direction=action.direction)

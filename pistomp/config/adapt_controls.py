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

"""Turn device.yml, pedalboard.yml and hardware.yml into the types that the
application reads.

hardware.yml gives every control its wiring and its CC. The control files then
change one gesture at a time, so a layer cannot disturb what it does not name.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import replace
from typing import TypeVar

from msgspec import UNSET, Struct, UnsetType
from msgspec.structs import asdict
from msgspec.structs import replace as with_fields

from modalapi.external_midi import ExternalMidiConfig
from pistomp.config.model import (
    AnalogBinding,
    ChordBinding,
    ControlType,
    EncoderBinding,
    FootswitchBinding,
    LongpressAction,
    LongpressMidiCC,
    LongpressPreset,
    PedalboardConfig,
    PresetStep,
    SnapshotName,
)
from pistomp.config.schema_controls import (
    SWITCHES,
    ActionSettings,
    Controls,
    KnobGestures,
    KnobWiring,
    PedalGestures,
    PedalWiring,
    Wiring,
)

_S = TypeVar("_S", bound=Struct)
_T = TypeVar("_T")
_B = TypeVar("_B", FootswitchBinding, EncoderBinding, AnalogBinding)

KNOB_IDS = {"tweak1": 1, "tweak2": 2, "tweak3": 3}
PEDAL_IDS = {"exp1": 0, "exp2": 4}  # 1-3 are the knobs

_CALLBACKS = {
    "previous_snapshot": "previous_snapshot",
    "next_snapshot": "next_snapshot",
    "previous_pedalboard": "previous_pedalboard",
    "next_pedalboard": "next_pedalboard",
    "tuner": "toggle_tuner_enable",
    "tap_tempo": "toggle_tap_tempo_enable",
    "metronome": "toggle_metronome_enable",
    "bypass": "toggle_bypass",
}
_TAP_TEMPO = "set_mod_tap_tempo"
_STEPS = {"previous_snapshot": PresetStep.DOWN, "next_snapshot": PresetStep.UP}


def _switch_ids(name: str) -> tuple[int, ...]:
    return tuple(SWITCHES.index(letter) for letter in name.split("+"))


def _merged(layers: Iterable[dict[str, _S | None]]) -> dict[str, _S]:
    """Overlay the wiring of each control key by key. None removes a control."""
    merged: dict[str, _S] = {}
    for layer in layers:
        for name, entry in layer.items():
            if entry is None:
                merged.pop(name, None)
            elif name in merged:
                merged[name] = with_fields(merged[name], **{k: v for k, v in asdict(entry).items() if v is not UNSET})
            else:
                merged[name] = entry
    return merged


def _optional(value: _T | UnsetType) -> _T | None:
    return None if value is UNSET else value


def wire(version: float, layers: tuple[Wiring, ...]) -> PedalboardConfig:
    """Every fitted control, sending its own CC and doing nothing when held."""
    channel = next((w.midi_channel for w in reversed(layers) if w.midi_channel is not None), 1) - 1

    def analog(control_id: int, kind: ControlType, wiring: KnobWiring | PedalWiring) -> AnalogBinding:
        return AnalogBinding(
            id=control_id,
            adc_input=_optional(wiring.adc_input),
            type=kind,
            threshold=16,
            autosync=kind is ControlType.EXPRESSION,
            midi_CC=_optional(wiring.cc),
            midi_channel=channel,
            midi_port=None,
            disable=False,
        )

    switches = _merged(w.switches for w in layers)
    knobs = _merged(w.knobs for w in layers)
    pedals = _merged(w.pedals for w in layers)
    return PedalboardConfig(
        version=version,
        midi_channel=channel,
        external_midi=ExternalMidiConfig(),
        blend_snapshots=(),
        footswitches=tuple(
            FootswitchBinding(
                id=SWITCHES.index(name),
                adc_input=_optional(w.adc_input),
                gpio_input=None,
                debounce_input=_optional(w.debounce_input),
                gpio_output=_optional(w.gpio_output),
                ledstrip_position=_optional(w.ledstrip_position),
                tap_tempo=None,
                midi_CC=_optional(w.cc),
                midi_channel=channel,
                midi_port=None,
                longpress=None,
                preset=None,
                uses_relay=False,
                color=_optional(w.color),
                disable=False,
            )
            for name, w in sorted(switches.items())
        ),
        chords=(),
        # A knob on an ADC channel is a pot; without one it is an encoder, whose pins are fixed in code.
        encoders=tuple(
            EncoderBinding(
                id=KNOB_IDS[name],
                type=ControlType.KNOB,
                midi_CC=_optional(w.cc),
                midi_channel=channel,
                midi_port=None,
                longpress=None,
                disable=False,
            )
            for name, w in sorted(knobs.items())
            if w.adc_input is UNSET
        ),
        analog_controls=(
            *(analog(PEDAL_IDS[name], ControlType.EXPRESSION, w) for name, w in sorted(pedals.items())),
            *(
                analog(KNOB_IDS[name], ControlType.KNOB, w)
                for name, w in sorted(knobs.items())
                if w.adc_input is not UNSET
            ),
        ),
    )


def _sending(binding: _B, action: str | ActionSettings, wired: _B) -> _B:
    """`binding` sending what `action` asks for; a plain word sends its own CC."""
    if isinstance(action, ActionSettings) and action.cc is not UNSET:
        channel = wired.midi_channel if action.channel is UNSET else action.channel - 1
        return replace(binding, midi_CC=action.cc, midi_channel=channel, midi_port=_optional(action.to))
    return replace(binding, midi_CC=wired.midi_CC, midi_channel=wired.midi_channel, midi_port=None)


def _pressing(binding: FootswitchBinding, press: str | ActionSettings, wired: FootswitchBinding) -> FootswitchBinding:
    preset = None
    if isinstance(press, str):
        preset = _STEPS.get(press)
    elif press.snapshot is not UNSET:
        preset = SnapshotName(press.snapshot)
    return replace(_sending(binding, press, wired), preset=preset)


def _held(hold: str | ActionSettings, midi_channel: int) -> str | LongpressAction | None:
    if isinstance(hold, str):
        return _CALLBACKS.get(hold)  # "nothing" has none
    if hold.snapshot is not UNSET:
        return LongpressPreset(SnapshotName(hold.snapshot))
    if hold.cc is UNSET:
        return None
    channel = midi_channel if hold.channel is UNSET else hold.channel - 1
    return LongpressMidiCC(cc=hold.cc, midi_channel=channel, midi_port=_optional(hold.to))


def _footswitches(config: PedalboardConfig, controls: Controls, wired: PedalboardConfig) -> list[FootswitchBinding]:
    found: list[FootswitchBinding] = []
    for binding in config.footswitches:
        gestures = controls.switches.get(SWITCHES[binding.id]) if binding.id < len(SWITCHES) else None
        own = wired.footswitch(binding.id)
        if gestures is not None and own is not None:
            if gestures.press is not UNSET:
                binding = _pressing(binding, gestures.press, own)
            if gestures.hold is not UNSET:
                action = _held(gestures.hold, config.midi_channel)
                binding = replace(
                    binding,
                    longpress=(action,) if isinstance(action, str) else action,
                    uses_relay=False,
                )
        found.append(binding)

    # The footswitch that turns tap tempo on is the one to tap. Turned on from a
    # knob or a chord, tapping stays where the layer below has it.
    tappers = [b.id for b in found if b.longpress == (_CALLBACKS["tap_tempo"],)]
    if tappers:
        found = [replace(b, tap_tempo=_TAP_TEMPO if b.id in tappers else None) for b in found]
    return found


def _chords(config: PedalboardConfig, controls: Controls) -> tuple[ChordBinding, ...]:
    chords = {c.switches: c for c in config.chords}
    for name, gestures in controls.chords.items():
        if gestures.hold is UNSET:
            continue
        switches = _switch_ids(name)
        action = _held(gestures.hold, config.midi_channel)
        if action is None:
            chords.pop(switches, None)
        else:
            chords[switches] = ChordBinding(switches=switches, action=action)
    return tuple(chords[k] for k in sorted(chords))


def _encoder(binding: EncoderBinding, gestures: KnobGestures, wired: EncoderBinding, channel: int) -> EncoderBinding:
    if gestures.turn == "volume":
        binding = replace(_sending(binding, "volume", wired), type=ControlType.VOLUME, midi_CC=None)
    elif gestures.turn is not UNSET:
        binding = replace(_sending(binding, gestures.turn, wired), type=ControlType.KNOB)
    if gestures.hold is not UNSET:
        binding = replace(binding, longpress=_held(gestures.hold, channel))
    return binding


def _pot(binding: AnalogBinding, name: str, gestures: KnobGestures, wired: AnalogBinding) -> AnalogBinding:
    if gestures.hold is not UNSET:
        logging.warning("config: %s has no button to hold", name)
    if gestures.turn == "volume":
        logging.warning("config: %s cannot be the volume knob", name)
    elif gestures.turn is not UNSET:
        binding = _sending(binding, gestures.turn, wired)
    return binding


def _pedal(binding: AnalogBinding, gestures: PedalGestures, wired: AnalogBinding) -> AnalogBinding:
    if gestures.enabled is not UNSET:
        binding = replace(binding, disable=not gestures.enabled)
    if gestures.sweep is not UNSET:
        binding = _sending(binding, gestures.sweep, wired)
    return binding


def apply(config: PedalboardConfig, controls: Controls, wired: PedalboardConfig) -> PedalboardConfig:
    """Lay one file over `config`. `wired` holds the CC that each control sends
    when a layer sets it back to `parameter`."""
    knobs = {KNOB_IDS[name]: (name, gestures) for name, gestures in controls.knobs.items()}
    pedals = {PEDAL_IDS[name]: gestures for name, gestures in controls.pedals.items()}

    encoders: list[EncoderBinding] = []
    for binding in config.encoders:
        own = wired.encoder(binding.id)
        if binding.id in knobs and own is not None:
            binding = _encoder(binding, knobs[binding.id][1], own, config.midi_channel)
        encoders.append(binding)

    analog: list[AnalogBinding] = []
    for binding in config.analog_controls:
        own = wired.analog_control(binding.id)
        if own is not None and binding.type is ControlType.EXPRESSION and binding.id in pedals:
            binding = _pedal(binding, pedals[binding.id], own)
        elif own is not None and binding.type is ControlType.KNOB and binding.id in knobs:
            name, gestures = knobs[binding.id]
            binding = _pot(binding, name, gestures, own)
        analog.append(binding)

    return replace(
        config,
        footswitches=tuple(_footswitches(config, controls, wired)),
        chords=_chords(config, controls),
        encoders=tuple(encoders),
        analog_controls=tuple(analog),
    )

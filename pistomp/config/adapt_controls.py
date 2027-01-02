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

"""Lay the `controls` section of a file over a config, one gesture at a time,
so a layer cannot disturb what it does not name."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import TypeVar

from msgspec import UNSET, UnsetType

from pistomp.config.adapt_v1 import on_channel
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
    PedalGestures,
)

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


def _optional(value: _T | UnsetType) -> _T | None:
    return None if value is UNSET else value


def _internal(binding: _B, channel: int) -> _B:
    """`binding` sending to MOD, where default_config.yml routes it to other gear."""
    return binding if binding.midi_port is None else replace(binding, midi_port=None, midi_channel=channel)


# What default_config.yml leaves out on a stock unit, by major hardware version.
_TWEAK3_CC = {3: 72}
_EXP1_WIRING = {2: (7, 77), 3: (5, 75)}  # ADC channel, CC


def wiring(config: PedalboardConfig) -> PedalboardConfig:
    """What every control is wired to send, from default_config.yml. It cannot
    give the volume knob a CC, and has no entry for a pedal that is not fitted,
    so those come from the stock unit unless another control uses them."""
    taken = {b.midi_CC for b in (*config.footswitches, *config.encoders, *config.analog_controls)}
    major = int(config.version)

    encoders = config.encoders
    cc = _TWEAK3_CC.get(major)
    if cc not in taken:
        encoders = tuple(
            replace(e, midi_CC=cc) if e.id == KNOB_IDS["tweak3"] and e.type is ControlType.VOLUME else e
            for e in encoders
        )

    analog = config.analog_controls
    if major in _EXP1_WIRING:
        adc_input, cc = _EXP1_WIRING[major]
        free = cc not in taken and all(a.id != PEDAL_IDS["exp1"] and a.adc_input != adc_input for a in analog)
        if free:
            pedal = AnalogBinding(
                id=PEDAL_IDS["exp1"],
                adc_input=adc_input,
                type=ControlType.EXPRESSION,
                threshold=16,
                autosync=True,
                midi_CC=cc,
                midi_channel=config.midi_channel,
                midi_port=None,
                disable=True,
            )
            analog = (pedal, *analog)
    channel = config.midi_channel
    return replace(
        config,
        footswitches=tuple(_internal(b, channel) for b in config.footswitches),
        encoders=tuple(_internal(b, channel) for b in encoders),
        analog_controls=tuple(_internal(b, channel) for b in analog),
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
    wired = on_channel(wired, config.midi_channel)
    knobs = {KNOB_IDS[name]: (name, gestures) for name, gestures in controls.knobs.items()}
    pedals = {PEDAL_IDS[name]: gestures for name, gestures in controls.pedals.items()}

    encoders: list[EncoderBinding] = []
    for binding in config.encoders:
        own = wired.encoder(binding.id)
        if binding.id in knobs and own is not None:
            binding = _encoder(binding, knobs[binding.id][1], own, config.midi_channel)
        encoders.append(binding)

    fitted = {a.id for a in config.analog_controls}
    added = [
        a for a in wired.analog_controls if a.id not in fitted and a.id in pedals and pedals[a.id].enabled is True
    ]
    analog: list[AnalogBinding] = []
    for binding in (*added, *config.analog_controls):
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

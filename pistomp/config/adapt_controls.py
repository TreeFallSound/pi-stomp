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
    Controls,
    KnobGestures,
    PedalGestures,
    SendCc,
    SnapshotOrCc,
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


# A stock unit's exp1, by major hardware version: ADC channel and CC.
_EXP1_WIRING = {2: (7, 77), 3: (5, 75)}


def _added_exp1(config: PedalboardConfig) -> tuple[AnalogBinding, ...]:
    """The pedal that default_config.yml leaves out, unless something else has its input."""
    wiring = _EXP1_WIRING.get(int(config.version))
    if wiring is None or any(a.id == PEDAL_IDS["exp1"] or a.adc_input == wiring[0] for a in config.analog_controls):
        return ()
    adc_input, cc = wiring
    return (
        AnalogBinding(
            id=PEDAL_IDS["exp1"],
            adc_input=adc_input,
            type=ControlType.EXPRESSION,
            threshold=16,
            autosync=True,
            midi_CC=cc,
            midi_channel=config.midi_channel,
            midi_port=None,
            disable=False,
        ),
    )


def _sending(binding: _B, action: str | SendCc | SnapshotOrCc, channel: int) -> _B:
    """`binding` sending what `action` asks for. Anything but a CC sends none, or
    a plugin that learned the old one would answer as well."""
    if isinstance(action, str) or action.cc is UNSET:
        return replace(binding, midi_CC=None, midi_channel=channel, midi_port=None)
    if action.channel is not UNSET:
        channel = action.channel - 1
    return replace(binding, midi_CC=action.cc, midi_channel=channel, midi_port=_optional(action.to))


def _pressing(binding: FootswitchBinding, press: str | SnapshotOrCc, channel: int) -> FootswitchBinding:
    preset = None
    if isinstance(press, str):
        preset = _STEPS.get(press)
    elif press.snapshot is not UNSET:
        preset = SnapshotName(press.snapshot)
    return replace(_sending(binding, press, channel), preset=preset)


def _held(hold: str | SnapshotOrCc, channel: int) -> str | LongpressAction | None:
    if isinstance(hold, str):
        return _CALLBACKS.get(hold)  # "none" has none
    if hold.snapshot is not UNSET:
        return LongpressPreset(SnapshotName(hold.snapshot))
    if hold.cc is UNSET:
        return None
    if hold.channel is not UNSET:
        channel = hold.channel - 1
    return LongpressMidiCC(cc=hold.cc, midi_channel=channel, midi_port=_optional(hold.to))


def _footswitches(config: PedalboardConfig, controls: Controls) -> list[FootswitchBinding]:
    found: list[FootswitchBinding] = []
    for binding in config.footswitches:
        gestures = controls.switches.get(SWITCHES[binding.id]) if binding.id < len(SWITCHES) else None
        if gestures is not None:
            if gestures.press is not UNSET:
                binding = _pressing(binding, gestures.press, config.midi_channel)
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


def _encoder(binding: EncoderBinding, gestures: KnobGestures, channel: int) -> EncoderBinding:
    if gestures.turn is not UNSET:
        kind = ControlType.VOLUME if gestures.turn == "volume" else ControlType.KNOB
        binding = replace(_sending(binding, gestures.turn, channel), type=kind)
    if gestures.hold is not UNSET:
        binding = replace(binding, longpress=_held(gestures.hold, channel))
    return binding


def _pot(binding: AnalogBinding, name: str, gestures: KnobGestures, channel: int) -> AnalogBinding:
    if gestures.hold is not UNSET:
        logging.warning("config: %s has no button to hold", name)
    if gestures.turn == "volume":
        logging.warning("config: %s cannot be the volume knob", name)
    elif gestures.turn is not UNSET:
        binding = _sending(binding, gestures.turn, channel)
    return binding


def _pedal(binding: AnalogBinding, gestures: PedalGestures, channel: int) -> AnalogBinding:
    if gestures.enabled is not UNSET:
        binding = replace(binding, disable=not gestures.enabled)
    if gestures.sweep is not UNSET:
        binding = _sending(binding, gestures.sweep, channel)
    return binding


def apply(config: PedalboardConfig, controls: Controls) -> PedalboardConfig:
    """Lay one file over `config`."""
    channel = config.midi_channel
    knobs = {KNOB_IDS[name]: (name, gestures) for name, gestures in controls.knobs.items()}
    pedals = {PEDAL_IDS[name]: gestures for name, gestures in controls.pedals.items()}

    exp1 = controls.pedals.get("exp1")
    added = _added_exp1(config) if exp1 is not None and exp1.enabled is True else ()
    analog: list[AnalogBinding] = []
    for binding in (*added, *config.analog_controls):
        if binding.type is ControlType.EXPRESSION and binding.id in pedals:
            binding = _pedal(binding, pedals[binding.id], channel)
        elif binding.type is ControlType.KNOB and binding.id in knobs:
            name, gestures = knobs[binding.id]
            binding = _pot(binding, name, gestures, channel)
        analog.append(binding)

    return replace(
        config,
        footswitches=tuple(_footswitches(config, controls)),
        chords=_chords(config, controls),
        encoders=tuple(_encoder(b, knobs[b.id][1], channel) if b.id in knobs else b for b in config.encoders),
        analog_controls=tuple(analog),
    )

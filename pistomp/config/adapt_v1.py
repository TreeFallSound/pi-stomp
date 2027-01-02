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

"""Turn a version 1 document into the types that the application reads.

The built-in defaults live here, because a later file format can default
differently. UNSET does not cross this boundary.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TypeVar

from msgspec import UNSET, Struct, UnsetType
from msgspec.structs import asdict

from modalapi.external_midi import ExternalMidiConfig
from pistomp.config import schema_v1 as v1
from pistomp.config.model import (
    AnalogBinding,
    ChordBinding,
    ControlType,
    EncoderBinding,
    FootswitchBinding,
    LongpressBoard,
    LongpressMidiCC,
    LongpressPreset,
    LongpressSpec,
    PedalboardConfig,
    PresetAction,
    PresetStep,
)

_T = TypeVar("_T")
_B = TypeVar("_B", FootswitchBinding, EncoderBinding, AnalogBinding)

RELAY_BYPASS = ("LEFT", "LEFT_RIGHT")


def _value(value: _T | None | UnsetType, default: _T) -> _T:
    """Read a field that cannot hold null. Absent and null give the default."""
    if value is UNSET or value is None:
        return default
    return value


def _nullable(value: _T | None | UnsetType) -> _T | None:
    """Read a field where null clears the value."""
    return None if value is UNSET else value


def _midi_cc(value: int | str | None | UnsetType) -> int | None:
    """The string 'None' and null both mean no CC."""
    if value is UNSET or value is None or isinstance(value, str):
        return None
    return value


def _longpress(value: v1.Longpress | None | UnsetType) -> LongpressSpec | None:
    if value is UNSET or value is None:
        return None
    if isinstance(value, str):
        return (value,)  # one action name; a chord is a list
    if isinstance(value, list):
        return tuple(value)
    if value.midi_CC is not UNSET:
        return LongpressMidiCC(cc=value.midi_CC)
    if value.preset is not UNSET and value.preset is not None:
        p = value.preset
        return LongpressPreset(preset=PresetStep(p) if isinstance(p, str) else p)
    return LongpressBoard(direction=str(value.pedalboard))


def _hold(
    chords: tuple[ChordBinding, ...], layer: dict[int, v1.Longpress | None]
) -> tuple[tuple[ChordBinding, ...], dict[int, LongpressSpec | None]]:
    """Read one layer's longpresses over the chords below it.

    In this format a chord is a name that several footswitches list. Each layer
    is grouped alone: a board that changes one footswitch must neither break the
    chord it is in nor form one with a footswitch the board never mentions.
    """
    specs = {control_id: _longpress(value) for control_id, value in layer.items()}
    groups: dict[str, set[int]] = {}
    for control_id, spec in specs.items():
        for name in spec if isinstance(spec, tuple) else ():
            groups.setdefault(name, set()).add(control_id)

    kept: list[ChordBinding] = []
    for chord in chords:
        members = set(chord.switches)
        named = groups.get(chord.action, set()) if isinstance(chord.action, str) else set()
        if members < named:
            continue  # the layer lists the same chord with more footswitches
        if members <= specs.keys() and not named & members:
            continue  # the layer changes every member and leaves the chord out
        kept.append(chord)

    in_chord: dict[int, set[str]] = {}
    for chord in kept:
        if isinstance(chord.action, str):
            for control_id in chord.switches:
                in_chord.setdefault(control_id, set()).add(chord.action)
    for name, members in groups.items():
        if len(members) > 1 and not any(name in in_chord.get(m, ()) for m in members):
            kept.append(ChordBinding(switches=tuple(sorted(members)), action=name))
            for control_id in members:
                in_chord.setdefault(control_id, set()).add(name)

    solo: dict[int, LongpressSpec | None] = {}
    for control_id, spec in specs.items():
        if isinstance(spec, tuple):
            spec = tuple(name for name in spec if name not in in_chord.get(control_id, ())) or None
        solo[control_id] = spec
    return tuple(kept), solo


def _preset(value: int | str | None | UnsetType) -> PresetAction | None:
    if value is UNSET or value is None:
        return None
    return PresetStep(value) if isinstance(value, str) else value


def _footswitch(
    entry: v1.FootswitchEntry, midi_channel: int, longpress: LongpressSpec | None = None
) -> FootswitchBinding:
    return FootswitchBinding(
        id=entry.id,
        adc_input=_nullable(entry.adc_input),
        gpio_input=_nullable(entry.gpio_input),
        debounce_input=_nullable(entry.debounce_input),
        gpio_output=_nullable(entry.gpio_output),
        ledstrip_position=_nullable(entry.ledstrip_position),
        tap_tempo=_nullable(entry.tap_tempo),
        midi_CC=_midi_cc(entry.midi_CC),
        midi_channel=_value(entry.midi_channel, midi_channel),
        midi_port=_nullable(entry.midi_port),
        longpress=longpress,
        preset=_preset(entry.preset),
        uses_relay=_nullable(entry.bypass) in RELAY_BYPASS,
        color=_nullable(entry.color),
        disable=_value(entry.disable, False),
    )


def _encoder(entry: v1.EncoderEntry, midi_channel: int) -> EncoderBinding:
    control_type = ControlType(_value(entry.type, ControlType.KNOB))
    return EncoderBinding(
        id=entry.id,
        type=control_type,
        midi_CC=None if control_type is ControlType.VOLUME else _midi_cc(entry.midi_CC),
        midi_channel=_value(entry.midi_channel, midi_channel),
        midi_port=_nullable(entry.midi_port),
        longpress=_nullable(entry.longpress),
        disable=_value(entry.disable, False),
    )


def _analog_control(entry: v1.AnalogEntry, midi_channel: int) -> AnalogBinding:
    return AnalogBinding(
        id=entry.id,
        adc_input=_nullable(entry.adc_input),
        type=ControlType(_value(entry.type, ControlType.KNOB)),
        threshold=_value(entry.threshold, 16),
        autosync=_value(entry.autosync, False),
        midi_CC=_midi_cc(entry.midi_CC),
        midi_channel=_value(entry.midi_channel, midi_channel),
        midi_port=_nullable(entry.midi_port),
        disable=_value(entry.disable, False),
    )


def _external_midi(section: v1.ExternalMidiSection) -> ExternalMidiConfig:
    return ExternalMidiConfig(
        enabled=_value(section.enabled, False),
        send_delay_ms=_value(section.send_delay_ms, 10),
        messages=_value(section.messages, {}),
    )


def _wire_channel(file_channel: int) -> int:
    """hardware.midi.channel shipped as 1-based; adapt it to the 0-based wire value."""
    return file_channel - 1 if file_channel > 0 else 0


# v3 files from before chords existed say nothing about them, and nothing updates those files.
_V3_CHORDS = (
    ChordBinding(switches=(0, 1), action="previous_pedalboard"),
    ChordBinding(switches=(2, 3), action="next_pedalboard"),
)


def _standard_chords(document: v1.MergedDocument) -> tuple[ChordBinding, ...]:
    fitted = {e.id for e in document.footswitches}
    if int(_value(document.version, 0.0)) != 3:
        return ()
    return tuple(c for c in _V3_CHORDS if fitted.issuperset(c.switches))


def adapt(document: v1.MergedDocument) -> PedalboardConfig:
    """Apply the built-in defaults and normalise the file vocabulary."""
    midi_channel = _wire_channel(_value(document.midi_channel, 1))
    chords: tuple[ChordBinding, ...] = ()
    holds: dict[int, LongpressSpec | None] = {}
    for layer in document.longpress_layers:
        chords, solo = _hold(chords, layer)
        holds.update(solo)
        if not chords and layer is document.longpress_layers[0]:
            chords = _standard_chords(document)
    return PedalboardConfig(
        version=_value(document.version, 0.0),
        midi_channel=midi_channel,
        external_midi=_external_midi(document.external_midi),
        blend_snapshots=tuple(document.blend_snapshots),
        footswitches=tuple(_footswitch(e, midi_channel, holds.get(e.id)) for e in document.footswitches),
        chords=chords,
        encoders=tuple(_encoder(e, midi_channel) for e in document.encoders),
        analog_controls=tuple(_analog_control(e, midi_channel) for e in document.analog_controllers),
    )


def on_channel(config: PedalboardConfig, channel: int) -> PedalboardConfig:
    """`config` with the global MIDI channel, and the controls that follow it, moved."""

    def moved(binding: _B) -> _B:
        if binding.midi_port is None and binding.midi_channel == config.midi_channel:
            return replace(binding, midi_channel=channel)
        return binding

    return replace(
        config,
        midi_channel=channel,
        footswitches=tuple(moved(b) for b in config.footswitches),
        encoders=tuple(moved(b) for b in config.encoders),
        analog_controls=tuple(moved(b) for b in config.analog_controls),
    )


# The keys that decide together what a press or a turn does. Setting one sets them all.
_SENDS = {"midi_CC", "midi_channel", "midi_port"}
_PRESS = _SENDS | {"preset"}
_TURN = _SENDS | {"type"}
_MODEL_FIELD = {"bypass": "uses_relay"}


def _overlaid(binding: _B, entry: Struct, old: _B | None, gesture: set[str]) -> _B:
    """`binding` with the keys that `entry` sets, as `old` has them."""
    if old is None:
        return binding
    keys = {k for k, v in asdict(entry).items() if v is not UNSET}
    if keys & gesture:
        keys |= gesture
    values = vars(old)
    fields = {_MODEL_FIELD.get(k, k) for k in keys}
    return replace(binding, **{f: values[f] for f in fields})


def overlay(config: PedalboardConfig, document: v1.ConfigDocument, old: PedalboardConfig) -> PedalboardConfig:
    """Lay a board's config.yml over `config`, which a device.yml may have changed.
    `old` is the same board read from the old files alone."""
    config = replace(
        on_channel(config, old.midi_channel), external_midi=old.external_midi, blend_snapshots=old.blend_snapshots
    )
    section = document.hardware
    if section is UNSET:
        return config

    switches = {e.id: e for e in _value(section.footswitches, None) or ()}
    knobs = {e.id: e for e in _value(section.encoders, None) or ()}
    analog = {e.id: e for e in _value(section.analog_controllers, None) or ()}

    chords, _ = _hold(config.chords, v1.longpress_layer(section, {b.id for b in config.footswitches}))
    return replace(
        config,
        footswitches=tuple(
            _overlaid(b, switches[b.id], old.footswitch(b.id), _PRESS) if b.id in switches else b
            for b in config.footswitches
        ),
        chords=chords,
        encoders=tuple(
            _overlaid(b, knobs[b.id], old.encoder(b.id), _TURN) if b.id in knobs else b
            for b in config.encoders
        ),
        analog_controls=tuple(
            _overlaid(b, analog[b.id], old.analog_control(b.id), _SENDS) if b.id in analog else b
            for b in config.analog_controls
        ),
    )

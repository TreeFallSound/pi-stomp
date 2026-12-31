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

"""The format of device.yml, pedalboard.yml and hardware.yml.

The files have no version number, so this schema only grows: add keys and
actions, never remove, rename or change the meaning of one. An entry that this
release does not know is skipped with a warning, and the layer below shows
through. Nothing else in the file is affected.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal, TypeVar

import msgspec
from msgspec import UNSET, Meta, Struct, UnsetType, convert
from msgspec.structs import fields

DEVICE_FILE = "device.yml"
PEDALBOARD_FILE = "pedalboard.yml"
HARDWARE_FILE = "hardware.yml"

_DIALECT = "https://json-schema.org/draft/2020-12/schema"

SWITCHES = "ABCDEFGH"
SWITCH_PATTERN = f"^[{SWITCHES}]$"
# Two or more letters in ascending order, no repeats.
CHORD_PATTERN = r"^(?=.*\+)(?!.*\+$)" + "".join(rf"({s}(\+|$))?" for s in SWITCHES) + "$"
KNOB_PATTERN = "^tweak[1-3]$"
PEDAL_PATTERN = "^exp[12]$"

class ActionSettings(Struct, frozen=True, forbid_unknown_fields=True):
    """An action with settings: a snapshot by name, or a MIDI CC."""

    snapshot: Annotated[str, Meta(description="Name of the snapshot to load")] | UnsetType = UNSET
    cc: Annotated[int, Meta(ge=0, le=127, description="MIDI CC to send")] | UnsetType = UNSET
    channel: (
        Annotated[int, Meta(ge=1, le=16, description="MIDI channel, 1-16. Required with `to`")] | UnsetType
    ) = UNSET
    to: (
        Annotated[str, Meta(description="Send to this MIDI device, by its name in `aconnect -l`")] | UnsetType
    ) = UNSET

    def __post_init__(self) -> None:
        if (self.snapshot is UNSET) == (self.cc is UNSET):
            raise ValueError("needs exactly one of snapshot and cc")
        if self.cc is UNSET and (self.channel is not UNSET or self.to is not UNSET):
            raise ValueError("channel and to need cc")
        if self.to is not UNSET and self.channel is UNSET:
            raise ValueError("to needs channel")


HoldWord = Literal[
    "nothing",
    "previous_snapshot",
    "next_snapshot",
    "previous_pedalboard",
    "next_pedalboard",
    "tuner",
    "tap_tempo",
    "metronome",
    "bypass",
]
Press = Annotated[
    Literal["parameter", "previous_snapshot", "next_snapshot"] | ActionSettings,
    Meta(description="Pressed and released. `parameter` toggles whatever the pedalboard assigns to it"),
]
Hold = Annotated[HoldWord | ActionSettings, Meta(description="Held down. `nothing` cancels a hold set by a lower layer")]
Turn = Annotated[
    Literal["parameter", "volume"] | ActionSettings,
    Meta(description="Turned. `parameter` moves whatever the pedalboard assigns to it"),
]
Sweep = Annotated[
    Literal["parameter"] | ActionSettings,
    Meta(description="Moved. `parameter` moves whatever the pedalboard assigns to it"),
]


class SwitchGestures(Struct, frozen=True, forbid_unknown_fields=True):
    press: Press | UnsetType = UNSET
    hold: Hold | UnsetType = UNSET


class ChordGestures(Struct, frozen=True, forbid_unknown_fields=True):
    hold: Hold | UnsetType = UNSET


class KnobGestures(Struct, frozen=True, forbid_unknown_fields=True):
    turn: Turn | UnsetType = UNSET
    hold: Hold | UnsetType = UNSET


class PedalGestures(Struct, frozen=True, forbid_unknown_fields=True):
    sweep: Sweep | UnsetType = UNSET
    enabled: Annotated[bool, Meta(description="Whether this pi-Stomp has the pedal")] | UnsetType = UNSET


AdcInput = Annotated[int, Meta(ge=0, le=7, description="ADC channel it is wired to")]
Cc = Annotated[int, Meta(ge=0, le=127, description="MIDI CC it sends")]
Channel = Annotated[int, Meta(ge=1, le=16, description="MIDI channel that every control sends on, 1-16")]


class SwitchWiring(Struct, frozen=True, forbid_unknown_fields=True):
    adc_input: AdcInput | UnsetType = UNSET
    debounce_input: Annotated[int, Meta(ge=0, le=4, description="Debounced input it is wired to")] | UnsetType = UNSET
    gpio_output: Annotated[int, Meta(ge=0, description="GPIO pin of its LED")] | UnsetType = UNSET
    ledstrip_position: Annotated[int, Meta(ge=0, description="Its LED's place on the strip")] | UnsetType = UNSET
    color: Annotated[str, Meta(description="Colour of its LED, as drawn on the screen")] | UnsetType = UNSET
    cc: Cc | UnsetType = UNSET


class KnobWiring(Struct, frozen=True, forbid_unknown_fields=True):
    adc_input: AdcInput | UnsetType = UNSET
    cc: Cc | UnsetType = UNSET


class PedalWiring(Struct, frozen=True, forbid_unknown_fields=True):
    adc_input: AdcInput | UnsetType = UNSET
    cc: Cc | UnsetType = UNSET


@dataclass(frozen=True)
class Controls:
    """What a device.yml or pedalboard.yml sets."""

    switches: dict[str, SwitchGestures] = field(default_factory=dict)
    chords: dict[str, ChordGestures] = field(default_factory=dict)
    knobs: dict[str, KnobGestures] = field(default_factory=dict)
    pedals: dict[str, PedalGestures] = field(default_factory=dict)


@dataclass(frozen=True)
class Wiring:
    """What a hardware.yml sets. None is a control that is not fitted."""

    midi_channel: int | None = None
    switches: dict[str, SwitchWiring | None] = field(default_factory=dict)
    knobs: dict[str, KnobWiring | None] = field(default_factory=dict)
    pedals: dict[str, PedalWiring | None] = field(default_factory=dict)


_S = TypeVar("_S", bound=Struct)
_Scope = Literal["device", "pedalboard", "hardware"]


def _refusal(scope: _Scope, key: str, value: object) -> str | None:
    """Why a valid setting does not belong in this file."""
    if scope == "device" and isinstance(value, ActionSettings) and value.snapshot is not UNSET:
        return "only a pedalboard can name a snapshot"
    if scope == "pedalboard" and key == "enabled":
        return f"belongs in {DEVICE_FILE}"
    return None


def _entry(body: Any, kind: type[_S], scope: _Scope, where: str) -> _S | None:
    """One control, with the keys that this release understands."""
    if not isinstance(body, dict):
        logging.warning("config: ignoring %s, expected a mapping", where)
        return None
    known = {f.name: f.type for f in fields(kind)}
    found: dict[str, Any] = {}
    for key, raw in body.items():
        if key not in known:
            logging.warning("config: %s: ignoring unknown key %r", where, key)
            continue
        try:
            value = convert(raw, known[key])
        except msgspec.ValidationError as e:
            logging.warning("config: ignoring %s.%s: %s", where, key, e)
            continue
        refusal = _refusal(scope, key, value)
        if refusal is not None:
            logging.warning("config: ignoring %s.%s: %s", where, key, refusal)
            continue
        found[key] = value
    return kind(**found)


class _File:
    """A YAML mapping read one entry at a time."""

    def __init__(self, raw: Any, scope: _Scope, source: str | Path):
        if raw is not None and not isinstance(raw, dict):
            logging.warning("config: ignoring %s, expected a mapping", source)
            raw = None
        self._raw: dict[Any, Any] = raw or {}
        self._scope: _Scope = scope
        self._source = source
        for key in self._raw:
            if key not in ("footswitches", "knobs", "pedals") and not (scope == "hardware" and key == "midi_channel"):
                logging.warning("config: %s: ignoring unknown key %r", source, key)

    @property
    def midi_channel(self) -> int | None:
        if "midi_channel" not in self._raw:
            return None
        try:
            return convert(self._raw["midi_channel"], Channel)
        except msgspec.ValidationError as e:
            logging.warning("config: %s: ignoring midi_channel: %s", self._source, e)
            return None

    def section(self, name: str) -> dict[Any, Any]:
        section = self._raw.get(name)
        if section is not None and not isinstance(section, dict):
            logging.warning("config: %s: ignoring %s, expected a mapping", self._source, name)
            return {}
        return section or {}

    def controls(self, name: str, kinds: dict[str, type[_S]]) -> dict[str, _S | None]:
        """The controls of a section, by name. `kinds` gives the type for each
        pattern of names. None is a control with nothing under it."""
        found: dict[str, _S | None] = {}
        for key, body in self.section(name).items():
            kind = next((k for p, k in kinds.items() if isinstance(key, str) and re.match(p, key)), None)
            if kind is None:
                logging.warning("config: %s: ignoring unknown control %r in %s", self._source, key, name)
                continue
            found[key] = None
            if body is not None:
                entry = _entry(body, kind, self._scope, f"{self._source}: {name}.{key}")
                if entry is None:
                    del found[key]
                else:
                    found[key] = entry
        return found


def _set(entries: dict[str, _S | None]) -> dict[str, _S]:
    return {k: v for k, v in entries.items() if v is not None}


def parse_controls(raw: Any, scope: Literal["device", "pedalboard"], source: str | Path) -> Controls:
    """Build a layer from already-loaded YAML data."""
    file = _File(raw, scope, source)
    switches = _set(file.controls("footswitches", {SWITCH_PATTERN: SwitchGestures, CHORD_PATTERN: ChordGestures}))
    return Controls(
        switches={k: v for k, v in switches.items() if isinstance(v, SwitchGestures)},
        chords={k: v for k, v in switches.items() if isinstance(v, ChordGestures)},
        knobs=_set(file.controls("knobs", {KNOB_PATTERN: KnobGestures})),
        pedals=_set(file.controls("pedals", {PEDAL_PATTERN: PedalGestures})),
    )


def parse_wiring(raw: Any, source: str | Path) -> Wiring:
    """Build a hardware layer from already-loaded YAML data."""
    file = _File(raw, "hardware", source)
    return Wiring(
        midi_channel=file.midi_channel,
        switches=file.controls("footswitches", {SWITCH_PATTERN: SwitchWiring}),
        knobs=file.controls("knobs", {KNOB_PATTERN: KnobWiring}),
        pedals=file.controls("pedals", {PEDAL_PATTERN: PedalWiring}),
    )


def read_yaml(path: Path) -> Any | None:
    """The file's data, or None when it is missing or not YAML."""
    try:
        return msgspec.yaml.decode(path.read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, msgspec.DecodeError):
        logging.exception("config: ignoring %s", path)
        return None


def json_schema(file: str) -> dict[str, Any]:
    """The JSON Schema of one of the three files, for editors."""
    hardware = file == HARDWARE_FILE
    kinds: dict[str, dict[str, type[Struct]]] = {
        "footswitches": (
            {SWITCH_PATTERN: SwitchWiring}
            if hardware
            else {SWITCH_PATTERN: SwitchGestures, CHORD_PATTERN: ChordGestures}
        ),
        "knobs": {KNOB_PATTERN: KnobWiring if hardware else KnobGestures},
        "pedals": {PEDAL_PATTERN: PedalWiring if hardware else PedalGestures},
    }
    refs, defs = msgspec.json.schema_components(
        [kind for section in kinds.values() for kind in section.values()], ref_template="#/$defs/{name}"
    )
    by_kind = dict(zip([kind for section in kinds.values() for kind in section.values()], refs))

    if not hardware:
        settings = defs["ActionSettings"]
        settings["dependentRequired"] = {"to": ["channel"], "channel": ["cc"]}
        if file == DEVICE_FILE:
            del settings["properties"]["snapshot"]
            settings["required"] = ["cc"]
        else:
            settings["oneOf"] = [{"required": ["snapshot"]}, {"required": ["cc"]}]
            del defs["PedalGestures"]["properties"]["enabled"]

    properties: dict[str, Any] = {}
    if hardware:
        (properties["midi_channel"],), _ = msgspec.json.schema_components([Channel])
    for name, section in kinds.items():
        properties[name] = {
            "type": "object",
            "patternProperties": {
                pattern: {"anyOf": [by_kind[kind], {"type": "null"}]} for pattern, kind in section.items()
            },
            "additionalProperties": False,
        }
    return {
        "$schema": _DIALECT,
        "title": f"pi-Stomp {file}",
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
        "$defs": defs,
    }

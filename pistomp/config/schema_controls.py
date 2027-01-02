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

"""The `controls` section of device.yml and pedalboard.yml.

An entry that this release does not know is skipped with a warning, and the
layer below shows through. The unit is one gesture: an action with a setting
that we do not know is skipped whole, because half of it could do harm.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal

import msgspec
from msgspec import UNSET, Meta, Struct, UnsetType, convert
from msgspec.structs import fields

DEVICE_FILE = "device.yml"
PEDALBOARD_FILE = "pedalboard.yml"

_DIALECT = "https://json-schema.org/draft/2020-12/schema"

SWITCHES = "ABCDEFGH"
SWITCH_PATTERN = f"^[{SWITCHES}]$"
# Two or more letters in ascending order, no repeats.
CHORD_PATTERN = r"^(?=.*\+)(?!.*\+$)" + "".join(rf"({s}(\+|$))?" for s in SWITCHES) + "$"
KNOB_PATTERN = "^tweak[1-3]$"
PEDAL_PATTERN = "^exp[12]$"

Cc = Annotated[int, Meta(ge=0, le=127, description="MIDI CC to send. MOD-UI can learn it")]
Channel = Annotated[int, Meta(ge=1, le=16, description="MIDI channel, 1-16. Required with `to`")]
Gear = Annotated[str, Meta(description="Send to this MIDI device, by its name in `aconnect -l`")]


class SendCc(Struct, frozen=True, forbid_unknown_fields=True):
    """Send a MIDI CC."""

    cc: Cc
    channel: Channel | UnsetType = UNSET
    to: Gear | UnsetType = UNSET

    def __post_init__(self) -> None:
        if self.to is not UNSET and self.channel is UNSET:
            raise ValueError("to needs channel")


class SnapshotOrCc(Struct, frozen=True, forbid_unknown_fields=True):
    """Load a snapshot by name, or send a MIDI CC."""

    snapshot: Annotated[str, Meta(description="Name of the snapshot to load")] | UnsetType = UNSET
    cc: Cc | UnsetType = UNSET
    channel: Channel | UnsetType = UNSET
    to: Gear | UnsetType = UNSET

    def __post_init__(self) -> None:
        if (self.snapshot is UNSET) == (self.cc is UNSET):
            raise ValueError("needs exactly one of snapshot and cc")
        if self.cc is UNSET and (self.channel is not UNSET or self.to is not UNSET):
            raise ValueError("channel and to need cc")
        if self.to is not UNSET and self.channel is UNSET:
            raise ValueError("to needs channel")


HoldWord = Literal[
    "none",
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
    Literal["none", "previous_snapshot", "next_snapshot"] | SnapshotOrCc, Meta(description="Pressed and released")
]
Hold = Annotated[HoldWord | SnapshotOrCc, Meta(description="Held down")]
Turn = Annotated[Literal["none", "volume"] | SendCc, Meta(description="Turned")]
Sweep = Annotated[Literal["none"] | SendCc, Meta(description="Moved")]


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


@dataclass(frozen=True)
class Controls:
    """What one file sets."""

    switches: dict[str, SwitchGestures] = field(default_factory=dict)
    chords: dict[str, ChordGestures] = field(default_factory=dict)
    knobs: dict[str, KnobGestures] = field(default_factory=dict)
    pedals: dict[str, PedalGestures] = field(default_factory=dict)


Scope = Literal["device", "pedalboard"]
Gestures = SwitchGestures | ChordGestures | KnobGestures | PedalGestures

_KINDS: dict[str, type[Gestures]] = {
    SWITCH_PATTERN: SwitchGestures,
    CHORD_PATTERN: ChordGestures,
    KNOB_PATTERN: KnobGestures,
    PEDAL_PATTERN: PedalGestures,
}


def _refusal(scope: Scope, key: str, value: object) -> str | None:
    """Why a valid setting does not belong in this file."""
    if scope == "device" and isinstance(value, SnapshotOrCc) and value.snapshot is not UNSET:
        return "only a pedalboard can name a snapshot"
    if scope == "pedalboard" and key == "enabled":
        return f"belongs in {DEVICE_FILE}"
    return None


def _entry(body: Any, kind: type[Gestures], scope: Scope, where: str) -> Gestures | None:
    """One control, with the keys that this release understands."""
    if body is None:
        return None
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


def parse_controls(raw: Any, scope: Scope, source: str | Path) -> Controls:
    """Read the section, one entry at a time."""
    controls = Controls()
    if raw is None:
        return controls
    if not isinstance(raw, dict):
        logging.warning("config: %s: ignoring controls, expected a mapping", source)
        return controls
    for name, body in raw.items():
        kind = next((k for p, k in _KINDS.items() if isinstance(name, str) and re.match(p, name)), None)
        if kind is None:
            logging.warning("config: %s: ignoring unknown control %r", source, name)
            continue
        match _entry(body, kind, scope, f"{source}: {name}"):
            case SwitchGestures() as switch:
                controls.switches[name] = switch
            case ChordGestures() as chord:
                controls.chords[name] = chord
            case KnobGestures() as knob:
                controls.knobs[name] = knob
            case PedalGestures() as pedal:
                controls.pedals[name] = pedal
    return controls


def json_schema(scope: Scope) -> dict[str, Any]:
    """The JSON Schema of the file, for editors. Stricter than the reader, so
    that an editor marks a typo."""
    refs, defs = msgspec.json.schema_components(list(_KINDS.values()), ref_template="#/$defs/{name}")
    defs["SendCc"]["dependentRequired"] = {"to": ["channel"]}
    settings = defs["SnapshotOrCc"]
    settings["dependentRequired"] = {"to": ["channel"], "channel": ["cc"]}
    if scope == "device":
        del settings["properties"]["snapshot"]
        settings["required"] = ["cc"]
    else:
        settings["oneOf"] = [{"required": ["snapshot"]}, {"required": ["cc"]}]
        del defs["PedalGestures"]["properties"]["enabled"]
    return {
        "$schema": _DIALECT,
        "title": f"pi-Stomp {DEVICE_FILE if scope == 'device' else PEDALBOARD_FILE}",
        "type": "object",
        "properties": {
            "controls": {
                "type": "object",
                "patternProperties": {p: {"anyOf": [ref, {"type": "null"}]} for p, ref in zip(_KINDS, refs)},
                "additionalProperties": False,
            }
        },
        "additionalProperties": False,
        "$defs": defs,
    }

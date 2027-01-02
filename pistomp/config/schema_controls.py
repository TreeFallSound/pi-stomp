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
PEDAL_PATTERN = "^exp1$"

Cc = Annotated[int, Meta(ge=0, le=127, description="MIDI CC to send. MOD-UI can learn it")]
Channel = Annotated[int, Meta(ge=1, le=16, description="MIDI channel, 1-16. Required with `device`")]
Device = Annotated[str, Meta(description="Send to this MIDI device, by its name in `aconnect -l`")]


class SendCc(Struct, frozen=True, forbid_unknown_fields=True):
    """Send a MIDI CC."""

    cc: Cc
    channel: Channel | UnsetType = UNSET
    device: Device | UnsetType = UNSET

    def __post_init__(self) -> None:
        if self.device is not UNSET and self.channel is UNSET:
            raise ValueError("device needs channel")


class SnapshotOrCc(Struct, frozen=True, forbid_unknown_fields=True):
    """Load a snapshot by name, or send a MIDI CC."""

    snapshot: Annotated[str, Meta(description="Name of the snapshot to load")] | UnsetType = UNSET
    cc: Cc | UnsetType = UNSET
    channel: Channel | UnsetType = UNSET
    device: Device | UnsetType = UNSET

    def __post_init__(self) -> None:
        if (self.snapshot is UNSET) == (self.cc is UNSET):
            raise ValueError("needs exactly one of snapshot and cc")
        if self.cc is UNSET and (self.channel is not UNSET or self.device is not UNSET):
            raise ValueError("channel and device need cc")
        if self.device is not UNSET and self.channel is UNSET:
            raise ValueError("device needs channel")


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
Move = Annotated[Literal["none"] | SendCc, Meta(description="Moved")]


class SwitchGestures(Struct, frozen=True, forbid_unknown_fields=True):
    press: Press | UnsetType = UNSET
    hold: Hold | UnsetType = UNSET


class ChordGestures(Struct, frozen=True, forbid_unknown_fields=True):
    hold: Hold | UnsetType = UNSET


class KnobGestures(Struct, frozen=True, forbid_unknown_fields=True):
    turn: Turn | UnsetType = UNSET
    hold: Hold | UnsetType = UNSET


class PedalGestures(Struct, frozen=True, forbid_unknown_fields=True):
    """In device.yml, a CC says that the pedal is fitted and `none` that it is not."""

    move: Move | UnsetType = UNSET


@dataclass(frozen=True)
class Controls:
    """Keyed by the names in the file: "A", "A+B", "tweak1", "exp1"."""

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


def _refusal(scope: Scope, value: object) -> str | None:
    if scope == "device" and isinstance(value, SnapshotOrCc) and value.snapshot is not UNSET:
        return "only a pedalboard can name a snapshot"
    return None


def _kind(control: object) -> type[Gestures] | None:
    return next((k for p, k in _KINDS.items() if isinstance(control, str) and re.match(p, control)), None)


def check_action(control: str, gesture: str, raw: Any, scope: Scope) -> None:
    """Raises ValueError unless a file can hold `raw` there."""
    kind = _kind(control)
    known = {f.name: f.type for f in fields(kind)} if kind is not None else {}
    if gesture not in known:
        raise ValueError(f"{control} has no {gesture}")
    refusal = _refusal(scope, convert(raw, known[gesture]))
    if refusal is not None:
        raise ValueError(refusal)


def _entry(body: Any, kind: type[Gestures], scope: Scope, where: str) -> Gestures | None:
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
        refusal = _refusal(scope, value)
        if refusal is not None:
            logging.warning("config: ignoring %s.%s: %s", where, key, refusal)
            continue
        found[key] = value
    return kind(**found)


def parse_controls(raw: Any, scope: Scope, source: str | Path) -> Controls:
    """Skips, with a warning, each gesture that it cannot read. Never raises."""
    controls = Controls()
    if raw is None:
        return controls
    if not isinstance(raw, dict):
        logging.warning("config: %s: ignoring controls, expected a mapping", source)
        return controls
    for name, body in raw.items():
        kind = _kind(name)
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
    """For editors. Rejects what parse_controls only skips."""
    refs, defs = msgspec.json.schema_components(list(_KINDS.values()), ref_template="#/$defs/{name}")
    defs["SendCc"]["dependentRequired"] = {"device": ["channel"]}
    settings = defs["SnapshotOrCc"]
    settings["dependentRequired"] = {"device": ["channel"], "channel": ["cc"]}
    if scope == "device":
        del settings["properties"]["snapshot"]
        settings["required"] = ["cc"]
    else:
        settings["oneOf"] = [{"required": ["snapshot"]}, {"required": ["cc"]}]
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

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

from collections.abc import Sequence
from itertools import combinations
from typing import Literal, get_args

import msgspec
from msgspec import UNSET, Struct

from pistomp.config import Layers
from pistomp.config.adapt_controls import CALLBACKS, EXP1_ADC, KNOB_IDS, PEDAL_IDS, STEPS, switch_ids
from pistomp.config.edit_controls import Action
from pistomp.config.model import (
    MINUS,
    AnalogBinding,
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
    SnapshotName,
)
from pistomp.config.schema_controls import SWITCHES, Controls, HoldWord, Scope

Source = Literal["standard", "device", "pedalboard"]
ChoiceList = Literal["press", "hold", "turn", "turn_pot", "move", "fitted"]

LABELS = {
    "none": "Nothing",
    "previous_snapshot": f"Snapshot {MINUS}",
    "next_snapshot": "Snapshot +",
    "previous_pedalboard": f"Pedalboard {MINUS}",
    "next_pedalboard": "Pedalboard +",
    "tuner": "Tuner",
    "tap_tempo": "Tap tempo",
    "metronome": "Metronome",
    "bypass": "Bypass",
    "volume": "Output volume",
}
_WORDS: dict[ChoiceList, tuple[str, ...]] = {
    "press": ("none", "previous_snapshot", "next_snapshot"),
    "hold": get_args(HoldWord),
    "turn": ("none", "volume"),
    "turn_pot": ("none",),
    "move": ("none",),
    "fitted": (),  # depends on the hardware, see describe()
}

# By hardware version: the CC of a control whose default_config.yml entry has none.
_USUAL_CC = {(3, "tweak3"): 72, (3, "exp1"): 75, (2, "exp1"): 77}

# With more footswitches than this there are too many chords to list them all.
_ALL_CHORDS_UP_TO = 4

_WORD_BY_CALLBACK = {callback: word for word, callback in CALLBACKS.items()}
_WORD_BY_STEP = {step: word for word, step in STEPS.items()}


class Choice(Struct, frozen=True):
    value: Action
    label: str


class Link(Struct, frozen=True):
    """What MOD-UI can learn. Channels count from 1."""

    channel: int
    cc: int


class Setting(Struct, frozen=True):
    """`value` is None for something that only the old files can say."""

    value: Action | None
    label: str
    source: Source
    link: Link | None


class Gesture(Struct, frozen=True):
    id: str
    label: str
    choices: ChoiceList
    setting: Setting
    inherited: Setting  # what a reset would show
    is_set: bool  # in the file being edited
    usual: Action | None  # the CC that is this control's own


class Control(Struct, frozen=True):
    id: str
    label: str
    gestures: tuple[Gesture, ...]


class Section(Struct, frozen=True):
    title: str
    controls: tuple[Control, ...]
    addable: tuple[str, ...] = ()


class Model(Struct, frozen=True):
    sections: tuple[Section, ...]
    choices: dict[ChoiceList, tuple[Choice, ...]]


def count(controls: Controls) -> int:
    """How many gestures a file sets."""
    groups = (controls.switches, controls.chords, controls.knobs, controls.pedals)
    return sum(v is not UNSET for group in groups for g in group.values() for v in msgspec.structs.astuple(g))


def _cc(cc: int | None, channel: int, port: str | None, config: PedalboardConfig) -> Action:
    if cc is None:
        return "none"
    action: dict[str, str | int] = {"cc": cc}
    if port is not None or channel != config.midi_channel:
        action["channel"] = channel + 1
    if port is not None:
        action["device"] = port
    return action


def _snapshot(preset: PresetAction, names: Sequence[str]) -> tuple[Action | None, str]:
    match preset:
        case PresetStep():
            return _WORD_BY_STEP[preset], LABELS[_WORD_BY_STEP[preset]]
        case SnapshotName(name):
            pass
        case index if index < len(names):
            name = names[index]
        case _:
            return None, LongpressPreset(preset).label()
    return {"snapshot": name}, f"Snapshot: {name}"


def _labelled(action: Action) -> tuple[Action, str]:
    if isinstance(action, str):
        return action, LABELS[action]
    if "device" in action:
        return action, f"{action['device']}: CC {action['cc']}, channel {action['channel']}"
    if "channel" in action:
        return action, f"CC {action['cc']}, channel {action['channel']}"
    return action, f"CC {action['cc']}"


def _hold(
    spec: LongpressSpec | str | None, channel: int, config: PedalboardConfig, names: Sequence[str]
) -> tuple[Action | None, str]:
    match spec:
        case None | ():
            return _labelled("none")
        case str(callback) | (str(callback),):
            word = _WORD_BY_CALLBACK.get(callback)
            return (None, callback) if word is None else _labelled(word)
        case tuple():
            return None, ", ".join(LABELS.get(_WORD_BY_CALLBACK.get(c, ""), c) for c in spec)
        case LongpressMidiCC(cc, midi_channel, port):
            return _labelled(_cc(cc, channel if midi_channel is None else midi_channel, port, config))
        case LongpressPreset(preset):
            return _snapshot(preset, names)
        case LongpressBoard(direction):
            return _labelled("next_pedalboard" if direction == PresetStep.UP else "previous_pedalboard")


def _knob(config: PedalboardConfig, name: str) -> EncoderBinding | AnalogBinding | None:
    control_id = KNOB_IDS[name]
    pots = (a for a in config.analog_controls if a.type is ControlType.KNOB and a.id == control_id)
    return config.encoder(control_id) or next(pots, None)


def _pedal(config: PedalboardConfig, name: str) -> AnalogBinding | None:
    pedals = (a for a in config.analog_controls if a.type is ControlType.EXPRESSION and a.id == PEDAL_IDS[name])
    return next(pedals, None)


def _switch(config: PedalboardConfig, name: str) -> FootswitchBinding | None:
    return config.footswitch(SWITCHES.index(name))


def _read(config: PedalboardConfig, control: str, gesture: str, names: Sequence[str]) -> tuple[Action | None, str]:
    """What a control does, in the words of the new files."""
    if "+" in control:
        switches = switch_ids(control)
        chord = next((c for c in config.chords if c.switches == switches), None)
        return _hold(chord.action if chord is not None else None, config.midi_channel, config, names)

    if control in PEDAL_IDS:
        pedal = _pedal(config, control)
        if pedal is None or pedal.disable:
            return _labelled("none")
        return _labelled(_cc(pedal.midi_CC, pedal.midi_channel, pedal.midi_port, config))

    binding = _knob(config, control) if control in KNOB_IDS else _switch(config, control)
    if binding is None:
        return _labelled("none")
    if gesture == "hold":
        if isinstance(binding, AnalogBinding):
            return _labelled("none")
        if isinstance(binding, FootswitchBinding) and binding.uses_relay:
            return _labelled("bypass")
        return _hold(binding.longpress, binding.midi_channel, config, names)
    if isinstance(binding, FootswitchBinding) and binding.preset is not None:
        return _snapshot(binding.preset, names)
    if isinstance(binding, EncoderBinding) and binding.type is ControlType.VOLUME:
        return _labelled("volume")
    return _labelled(_cc(binding.midi_CC, binding.midi_channel, binding.midi_port, config))


def _sets(controls: Controls, control: str, gesture: str) -> bool:
    for group in (controls.switches, controls.chords, controls.knobs, controls.pedals):
        if control in group:
            return msgspec.structs.asdict(group[control]).get(gesture, UNSET) is not UNSET
    return False


class _Describer:
    def __init__(self, layers: Layers, scope: Scope, names: Sequence[str]) -> None:
        self._layers = layers
        self._scope: Scope = scope
        self._names = names

    def _setting(self, config: PedalboardConfig, source: Source, control: str, gesture: str) -> Setting:
        value, label = _read(config, control, gesture, self._names)
        link = None
        if isinstance(value, dict) and "cc" in value and "device" not in value:
            link = Link(channel=int(value.get("channel", config.midi_channel + 1)), cc=int(value["cc"]))
        return Setting(value, label, source, link)

    def _gesture(self, control: str, gesture: str, label: str, choices: ChoiceList) -> Gesture:
        layers = self._layers
        standard = self._setting(layers.standard, "standard", control, gesture)
        device = standard
        if _sets(layers.device_controls, control, gesture):
            device = self._setting(layers.device, "device", control, gesture)
        if self._scope == "device":
            is_set = _sets(layers.device_controls, control, gesture)
            setting, inherited = device, standard
        else:
            inherited = self._setting(layers.board, "pedalboard", control, gesture)
            if (inherited.value, inherited.label) == (device.value, device.label):
                inherited = device  # the board's config.yml left it alone
            is_set = _sets(layers.board_controls, control, gesture)
            setting = self._setting(layers.resolved, "pedalboard", control, gesture) if is_set else inherited

        usual: Action | None = None
        if standard.link is not None:
            usual = standard.value
        elif gesture != "hold":
            cc = _USUAL_CC.get((int(layers.standard.version), control))
            usual = None if cc is None else {"cc": cc}
        return Gesture(gesture, label, choices, setting, inherited, is_set, usual)

    def _fitted(self) -> Gesture:
        """For the whole pedal, a CC says only that the expression pedal is there."""
        gesture = self._gesture("exp1", "move", "Move", "fitted")

        def on_off(setting: Setting) -> Setting:
            if setting.value == "none":
                return msgspec.structs.replace(setting, label="Off")
            return msgspec.structs.replace(
                setting, label="On" if setting.value == gesture.usual else f"On, {setting.label}"
            )

        return msgspec.structs.replace(
            gesture, setting=on_off(gesture.setting), inherited=on_off(gesture.inherited), usual=None
        )

    def fitted_choices(self) -> tuple[Choice, ...]:
        usual = self._gesture("exp1", "move", "Move", "fitted").usual
        return () if usual is None else (Choice(usual, "On"), Choice("none", "Off"))

    def switches(self) -> tuple[str, ...]:
        fitted = {b.id for b in self._layers.resolved.footswitches if not b.disable}
        return tuple(letter for i, letter in enumerate(SWITCHES) if i in fitted)

    def footswitches(self) -> Section:
        return Section(
            "Footswitches",
            tuple(
                Control(s, s, (self._gesture(s, "press", "Press", "press"), self._gesture(s, "hold", "Hold", "hold")))
                for s in self.switches()
            ),
        )

    def knobs(self) -> Section:
        controls: list[Control] = []
        for name, number in KNOB_IDS.items():
            binding = _knob(self._layers.resolved, name)
            if binding is None or binding.disable:
                continue
            if isinstance(binding, EncoderBinding):
                gestures = (self._gesture(name, "turn", "Turn", "turn"), self._gesture(name, "hold", "Hold", "hold"))
            else:
                gestures = (self._gesture(name, "turn", "Turn", "turn_pot"),)
            controls.append(Control(name, f"Tweak {number}", gestures))
        return Section("Knobs", tuple(controls))

    def pedals(self) -> Section:
        fitted = _pedal(self._layers.device, "exp1")
        if self._scope == "pedalboard":
            shown = fitted is not None and not fitted.disable
        else:
            shown = fitted is not None or int(self._layers.standard.version) in EXP1_ADC
        move = self._fitted() if self._scope == "device" else self._gesture("exp1", "move", "Move", "move")
        return Section("Pedal", (Control("exp1", "Expression", (move,)),) if shown else ())

    def chords(self) -> tuple[Section, Section]:
        switches = self.switches()
        adjacent = {"+".join(pair) for pair in zip(switches, switches[1:])}
        sizes = range(2, len(switches) + 1)
        others = ["+".join(c) for size in sizes for c in combinations(switches, size) if "+".join(c) not in adjacent]
        controls = {name: Control(name, name, (self._gesture(name, "hold", "Hold", "hold"),)) for name in others}
        addable: tuple[str, ...] = ()
        if len(switches) > _ALL_CHORDS_UP_TO:
            addable = tuple(
                name
                for name, c in controls.items()
                if not c.gestures[0].is_set and c.gestures[0].setting.value == "none"
            )
        return (
            Section(
                "Footswitch Chords",
                tuple(Control(n, n, (self._gesture(n, "hold", "Hold", "hold"),)) for n in sorted(adjacent)),
            ),
            Section("Extended Footswitch Chords", tuple(c for n, c in controls.items() if n not in addable), addable),
        )


def describe(layers: Layers, scope: Scope, snapshots: Sequence[str]) -> Model:
    """Everything an editor draws. `snapshots` are the board's names, by position."""
    describer = _Describer(layers, scope, snapshots)
    sections = (describer.footswitches(), describer.knobs(), describer.pedals(), *describer.chords())
    choices: dict[ChoiceList, tuple[Choice, ...]] = {
        kind: tuple(Choice(word, LABELS[word]) for word in words) for kind, words in _WORDS.items()
    }
    choices["fitted"] = describer.fitted_choices()
    if scope == "pedalboard":
        named = tuple(Choice({"snapshot": name}, f"Snapshot: {name}") for name in snapshots)
        choices["press"] += named
        choices["hold"] += named
    return Model(tuple(s for s in sections if s.controls or s.addable), choices)

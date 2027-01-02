"""device.yml, pedalboard.yml and hardware.yml: reading, layering, and agreement
with the files they replace."""

import itertools
import json
from dataclasses import replace

import msgspec
import pytest
from jsonschema import Draft202012Validator

from pistomp.config import STANDARD_DIR, load_cfg_from_file, parse, resolve
from pistomp.config.model import (
    ChordBinding,
    LongpressMidiCC,
    LongpressPreset,
    PedalboardConfig,
    PresetStep,
    SnapshotName,
)
from pistomp.config.schema_controls import DEVICE_FILE, HARDWARE_FILE, PEDALBOARD_FILE, json_schema
from pistomp.controller import ControlType
from tools.config_schemas import rendered

V3 = "default_config_pistomptre.yml"
V2 = "default_config_3fs_2knob_exp.yml"

NO_PEDAL = "pedals: {exp1: {enabled: false}}"


def _template(name: str):
    return load_cfg_from_file(f"setup/config_templates/{name}")


@pytest.fixture
def load(tmp_path):
    """Resolve a template with the given files present."""

    def _load(template: str = V3, **files: str) -> PedalboardConfig:
        for name, text in files.items():
            (tmp_path / f"{name}.yml").write_text(text)
        return resolve(_template(template), tmp_path, tmp_path)

    return _load


def _switch(config: PedalboardConfig, letter: str):
    binding = config.footswitch("ABCDEFGH".index(letter))
    assert binding is not None
    return binding


def _chords(config: PedalboardConfig) -> dict:
    return {c.switches: c.action for c in config.chords}


# --- agreement with the old files


@pytest.mark.parametrize(
    "template,files",
    [
        ("default_config.yml", {"device": ""}),
        (V3, {"device": ""}),
        (V2, {"device": ""}),
        ("default_config_3fs_2knob.yml", {"device": NO_PEDAL}),
        ("default_config_pistompcore.yml", {"hardware": "{knobs: {tweak1: , tweak2: }, pedals: {exp1: }}"}),
    ],
)
def test_shipped_template_means_the_same_in_both_formats(load, template, files):
    old = load(template)
    new = load(template, **files)
    in_use = tuple(a for a in new.analog_controls if not a.disable)
    assert replace(new, analog_controls=in_use) == old


@pytest.mark.parametrize(
    "board",
    [
        {"footswitches": [{"id": 2, "longpress": "toggle_bypass", "color": "red"}]},
        {"footswitches": [{"id": 0, "preset": 2}, {"id": 1, "midi_CC": 9}]},
        {"footswitches": [{"id": 3, "bypass": "LEFT", "longpress": {"midi_CC": 64}}]},
        {"midi": {"channel": 3}, "encoders": [{"id": 1, "longpress": None}, {"id": 2, "type": "VOLUME"}]},
        {"footswitches": [{"id": 0, "midi_CC": 5, "midi_port": "C4", "midi_channel": 2}], "midi": {"channel": 3}},
    ],
)
def test_old_board_file_means_the_same_over_a_device_file(load, board):
    text = json.dumps({"hardware": board, "blend_snapshots": [{"name": "Blend", "input_id": 0, "stops": [0, 1]}]})
    old = load(config=text)
    new = load(config=text, device="")
    external = replace(new, external_midi=old.external_midi)
    assert replace(external, analog_controls=()) == old


# --- chords in the old format (issue #230)


@pytest.mark.parametrize(
    "board,chords,hold",
    [
        ([(2, "toggle_bypass")], {(0, 1): "previous_pedalboard", (2, 3): "next_pedalboard"}, ("toggle_bypass",)),
        ([(2, None)], {(0, 1): "previous_pedalboard", (2, 3): "next_pedalboard"}, None),
        # Naming what A already does alone must not pair C with A.
        ([(2, "previous_snapshot")], {(0, 1): "previous_pedalboard", (2, 3): "next_pedalboard"}, ("previous_snapshot",)),
        # Both members changed, neither lists the chord: it is gone.
        ([(2, "toggle_bypass"), (3, "next_snapshot")], {(0, 1): "previous_pedalboard"}, ("toggle_bypass",)),
        # Restating the chord on one member does not make it a solo action.
        ([(2, ["next_pedalboard"])], {(0, 1): "previous_pedalboard", (2, 3): "next_pedalboard"}, None),
        (
            [(1, "toggle_bypass"), (2, "toggle_bypass")],
            {(0, 1): "previous_pedalboard", (1, 2): "toggle_bypass", (2, 3): "next_pedalboard"},
            None,
        ),
        (
            [(1, ["next_pedalboard"]), (2, ["next_pedalboard"]), (3, ["next_pedalboard"])],
            {(0, 1): "previous_pedalboard", (1, 2, 3): "next_pedalboard"},
            None,
        ),
    ],
)
def test_old_board_file_and_chords(load, board, chords, hold):
    entries = [{"id": i, "longpress": v} for i, v in board]
    config = load(config=json.dumps({"hardware": {"footswitches": entries}}))
    assert _chords(config) == chords
    assert _switch(config, "C").longpress == hold


# --- layers


def test_a_file_changes_only_the_gesture_it_names(load):
    before = load(device="")
    config = load(device="", pedalboard="footswitches: {C: {hold: bypass}}")
    assert _switch(config, "C") == replace(_switch(before, "C"), longpress=("toggle_bypass",))
    assert replace(config, footswitches=before.footswitches) == before


def test_pedalboard_wins_over_device(load):
    config = load(
        device="footswitches: {A: {hold: tuner}, B: {hold: tuner}, C+D: {hold: metronome}}",
        pedalboard="footswitches: {A: {hold: nothing}, C+D: {hold: bypass}}",
    )
    assert _switch(config, "A").longpress is None
    assert _switch(config, "B").longpress == ("toggle_tuner_enable",)
    assert _chords(config) == {(0, 1): "previous_pedalboard", (2, 3): "toggle_bypass"}


def test_pedalboard_file_works_over_default_config(load):
    config = load(pedalboard="footswitches: {A+B: {hold: nothing}, B: {press: next_snapshot}}")
    assert _chords(config) == {(2, 3): "next_pedalboard"}
    assert _switch(config, "B").preset is PresetStep.UP


def test_pedalboard_file_replaces_the_controls_of_config_yml_but_not_its_blends(load):
    config = load(
        config=json.dumps(
            {
                "hardware": {"footswitches": [{"id": 0, "longpress": "toggle_bypass"}]},
                "blend_snapshots": [{"name": "Blend", "input_id": 0, "stops": [0, 1]}],
            }
        ),
        pedalboard="footswitches: {B: {hold: tuner}}",
    )
    assert _switch(config, "A").longpress == ("previous_snapshot",)
    assert len(config.blend_snapshots) == 1


def test_parameter_goes_back_to_the_wired_cc(load):
    config = load(
        hardware="footswitches: {A: {cc: 20}}",
        device="{footswitches: {A: {press: {cc: 9, channel: 2, to: C4}}}, knobs: {tweak3: {turn: parameter}}}",
        pedalboard="footswitches: {A: {press: parameter}}",
    )
    a = _switch(config, "A")
    assert (a.midi_CC, a.midi_channel, a.midi_port) == (20, 13, None)
    tweak3 = config.encoder(3)
    assert tweak3 is not None
    assert (tweak3.type, tweak3.midi_CC) == (ControlType.KNOB, 72)


def test_volume_knob_gets_the_standard_cc_over_default_config(load):
    tweak3 = load(pedalboard="knobs: {tweak3: {turn: parameter}}").encoder(3)
    assert tweak3 is not None
    assert (tweak3.type, tweak3.midi_CC) == (ControlType.KNOB, 72)


def test_volume_knob_gets_no_cc_that_another_control_sends(tmp_path):
    (tmp_path / "pedalboard.yml").write_text("knobs: {tweak3: {turn: parameter}}")
    default = parse(
        {"hardware": {"version": 3.0, "encoders": [{"id": 1, "midi_CC": 72}, {"id": 3, "type": "VOLUME"}]}}, "<test>"
    )
    tweak3 = resolve(default, tmp_path, tmp_path).encoder(3)
    assert tweak3 is not None and tweak3.midi_CC is None


def test_hardware_file_adds_and_removes_controls(load):
    config = load(V2, hardware="{footswitches: {D: {debounce_input: 3, cc: 64}}, knobs: {tweak2: }}")
    assert [f.id for f in config.footswitches] == [0, 1, 2, 3]
    assert _switch(config, "D").longpress is None
    assert [a.id for a in config.analog_controls] == [0, 1]


def test_second_expression_pedal(load):
    config = load(
        hardware="{footswitches: {D: }, pedals: {exp2: {adc_input: 3, cc: 76}}}",
        device="pedals: {exp1: {enabled: true}}",
    )
    pedals = [a for a in config.analog_controls if not a.disable]
    assert [(p.adc_input, p.midi_CC, p.type) for p in pedals] == [
        (5, 75, ControlType.EXPRESSION),
        (3, 76, ControlType.EXPRESSION),
    ]


# --- actions


def test_actions_with_settings(load):
    config = load(
        pedalboard="""
footswitches:
  A: {press: {snapshot: Lead}, hold: {snapshot: "12"}}
  B: {hold: {cc: 64}}
  A+B: {hold: {cc: 104, channel: 3, to: C4}}
knobs:
  tweak1: {turn: {cc: 5, channel: 1, to: C4}, hold: {snapshot: Lead}}
"""
    )
    assert _switch(config, "A").preset == SnapshotName("Lead")
    assert _switch(config, "A").longpress == LongpressPreset(SnapshotName("12"))
    assert _switch(config, "B").longpress == LongpressMidiCC(64, midi_channel=13)
    assert ChordBinding((0, 1), LongpressMidiCC(104, midi_channel=2, midi_port="C4")) in config.chords
    knob = config.encoder(1)
    assert knob is not None
    assert (knob.midi_CC, knob.midi_channel, knob.midi_port) == (5, 0, "C4")
    assert knob.longpress == LongpressPreset(SnapshotName("Lead"))


def test_choosing_gear_turns_external_midi_on_without_its_messages(tmp_path):
    default = parse({"hardware": {"footswitches": [{"id": 0}], "external_midi": {"messages": {"C4": [[192, 1]]}}}}, "")
    (tmp_path / "pedalboard.yml").write_text("footswitches: {A: {press: {cc: 1, channel: 1, to: C4}}}")
    external = resolve(default, tmp_path, tmp_path).external_midi
    assert external.get("enabled") is True
    assert external.get("messages") == {}


def test_tap_tempo_moves_to_the_footswitch_that_turns_it_on(load):
    def tappers(config: PedalboardConfig) -> list[int]:
        return [f.id for f in config.footswitches if f.tap_tempo is not None]

    assert tappers(load(device="")) == [3]
    assert tappers(load(pedalboard="footswitches: {A: {hold: tap_tempo}, D: {hold: tuner}}")) == [0]
    assert tappers(load(pedalboard="{footswitches: {D: {hold: tuner}}, knobs: {tweak1: {hold: tap_tempo}}}")) == [3]


# --- tolerance


@pytest.mark.parametrize(
    "bad",
    [
        "C: {hold: recording}",
        "C: {hold: {cc: 200}}",
        "C: {hold: {cc: 5, to: C4}}",
        "C: {hold: {snapshot: Lead, cc: 5}}",
        "C: {hold: {snapshot: 12}}",
        "C: {hold: }",
        "C: {squeeze: tuner}",
        "C: tuner",
        "C: ",
        "B+A: {hold: tuner}",
        "A+B: {press: next_snapshot}",
        "Z: {hold: tuner}",
        "1: {hold: tuner}",
    ],
)
def test_a_bad_entry_leaves_the_rest_of_the_file_working(load, bad):
    before = load(device="")
    config = load(device="", pedalboard=f"{{footswitches: {{{bad}, D: {{hold: tuner}}}}, on_stage: 1}}")
    assert _switch(config, "D").longpress == ("toggle_tuner_enable",)
    assert _switch(config, "C") == _switch(before, "C")
    assert config.chords == before.chords


@pytest.mark.parametrize("text", ["", "[]", "footswitches: 3", "{unclosed", "footswitches: {A: [}"])
def test_a_broken_file_falls_back_to_the_layer_below(load, text):
    assert load(device="", pedalboard=text) == load(device="", pedalboard="")


def test_settings_in_the_wrong_file_are_ignored(load, caplog):
    config = load(
        device="footswitches: {A: {hold: {snapshot: Lead}}}",
        pedalboard="pedals: {exp1: {enabled: true}}",
    )
    assert _switch(config, "A").longpress == ("previous_snapshot",)
    assert [a.disable for a in config.analog_controls] == [True]
    assert "only a pedalboard can name a snapshot" in caplog.text
    assert "belongs in device.yml" in caplog.text


# --- schemas


@pytest.mark.parametrize("path,text", rendered().items(), ids=lambda v: getattr(v, "stem", ""))
def test_published_schema_is_current(path, text):
    """If this fails: uv run python -m tools.config_schemas"""
    Draft202012Validator.check_schema(json.loads(text))
    assert path.read_text() == text


@pytest.mark.parametrize("path", sorted(STANDARD_DIR.glob("*/*.yml")), ids=lambda p: f"{p.parent.name}-{p.stem}")
def test_standard_files_follow_the_schema(path, caplog):
    Draft202012Validator(json_schema(path.name)).validate(msgspec.yaml.decode(path.read_bytes()))


def _valid(file: str, text: str) -> bool:
    return Draft202012Validator(json_schema(file)).is_valid(msgspec.yaml.decode(text))


def test_schema_accepts_exactly_the_chords_in_letter_order():
    for size in range(2, 5):
        for letters in itertools.product("ABCD", repeat=size):
            ordered = all(a < b for a, b in itertools.pairwise(letters))
            assert _valid(PEDALBOARD_FILE, f"footswitches: {{{'+'.join(letters)}: {{hold: tuner}}}}") == ordered


@pytest.mark.parametrize(
    "file,text,valid",
    [
        (PEDALBOARD_FILE, "footswitches: {A: {hold: {snapshot: Lead}}}", True),
        (DEVICE_FILE, "footswitches: {A: {hold: {snapshot: Lead}}}", False),
        (DEVICE_FILE, "footswitches: {A: {hold: {cc: 5, channel: 1, to: C4}}}", True),
        (DEVICE_FILE, "footswitches: {A: {hold: {cc: 5, to: C4}}}", False),
        (PEDALBOARD_FILE, "footswitches: {A: {hold: {snapshot: Lead, cc: 5}}}", False),
        (PEDALBOARD_FILE, "footswitches: {A: {hold: recording}}", False),
        (DEVICE_FILE, "pedals: {exp1: {enabled: true}}", True),
        (PEDALBOARD_FILE, "pedals: {exp1: {enabled: true}}", False),
        (HARDWARE_FILE, "footswitches: {A+B: {cc: 5}}", False),
    ],
)
def test_schema_agrees_with_the_reader(file, text, valid):
    assert _valid(file, text) == valid

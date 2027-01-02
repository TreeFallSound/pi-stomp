import itertools
import json
from dataclasses import replace
from pathlib import Path

import msgspec
import pytest
from jsonschema import Draft202012Validator

from pistomp.config import load_cfg_from_file, parse, resolve
from pistomp.config.adapt_v1 import adapt
from pistomp.config.model import (
    ChordBinding,
    LongpressMidiCC,
    LongpressPreset,
    PedalboardConfig,
    SnapshotName,
)
from pistomp.config.schema_controls import Scope, json_schema
from pistomp.config.schema_v1 import ConfigDocument, merge
from pistomp.controller import ControlType
from tools.config_schemas import rendered

V3 = "default_config_pistomptre.yml"
V2 = "default_config_3fs_2knob_exp.yml"
V2_NO_PEDAL = "default_config_3fs_2knob.yml"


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


TEMPLATES = sorted(p.name for p in Path("setup/config_templates").glob("default_config*.yml"))


@pytest.mark.parametrize("template", TEMPLATES)
def test_nothing_changes_without_the_new_files(load, template):
    assert load(template) == adapt(merge(_template(template)))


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
@pytest.mark.parametrize("template", TEMPLATES)
def test_old_board_file_means_the_same_as_before(load, board, template):
    document = {"hardware": board, "blend_snapshots": [{"name": "Blend", "input_id": 0, "stops": [0, 1]}]}
    old = adapt(merge(_template(template), parse(document, "")))
    assert load(template, config=json.dumps(document)) == old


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


def _without_chords(*switches: dict) -> ConfigDocument:
    """A v3 default_config.yml; the 3.1.0 template listed one plain hold for each footswitch."""
    return parse({"hardware": {"version": 3.0, "footswitches": [{"id": i, **s} for i, s in enumerate(switches)]}}, "")


PLAIN = ({"longpress": "previous_snapshot"}, {"longpress": "next_snapshot"}, {}, {})


@pytest.mark.parametrize(
    "switches,device,chords",
    [
        (PLAIN, "", {(0, 1): "previous_pedalboard", (2, 3): "next_pedalboard"}),
        (PLAIN, "controls: {A+B: {hold: none}}", {(2, 3): "next_pedalboard"}),
        # A file with a chord of its own was written by someone who knew about them.
        (({"longpress": "toggle_bypass"}, {"longpress": "toggle_bypass"}, {}, {}), "", {(0, 1): "toggle_bypass"}),
        (PLAIN[:3], "", {(0, 1): "previous_pedalboard"}),
    ],
)
def test_standard_chords_reach_a_file_that_has_none(tmp_path, switches, device, chords):
    (tmp_path / "device.yml").write_text(device)
    assert _chords(resolve(_without_chords(*switches), None, tmp_path)) == chords


# --- layers


def test_a_file_changes_only_the_gesture_it_names(load):
    before = load()
    config = load(pedalboard="controls: {C: {hold: bypass}}")
    assert _switch(config, "C") == replace(_switch(before, "C"), longpress=("toggle_bypass",))
    assert replace(config, footswitches=before.footswitches) == before


def _old_hold(control_id: int, longpress: str | list[str]) -> str:
    return json.dumps({"hardware": {"footswitches": [{"id": control_id, "longpress": longpress}]}})


@pytest.mark.parametrize(
    "files,hold",
    [
        ({}, "previous_snapshot"),
        ({"device": "controls: {A: {hold: tuner}}"}, "toggle_tuner_enable"),
        ({"device": "controls: {A: {hold: tuner}}", "config": _old_hold(0, "toggle_bypass")}, "toggle_bypass"),
        # Restating the default is still this board's own choice.
        ({"device": "controls: {A: {hold: tuner}}", "config": _old_hold(0, "previous_snapshot")}, "previous_snapshot"),
        (
            {
                "device": "controls: {A: {hold: tuner}}",
                "config": _old_hold(0, "toggle_bypass"),
                "pedalboard": "controls: {A: {hold: metronome}}",
            },
            "toggle_metronome_enable",
        ),
    ],
)
def test_the_board_wins_over_the_device_and_new_over_old(load, files, hold):
    assert _switch(load(**files), "A").longpress == (hold,)


def test_none_turns_a_gesture_off_and_leaving_it_out_does_not(load):
    config = load(device="controls: {A: {hold: none}, A+B: {hold: none}, B: {}}")
    assert _switch(config, "A").longpress is None
    assert _switch(config, "B").longpress == ("next_snapshot",)
    assert _chords(config) == {(2, 3): "next_pedalboard"}

    config = load(device="controls: {A: {press: none}, tweak1: {turn: none}, tweak3: {turn: none}}")
    knobs = [(e.id, e.type, e.midi_CC) for e in config.encoders]
    assert (_switch(config, "A").midi_CC, _switch(config, "A").preset) == (None, None)
    assert knobs == [(1, ControlType.KNOB, None), (2, ControlType.KNOB, 71), (3, ControlType.KNOB, None)]


def test_old_board_file_sets_a_press_whole(load):
    """A CC from the board must not join the snapshot step of the device."""
    config = load(
        device="controls: {A: {press: next_snapshot}}",
        config='{"hardware": {"footswitches": [{"id": 0, "midi_CC": 9}]}}',
    )
    assert (_switch(config, "A").midi_CC, _switch(config, "A").preset) == (9, None)


def test_old_board_file_cannot_turn_a_chord_name_into_a_hold(load):
    config = load(
        device="controls: {A+B: {hold: none}}", config=_old_hold(0, ["previous_snapshot", "previous_pedalboard"])
    )
    assert _switch(config, "A").longpress == ("previous_snapshot",)
    assert _chords(config) == {(2, 3): "next_pedalboard"}


def test_old_board_file_keeps_its_blends_and_other_controls(load):
    config = load(
        config=json.dumps(
            {
                "hardware": {"footswitches": [{"id": 0, "longpress": "toggle_bypass"}]},
                "blend_snapshots": [{"name": "Blend", "input_id": 0, "stops": [0, 1]}],
            }
        ),
        pedalboard="controls: {B: {hold: tuner}}",
    )
    assert _switch(config, "A").longpress == ("toggle_bypass",)
    assert _switch(config, "B").longpress == ("toggle_tuner_enable",)
    assert len(config.blend_snapshots) == 1


def test_a_board_gives_a_control_its_cc_back(load):
    config = load(
        device="controls: {A: {press: next_snapshot}}",
        config='{"hardware": {"midi": {"channel": 3}}}',
        pedalboard="controls: {A: {press: {cc: 60}}, tweak3: {turn: {cc: 72}}}",
    )
    a, tweak3 = _switch(config, "A"), config.encoder(3)
    assert (a.midi_CC, a.midi_channel, a.midi_port, a.preset) == (60, 2, None, None)
    assert tweak3 is not None
    assert (tweak3.type, tweak3.midi_CC, tweak3.midi_channel) == (ControlType.KNOB, 72, 2)


def test_a_snapshot_press_sends_no_cc(load):
    """A plugin that learned the CC would take the press."""
    config = load(pedalboard="controls: {A: {press: next_snapshot}, B: {press: {snapshot: Lead}}}")
    assert [_switch(config, s).midi_CC for s in "AB"] == [None, None]


def _pedals(config: PedalboardConfig) -> list[tuple[int | None, int | None, bool]]:
    return [(a.adc_input, a.midi_CC, a.autosync) for a in config.analog_controls if a.id == 0 and not a.disable]


@pytest.mark.parametrize("template,pedal", [(V3, (5, 75, True)), (V2, (7, 77, True)), (V2_NO_PEDAL, (7, 77, True))])
def test_expression_pedal_is_added_or_removed_for_the_device(load, template, pedal):
    assert _pedals(load(template, device="controls: {exp1: {enabled: true}}")) == [pedal]
    assert _pedals(load(template, device="controls: {exp1: {enabled: false}}")) == []


def test_naming_a_pedal_that_is_not_fitted_does_not_add_it(load):
    """An open input floats."""
    assert _pedals(load(pedalboard="controls: {exp1: {sweep: {cc: 5}}}")) == []


# --- actions


def test_actions_with_settings(load):
    config = load(
        pedalboard="""
controls:
  A: {press: {snapshot: Lead}, hold: {snapshot: "12"}}
  B: {hold: {cc: 64}}
  A+B: {hold: {cc: 104, channel: 3, to: C4}}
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
    (tmp_path / "pedalboard.yml").write_text("controls: {A: {press: {cc: 1, channel: 1, to: C4}}}")
    external = resolve(default, tmp_path, tmp_path).external_midi
    assert external.get("enabled") is True
    assert external.get("messages") == {}


def test_tap_tempo_moves_to_the_footswitch_that_turns_it_on(load):
    def tappers(config: PedalboardConfig) -> list[int]:
        return [f.id for f in config.footswitches if f.tap_tempo is not None]

    assert tappers(load(device="")) == [3]
    assert tappers(load(pedalboard="controls: {A: {hold: tap_tempo}, D: {hold: tuner}}")) == [0]
    assert tappers(load(pedalboard="controls: {D: {hold: tuner}, tweak1: {hold: tap_tempo}}")) == [3]


# --- tolerance


@pytest.mark.parametrize(
    "bad",
    [
        "C: {hold: recording}",
        "C: {hold: {cc: 200}}",
        "C: {hold: {cc: 5, only_on: Lead}}",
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
    before = load()
    config = load(pedalboard=f"{{controls: {{{bad}, D: {{hold: tuner}}}}, stage: 1}}")
    assert _switch(config, "D").longpress == ("toggle_tuner_enable",)
    assert _switch(config, "C") == _switch(before, "C")
    assert config.chords == before.chords


@pytest.mark.parametrize("text", ["", "[]", "controls: 3", "{unclosed", "controls: {A: [}", "controls: "])
def test_a_broken_file_falls_back_to_the_layer_below(load, text):
    assert load(device=text, pedalboard=text) == load(device="", pedalboard="")


def test_settings_in_the_wrong_file_are_ignored(load, caplog):
    config = load(
        device="controls: {A: {hold: {snapshot: Lead}}}",
        pedalboard="controls: {exp1: {enabled: true}}",
    )
    assert _switch(config, "A").longpress == ("previous_snapshot",)
    assert _pedals(config) == []
    assert "only a pedalboard can name a snapshot" in caplog.text
    assert "belongs in device.yml" in caplog.text


# --- schemas


@pytest.mark.parametrize("path,text", rendered().items(), ids=lambda v: getattr(v, "stem", ""))
def test_published_schema_is_current(path, text):
    """If this fails: uv run python -m tools.config_schemas"""
    Draft202012Validator.check_schema(json.loads(text))
    assert path.read_text() == text


@pytest.mark.parametrize("path", sorted(Path("tests/config_samples").glob("*.yml")), ids=lambda p: p.stem)
def test_files_from_released_versions_still_load_whole(load, path, caplog):
    scope: Scope = "device" if path.stem.endswith("device") else "pedalboard"
    assert _valid(scope, path.read_text())
    load(**{scope: path.read_text()})
    assert caplog.text == ""


def _valid(scope: Scope, text: str) -> bool:
    return Draft202012Validator(json_schema(scope)).is_valid(msgspec.yaml.decode(text))


def test_schema_accepts_exactly_the_chords_in_letter_order():
    for size in range(2, 5):
        for letters in itertools.product("ABCD", repeat=size):
            ordered = all(a < b for a, b in itertools.pairwise(letters))
            assert _valid("pedalboard", f"controls: {{{'+'.join(letters)}: {{hold: tuner}}}}") == ordered


@pytest.mark.parametrize(
    "scope,text,valid",
    [
        ("pedalboard", "controls: {A: {hold: {snapshot: Lead}}}", True),
        ("device", "controls: {A: {hold: {snapshot: Lead}}}", False),
        ("device", "controls: {A: {hold: {cc: 5, channel: 1, to: C4}}}", True),
        ("device", "controls: {A: {hold: {cc: 5, to: C4}}}", False),
        ("pedalboard", "controls: {A: {hold: {snapshot: Lead, cc: 5}}}", False),
        ("pedalboard", "controls: {A: {hold: recording}}", False),
        ("device", "controls: {exp1: {enabled: true}}", True),
        ("pedalboard", "controls: {exp1: {enabled: true}}", False),
        ("device", "controls: {A: {squeeze: tuner}}", False),
        ("pedalboard", "controls: {tweak1: {turn: {snapshot: Lead}}}", False),
        ("device", "controls: {tweak1: {turn: {cc: 5, to: C4}}}", False),
    ],
)
def test_schema_agrees_with_the_reader(scope, text, valid):
    assert _valid(scope, text) == valid

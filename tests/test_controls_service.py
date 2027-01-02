import json
from pathlib import Path

import msgspec
import pytest

from modalapi.controls_service import ControlsService, Get, Save, Summary
from pistomp.config import load_cfg_from_file, parse, resolve
from pistomp.config.edit_controls import EditError, save_action
from pistomp.config.model import LongpressMidiCC, LongpressPreset, SnapshotName
from pistomp.config.schema_controls import Scope

V3 = "default_config_pistomptre.yml"
V2 = "default_config_3fs_2knob_exp.yml"


class Page:
    """What an open Controls page does."""

    def __init__(self, tmp_path: Path, template: str) -> None:
        self.default = load_cfg_from_file(f"setup/config_templates/{template}")
        self.directory = tmp_path / "config"
        self.bundle = tmp_path / "Rig.pedalboard"
        self.directory.mkdir()
        self.bundle.mkdir()
        (self.bundle / "snapshots.json").write_text(json.dumps({"snapshots": [{"name": "Clean"}, {"name": "No"}]}))
        self.service = ControlsService(self.directory, lambda: ["C4"], lambda: self.default)

    def get(self, scope: Scope = "pedalboard"):
        return self.service.answer(Get(scope, str(self.bundle)))[0]

    def save(self, control, gesture, value, scope: Scope = "pedalboard"):
        seen = self.get(scope).revision
        assert seen is not None
        return self.service.answer(Save(scope, control, gesture, seen, value, str(self.bundle)))

    def sections(self, scope: Scope = "pedalboard"):
        model = self.get(scope).model
        assert model is not None
        return model.sections

    def gesture(self, control, gesture, scope: Scope = "pedalboard"):
        found = [
            g
            for s in self.sections(scope)
            for c in s.controls
            for g in c.gestures
            if (c.id, g.id) == (control, gesture)
        ]
        return found[0] if found else None

    def resolved(self):
        return resolve(self.default, self.bundle, self.directory)


@pytest.fixture
def page(tmp_path):
    pages = []

    def _page(template=V3):
        pages.append(Page(tmp_path, template))
        return pages[-1]

    yield _page
    for p in pages:
        p.service.shutdown()


# --- the model


def test_every_template_can_be_described(tmp_path):
    for template in sorted(Path("setup/config_templates").glob("default_config*.yml")):
        directory = tmp_path / template.stem
        directory.mkdir()
        p = Page(directory, template.name)
        for scope in ("device", "pedalboard"):
            assert msgspec.json.encode(p.get(scope))
        p.service.shutdown()


def test_v3_shows_what_it_ships_with(page):
    p = page()
    sections = {s.title: [c.id for c in s.controls] for s in p.sections()}
    assert sections["Footswitches"] == ["A", "B", "C", "D"]
    assert sections["Knobs"] == ["tweak1", "tweak2", "tweak3"]
    assert sections["Footswitch Chords"] == ["A+B", "B+C", "C+D"]
    assert len(sections["Extended Footswitch Chords"]) == 8
    assert "Pedal" not in sections  # not fitted until device.yml says so

    press = p.gesture("A", "press")
    assert (press.setting.value, press.setting.source, press.is_set) == ({"cc": 60}, "standard", False)
    assert (press.setting.link.channel, press.setting.link.cc) == (14, 60)
    assert p.gesture("A+B", "hold").setting.value == "previous_pedalboard"
    assert p.gesture("tweak3", "turn").setting.value == "volume"
    assert p.gesture("tweak3", "turn").usual == {"cc": 72}


def test_each_layer_is_named_as_the_source(page):
    p = page()
    p.save("C", "hold", "metronome", "device")
    (p.bundle / "config.yml").write_text("hardware: {footswitches: [{id: 3, longpress: toggle_bypass}]}")
    p.save("C", "hold", "tuner")

    c, d = p.gesture("C", "hold"), p.gesture("D", "hold")
    assert (c.setting.value, c.setting.source, c.is_set) == ("tuner", "pedalboard", True)
    assert (c.inherited.value, c.inherited.source) == ("metronome", "device")
    # The old board file counts as the pedalboard, but there is nothing here to reset.
    assert (d.setting.value, d.setting.source, d.is_set) == ("bypass", "pedalboard", False)
    assert p.gesture("C", "hold", "device").setting.value == "metronome"


def test_an_old_snapshot_number_shows_as_its_name(page):
    p = page()
    (p.bundle / "config.yml").write_text("hardware: {footswitches: [{id: 0, preset: 1}, {id: 1, preset: 7}]}")
    assert p.gesture("A", "press").setting.value == {"snapshot": "No"}
    missing = p.gesture("B", "press").setting
    assert (missing.value, missing.label) == (None, "Snapshot 7")


def test_snapshots_are_offered_to_a_board_only(page):
    p = page()
    assert {"snapshot": "Clean"} in [c.value for c in p.get().model.choices["hold"]]
    assert all(isinstance(c.value, str) for c in p.get("device").model.choices["hold"])


@pytest.mark.parametrize("template,cc", [(V3, 75), ("default_config_pistompcore.yml", 77)])
def test_an_expression_pedal_is_fitted_on_the_device_page(page, template, cc):
    p = page(template)
    assert p.gesture("exp1", "move") is None
    assert p.gesture("exp1", "move", "device").setting.label == "Off"
    model = p.get("device").model
    assert model is not None
    on, off = model.choices["fitted"]
    assert (on.label, on.value, off.label, off.value) == ("On", {"cc": cc}, "Off", "none")
    p.save("exp1", "move", on.value, "device")
    assert p.gesture("exp1", "move", "device").setting.label == "On"
    assert p.gesture("exp1", "move").setting.value == {"cc": cc}


def test_five_switches_offer_the_unused_chords_to_add(page):
    p = page()
    switches = [{"id": i, "debounce_input": i, "midi_CC": 61 + i} for i in range(5)]
    p.default = parse({"hardware": {"version": 2.0, "footswitches": switches}}, "")
    extended = p.sections()[-1]
    assert extended.controls == () and "A+C+E" in extended.addable
    p.save("A+C+E", "hold", "tuner")
    extended = p.sections()[-1]
    assert [c.id for c in extended.controls] == ["A+C+E"] and "A+C+E" not in extended.addable


# --- saving


def test_choosing_what_is_inherited_removes_the_setting(page):
    p = page()
    p.save("A", "hold", "tuner")
    p.save("A", "hold", "previous_snapshot")
    assert p.gesture("A", "hold").is_set is False
    assert "hold" not in (p.bundle / "pedalboard.yml").read_text()


def test_reading_and_pointless_saves_create_no_file(page):
    p = page()
    p.get()
    assert p.save("A", "hold", None)[1] is None
    assert p.save("A", "hold", "previous_snapshot")[1] is None
    assert not (p.bundle / "pedalboard.yml").exists()


def test_the_reader_gets_back_what_was_saved(page):
    p = page()
    p.save("A", "hold", {"snapshot": "No"})
    p.save("A+B", "hold", {"cc": 20, "channel": 3, "device": "C4"})
    p.save("tweak1", "turn", {"cc": 9})
    config = p.resolved()
    assert config.footswitch(0).longpress == LongpressPreset(SnapshotName("No"))
    assert config.encoder(1).midi_CC == 9
    chord = next(c.action for c in config.chords if c.switches == (0, 1))
    assert chord == LongpressMidiCC(20, 2, "C4")
    assert p.gesture("A+B", "hold").setting.value == {"cc": 20, "channel": 3, "device": "C4"}


def test_an_old_page_cannot_overwrite_a_newer_file(page):
    p = page()
    old = p.get().revision
    assert old is not None
    p.save("A", "hold", "tuner")
    reply, changed = p.service.answer(Save("pedalboard", "A", "hold", old, "bypass", str(p.bundle)))
    assert (reply.stale, changed) == (True, None)
    assert p.gesture("A", "hold").setting.value == "tuner"


@pytest.mark.parametrize(
    "template,scope,control,gesture,value",
    [
        (V3, "pedalboard", "A", "hold", "explode"),
        (V3, "pedalboard", "A", "press", "tuner"),
        (V3, "pedalboard", "A", "press", {"cc": 200}),
        (V3, "device", "A", "hold", {"snapshot": "Clean"}),
        (V3, "pedalboard", "E", "hold", "tuner"),
        (V3, "pedalboard", "B+A", "hold", "tuner"),
        (V3, "pedalboard", "exp1", "move", {"cc": 75}),
        (V2, "pedalboard", "tweak1", "hold", "tuner"),
        (V2, "pedalboard", "tweak1", "turn", "volume"),
    ],
)
def test_refuses_what_the_pedal_could_not_do(page, template, scope, control, gesture, value):
    p = page(template)
    with pytest.raises(ValueError):
        p.save(control, gesture, value, scope)
    assert not (p.bundle / "pedalboard.yml").exists() and not (p.directory / "device.yml").exists()


def test_summary_counts_settings(page):
    p = page()
    p.save("A", "hold", "tuner")
    p.save("B", "hold", "tuner")
    p.save("B", "press", "none", "device")
    reply, _ = p.service.answer(Summary([str(p.bundle), "/nowhere"]))
    assert reply.counts == {"device": 1, str(p.bundle): 2, "/nowhere": 0}


# --- the file


BY_HAND = """\
# My board
controls:
  A:  # left
    hold: tuner   # quiet!
    shake: later  # from a newer pi-Stomp
  tweak1: {turn: {cc: 72}}
lights:
  - red
"""


def test_an_edit_keeps_comments_and_unknown_keys(tmp_path):
    path = tmp_path / "pedalboard.yml"
    path.write_text(BY_HAND)
    save_action(path, "A", "hold", "bypass")
    save_action(path, "B", "hold", "tuner")
    save_action(path, "B", "hold", None)
    text = path.read_text()
    for kept in ("# My board", "# left", "# quiet!", "shake: later", "# from a newer pi-Stomp", "- red", "cc: 72"):
        assert kept in text
    assert "hold: bypass" in text and "B:" not in text


@pytest.mark.parametrize("text", ["# only a comment\n", "# no newline", "", "controls:\n", "controls: {A: null}\n"])
def test_an_almost_empty_file_can_be_edited(tmp_path, text):
    path = tmp_path / "pedalboard.yml"
    path.write_text(text)
    save_action(path, "A", "hold", "tuner")
    save_action(path, "A", "hold", None)
    save_action(path, "A", "hold", "tuner")
    assert msgspec.yaml.decode(path.read_bytes()) == {"controls": {"A": {"hold": "tuner"}}}
    assert path.read_text().startswith(text if text.startswith("#") else "")


@pytest.mark.parametrize("text", ["controls: [", "- a\n- b\n", "controls: off\n", "controls: {A: 3}\n"])
def test_a_file_it_cannot_read_is_left_alone(tmp_path, text):
    path = tmp_path / "pedalboard.yml"
    path.write_text(text)
    with pytest.raises(EditError):
        save_action(path, "A", "hold", "tuner")
    assert path.read_text() == text


def test_a_failed_write_leaves_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "pedalboard.yml"
    path.write_text(BY_HAND)
    path.chmod(0o664)

    def full(_fd):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr("os.fsync", full)
        with pytest.raises(EditError, match="No space left"):
            save_action(path, "A", "hold", "bypass")
    assert path.read_text() == BY_HAND
    assert [p.name for p in tmp_path.iterdir()] == ["pedalboard.yml"]

    save_action(path, "A", "hold", "bypass")
    assert path.stat().st_mode & 0o777 == 0o664

"""Longpress chords end to end, using the config from the bug report.

Four footswitches, each carrying a solo action plus a shared pedalboard-change
chord. Presses are simulated by driving the AdcSwitch state the real
detector maintains, then dispatching the longpress the way the detector does.
"""

import pytest

import pistomp.switchstate as switchstate
from tests.types import SystemFixture

RELEASED = switchstate.Value.RELEASED
PRESSED = switchstate.Value.PRESSED
LONGPRESSED = switchstate.Value.LONGPRESSED

@pytest.fixture
def chords(v3_system: SystemFixture):
    """Spy on every callback. default_config_pistomptre.yml ships the report's config."""
    handler = v3_system.handler
    fired: list[str] = []
    handler.callbacks = {name: (lambda n=name: fired.append(n)) for name in handler.callbacks}
    return fired


def _hold(fs):
    fs.adc_switch.state = PRESSED


def _release(fs, handler):
    """Lift a foot. The 10ms loop polls right after, which is what re-arms a
    spent chord group."""
    fs.adc_switch.state = RELEASED
    handler.chord_helper.poll()


def _mature(fs):
    """Deliver the longpress the way AdcSwitch.refresh does — state first,
    then the callback."""
    fs.adc_switch.state = LONGPRESSED
    fs._on_switch(LONGPRESSED, timestamp=1000.0)


def test_lone_longpress_fires_only_its_solo_action(v3_system: SystemFixture, chords):
    fs0 = v3_system.hw.footswitches[0]
    _hold(fs0)
    _mature(fs0)
    assert chords == ["previous_snapshot"]


def test_chord_fires_only_the_chord_action(v3_system: SystemFixture, chords):
    """The reported bug: stomping fs0+fs1 ran both solo actions as well as the
    chord. Only previous_pedalboard may fire."""
    fs0, fs1 = v3_system.hw.footswitches[0], v3_system.hw.footswitches[1]
    _hold(fs0)
    _hold(fs1)

    _mature(fs0)  # fs0 was pressed first, so it matures first
    _mature(fs1)  # ~50ms later

    assert chords == ["previous_pedalboard"]


def test_second_chord_pair_is_independent(v3_system: SystemFixture, chords):
    fs2, fs3 = v3_system.hw.footswitches[2], v3_system.hw.footswitches[3]
    _hold(fs2)
    _hold(fs3)
    _mature(fs2)
    _mature(fs3)
    assert chords == ["next_pedalboard"]


def test_chord_then_release_then_lone_stomp(v3_system: SystemFixture, chords):
    fs0, fs1 = v3_system.hw.footswitches[0], v3_system.hw.footswitches[1]
    _hold(fs0)
    _hold(fs1)
    _mature(fs0)
    _mature(fs1)
    _release(fs0, v3_system.handler)
    _release(fs1, v3_system.handler)

    _hold(fs1)
    _mature(fs1)
    assert chords == ["previous_pedalboard", "next_snapshot"]


def test_cross_pair_stomp_fires_both_solos(v3_system: SystemFixture, chords):
    """fs1 and fs2 share no group, so pressing them together is two lone
    longpresses, not a chord."""
    fs1, fs2 = v3_system.hw.footswitches[1], v3_system.hw.footswitches[2]
    _hold(fs1)
    _hold(fs2)
    _mature(fs1)
    _mature(fs2)
    assert chords == ["next_snapshot", "toggle_tuner_enable"]


def test_shipped_default_config_forms_the_pedalboard_chords(v3_system: SystemFixture):
    """Pins what setup/config_templates/default_config_pistomptre.yml ships."""
    config = v3_system.hw.config
    assert {c.switches: c.action for c in config.chords} == {
        (0, 1): "previous_pedalboard",
        (2, 3): "next_pedalboard",
    }
    assert {f.id: f.longpress for f in config.footswitches} == {
        0: ("previous_snapshot",),
        1: ("next_snapshot",),
        2: ("toggle_tuner_enable",),
        3: ("toggle_tap_tempo_enable",),
    }


def _load_board(v3_system: SystemFixture, tmp_path, **files: str) -> None:
    for name, text in files.items():
        (tmp_path / f"{name}.yml").write_text(text)
    pb = v3_system.handler.pedalboards["/path/to/new.pedalboard"]
    pb.bundle = str(tmp_path)
    pb.plugins = []
    v3_system.handler.set_current_pedalboard(pb)


def test_overriding_a_member_leaves_its_partner_alone(v3_system: SystemFixture, chords, tmp_path):
    """Issue #230: a board that redefines C made D change the pedalboard alone."""
    _load_board(v3_system, tmp_path, config="hardware: {footswitches: [{id: 2, longpress: toggle_bypass}]}")
    fs2, fs3 = v3_system.hw.footswitches[2], v3_system.hw.footswitches[3]
    _hold(fs3)
    _mature(fs3)
    assert chords == ["toggle_tap_tempo_enable"]
    _release(fs3, v3_system.handler)

    chords.clear()
    _hold(fs2)
    _hold(fs3)
    _mature(fs2)
    _mature(fs3)
    assert chords == ["next_pedalboard"]


def test_pedalboard_yml_sets_a_chord_and_clears_another(v3_system: SystemFixture, chords, tmp_path):
    _load_board(
        v3_system, tmp_path, pedalboard="controls: {B+C: {hold: tuner}, A+B: {hold: none}, C: {hold: bypass}}"
    )
    fs = v3_system.hw.footswitches
    _hold(fs[1])
    _hold(fs[2])
    _mature(fs[1])
    _mature(fs[2])
    assert chords == ["toggle_tuner_enable"]
    _release(fs[1], v3_system.handler)
    _release(fs[2], v3_system.handler)

    chords.clear()
    _hold(fs[0])
    _hold(fs[1])
    _mature(fs[0])
    _mature(fs[1])
    assert chords == ["previous_snapshot", "next_snapshot"]


def test_chord_sends_midi_to_gear(v3_system: SystemFixture, tmp_path, monkeypatch):
    handler = v3_system.handler
    sent: list[tuple[str, list[int]]] = []
    opened: list[str] = []
    monkeypatch.setattr(handler.external_midi, "send_raw", lambda port, message: sent.append((port, message)) or True)
    monkeypatch.setattr(handler.external_midi, "open_port", lambda port: opened.append(port) or True)
    v3_system.hw.external_midi = handler.external_midi
    _load_board(v3_system, tmp_path, pedalboard="controls: {A+B: {hold: {cc: 104, channel: 3, device: C4}}}")
    assert opened == ["C4"]
    assert handler.external_midi.enabled

    fs = v3_system.hw.footswitches
    _hold(fs[0])
    _hold(fs[1])
    _mature(fs[0])
    assert sent == [("C4", [0xB2, 104, 127])]


@pytest.mark.parametrize(
    "files,to_mod",
    [
        ({"pedalboard": "controls: {A: {press: {cc: 5, channel: 3, device: C4}, hold: {cc: 6, channel: 3, device: C4}}}"}, []),
        (
            {
                "config": "hardware: {external_midi: {enabled: true},"
                " footswitches: [{id: 0, midi_CC: 5, midi_channel: 2, midi_port: C4}]}"
            },
            [[0xB2, 5]],
        ),
    ],
    ids=["device", "midi_port"],
)
def test_unplugged_gear(v3_system: SystemFixture, tmp_path, monkeypatch, files, to_mod):
    handler, hw = v3_system.handler, v3_system.hw
    monkeypatch.setattr(handler.external_midi, "_get_available_ports", lambda: [])
    hw.external_midi = handler.external_midi
    _load_board(v3_system, tmp_path, **files)
    hw.midiout.send_message.reset_mock()

    hw.footswitches[0]._on_switch(RELEASED, timestamp=1.0)
    _mature(hw.footswitches[0])

    assert [c.args[0][:2] for c in hw.midiout.send_message.call_args_list] == to_mod


def test_snapshots_by_name(v3_system: SystemFixture, tmp_path, monkeypatch):
    handler = v3_system.handler
    _load_board(
        v3_system,
        tmp_path,
        pedalboard="controls: {A: {press: {snapshot: Lead}}, B: {hold: {snapshot: Lead}}, C: {hold: {snapshot: Gone}}}",
    )
    handler.current.presets = {0: "Clean", 1: "Lead"}
    changed: list[int] = []
    monkeypatch.setattr(handler, "preset_change", changed.append)
    fs = v3_system.hw.footswitches

    fs[0]._on_switch(RELEASED, timestamp=1.0)
    assert changed == [1]
    _mature(fs[1])
    assert changed == [1, 1]
    _mature(fs[2])
    assert changed == [1, 1]

    handler.lcd.draw_footswitches()
    assert not fs[0].toggled
    handler.current.preset_index = 1
    handler.lcd.update_footswitch(fs[0])
    assert fs[0].toggled
    assert handler.lcd.footswitch_label(fs[0]) == "lead"

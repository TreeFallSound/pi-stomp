"""FootswitchChords: which LONGPRESS row a matured footswitch longpress fires."""

from types import SimpleNamespace

import pytest

import pistomp.switchstate as switchstate
from pistomp.footswitch_chords import FootswitchChords, chord_key

RELEASED = switchstate.Value.RELEASED
PRESSED = switchstate.Value.PRESSED
LONGPRESSED = switchstate.Value.LONGPRESSED


def _fs(id, press_state=RELEASED):
    return SimpleNamespace(longpress_key=f"fs:{id}", press_state=press_state)


def _deliver(chords, fs):
    """A longpress delivery: the switch itself is LONGPRESSED by the time its
    callback runs (both detectors set state before dispatching)."""
    fs.press_state = LONGPRESSED
    return chords.observe(fs)


def _chords(*members):
    chords = FootswitchChords()
    chords.rebuild({chord_key(ids): list(fs) for ids, fs in members})
    return chords


@pytest.fixture
def pair():
    fs0, fs1 = _fs(0), _fs(1)
    return _chords(((0, 1), (fs0, fs1))), fs0, fs1


def test_switch_in_no_chord_fires_its_own(pair):
    chords, _, _ = pair
    assert _deliver(chords, _fs(2)) == "fs:2"


def test_partner_not_held_fires_its_own(pair):
    chords, fs0, _ = pair
    assert _deliver(chords, fs0) == "fs:0"


def test_parked_partner_is_not_a_chord(pair):
    """A foot parked on fs1 already spent its longpress; it must not turn a
    later fs0 stomp into a chord."""
    chords, fs0, fs1 = pair
    fs1.press_state = LONGPRESSED
    assert _deliver(chords, fs0) == "fs:0"


def test_chord_fires_once_at_the_first_delivery(pair):
    chords, fs0, fs1 = pair
    fs1.press_state = PRESSED
    assert _deliver(chords, fs0) == "fs:0+1"
    assert _deliver(chords, fs1) is None


def test_chord_stays_spent_while_any_member_is_held(pair):
    """One gesture, one action: lifting fs0 right after the chord fired must not
    let fs1's own longpress land."""
    chords, fs0, fs1 = pair
    fs1.press_state = PRESSED
    assert _deliver(chords, fs0) == "fs:0+1"
    fs0.press_state = RELEASED
    chords.poll()
    assert _deliver(chords, fs1) is None

    fs1.press_state = RELEASED
    chords.poll()
    assert _deliver(chords, fs0) == "fs:0"


def test_three_member_chord_needs_all_three():
    fs = [_fs(i) for i in range(3)]
    chords = _chords(((0, 1, 2), fs))
    fs[1].press_state = PRESSED
    assert _deliver(chords, fs[0]) == "fs:0"

    fs[0].press_state = fs[1].press_state = fs[2].press_state = PRESSED
    assert _deliver(chords, fs[0]) == "fs:0+1+2"
    assert _deliver(chords, fs[1]) is None
    assert _deliver(chords, fs[2]) is None


def test_most_specific_chord_wins():
    fs = [_fs(i, PRESSED) for i in range(3)]
    chords = _chords(((0, 1), fs[:2]), ((0, 1, 2), fs))
    assert _deliver(chords, fs[0]) == "fs:0+1+2"


def test_rebuild_forgets_the_board_before(pair):
    chords, fs0, fs1 = pair
    chords.rebuild({})
    fs1.press_state = PRESSED
    assert _deliver(chords, fs0) == "fs:0"

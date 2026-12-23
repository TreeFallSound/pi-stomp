from modalapi.edited_state import EditedFlags, EditedState
from modalapi.ws_protocol import PedalboardEditedMessage, SnapshotEditedMessage


def test_starts_clean():
    assert EditedState().flags == EditedFlags(pedalboard=False, snapshot=False)
    assert not EditedState().flags.any


def test_flags_follow_broadcasts():
    state = EditedState()
    state.apply(PedalboardEditedMessage(edited=True))
    state.apply(SnapshotEditedMessage(edited=True))
    state.apply(PedalboardEditedMessage(edited=False))
    assert state.flags == EditedFlags(pedalboard=False, snapshot=True)
    assert state.flags.any

from unittest.mock import MagicMock

from modalapi.edited_state import EditedState
from modalapi.leave_guard import LeaveGuard
from modalapi.ws_protocol import PedalboardEditedMessage, SnapshotEditedMessage


def make(board: bool = False, snapshot: bool = False):
    edited = EditedState()
    edited.apply(PedalboardEditedMessage(edited=board))
    edited.apply(SnapshotEditedMessage(edited=snapshot))
    actions = MagicMock()
    ui = MagicMock()
    went: list[str] = []
    return LeaveGuard(edited, actions, lambda: ui), actions, ui, lambda: went.append("go"), went


def choose(ui, label):
    _, choices = ui.draw_choice_dialog.call_args.args
    action = dict(choices)[label]
    if action is not None:
        action()


def test_clean_menu_changes_go_at_once():
    guard, _, ui, go, went = make()
    guard.board_from_menu("Funk", go)
    guard.snapshot_from_menu("Hook", go)
    assert went == ["go", "go"]
    ui.draw_choice_dialog.assert_not_called()


def test_board_edits_ask_on_a_board_change_but_not_a_snapshot_change():
    guard, _, ui, go, went = make(board=True)
    guard.snapshot_from_menu("Hook", go)
    assert went == ["go"]
    guard.board_from_menu("Funk", go)
    assert went == ["go"]
    ui.draw_choice_dialog.assert_called_once()


def test_board_choices():
    guard, actions, ui, go, went = make(board=True)
    guard.board_from_menu("Funk", go)
    choose(ui, "Back")
    assert went == []
    choose(ui, "Discard")
    assert went == ["go"]
    choose(ui, "Save")
    actions.save.assert_called_once_with("Funk", then=go)


def test_snapshot_save_saves_only_the_snapshot():
    guard, actions, ui, go, _ = make(board=True, snapshot=True)
    guard.snapshot_from_menu("Hook", go)
    choose(ui, "Save")
    actions.save_snapshot.assert_called_once_with(then=go)
    actions.save.assert_not_called()


def test_footswitch_never_asks_and_reports_what_it_dropped():
    guard, _, ui, go, went = make(board=True, snapshot=False)
    guard.snapshot_from_footswitch("Hook", go)
    ui.show_toast.assert_not_called()
    guard.board_from_footswitch("Funk", go)
    ui.show_toast.assert_called_once_with("Unsaved edits to Funk discarded")
    assert went == ["go", "go"]
    ui.draw_choice_dialog.assert_not_called()


def test_clean_restart_goes_at_once():
    guard, _, ui, go, went = make()
    guard.backend_restart("Funk", go)
    assert went == ["go"]
    ui.draw_choice_dialog.assert_not_called()


def test_edited_restart_choices():
    guard, actions, ui, go, went = make(board=True)
    guard.backend_restart("Funk", go)
    assert [label for label, _ in ui.draw_choice_dialog.call_args.args[1]] == [
        "Later",
        "Save and Restart",
        "Discard and Restart",
    ]
    choose(ui, "Later")
    assert went == []
    choose(ui, "Discard and Restart")
    assert went == ["go"]
    choose(ui, "Save and Restart")
    actions.save.assert_called_once_with("Funk", then=go)


def test_snapshot_edits_ask_before_a_restart():
    guard, actions, ui, go, went = make(snapshot=True)
    guard.backend_restart("Funk", go)
    assert went == []
    choose(ui, "Save and Restart")
    actions.save.assert_called_once_with("Funk", then=go)

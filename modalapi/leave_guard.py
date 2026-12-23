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

"""What happens to unsaved edits when the live board or snapshot is replaced.

A menu action asks first. A footswitch never waits: it goes, then says what was
dropped. A snapshot change drops only the snapshot's edits, so it asks only then."""

from collections.abc import Callable
from typing import Protocol

from modalapi.edit_actions import Action, EditActions
from modalapi.edited_state import EditedState

Choices = list[tuple[str, Action | None]]


class GuardUi(Protocol):
    def draw_choice_dialog(self, message: str, choices: Choices) -> None: ...

    def show_toast(self, text: str) -> None: ...


class LeaveGuard:
    def __init__(self, edited: EditedState, actions: EditActions, ui: Callable[[], GuardUi]) -> None:
        self._edited = edited
        self._actions = actions
        self._ui = ui

    def board_from_menu(self, board: str, go: Action) -> None:
        if not self._edited.flags.pedalboard:
            go()
            return
        self._ask(f"{board} has unsaved edits.", lambda: self._actions.save(board, then=go), go)

    def snapshot_from_menu(self, snapshot: str, go: Action) -> None:
        if not self._edited.flags.snapshot:
            go()
            return
        self._ask(f"Snapshot {snapshot} has unsaved edits.", lambda: self._actions.save_snapshot(then=go), go)

    def board_from_footswitch(self, board: str, go: Action) -> None:
        if self._edited.flags.pedalboard:
            self._ui().show_toast(f"Unsaved edits to {board} discarded")
        go()

    def snapshot_from_footswitch(self, snapshot: str, go: Action) -> None:
        if self._edited.flags.snapshot:
            self._ui().show_toast(f"Unsaved edits to {snapshot} discarded")
        go()

    def backend_restart(self, board: str, go: Action) -> None:
        if not self._edited.flags.any:
            go()
            return
        self._ask(
            f"{board} has unsaved edits.",
            lambda: self._actions.save(board, then=go),
            go,
            ("Later", "Save and Restart", "Discard and Restart"),
        )

    def _ask(
        self,
        message: str,
        save: Action,
        discard: Action,
        labels: tuple[str, str, str] = ("Back", "Save", "Discard"),
    ) -> None:
        back, save_label, discard_label = labels
        self._ui().draw_choice_dialog(message, [(back, None), (save_label, save), (discard_label, discard)])

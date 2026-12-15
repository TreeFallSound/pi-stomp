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

"""Save or revert the live board through mod-ui, off the UI thread.

On success mod-ui's edited flags clear, so the asterisk is the feedback. A
follow-up action, or the error report, runs on the UI thread from ``poll``."""

import logging
import queue
import threading
from collections.abc import Callable

from pistomp.httpclient import Response

_SAVE_ROUTE = "pedalboard/save"
_SNAPSHOT_SAVE_ROUTE = "snapshot/save"
_LOAD_ROUTE = "pedalboard/load_bundle/"

Action = Callable[[], None]


class EditActions:
    def __init__(
        self,
        root_uri: str,
        post: Callable[..., Response | None],
        on_error: Callable[[str], None],
    ) -> None:
        self._root_uri = root_uri
        self._post = post
        self._on_error = on_error
        self._done: queue.SimpleQueue[Action] = queue.SimpleQueue()
        # mod-ui's title of the live board. Ours is read from the file and can be stale.
        self.title: str | None = None

    def save(self, fallback_title: str, then: Action | None = None) -> None:
        title = self.title or fallback_title
        self._spawn("Save", _SAVE_ROUTE, {"asNew": "0", "title": title}, then)

    def save_snapshot(self, then: Action | None = None) -> None:
        self._spawn("Save snapshot", _SNAPSHOT_SAVE_ROUTE, {}, then)

    def revert(self, bundle: str) -> None:
        self._spawn("Revert", _LOAD_ROUTE, {"bundlepath": bundle}, None)

    def poll(self) -> None:
        while not self._done.empty():
            self._done.get_nowait()()

    def _spawn(self, what: str, route: str, data: dict[str, str], then: Action | None) -> None:
        url = self._root_uri + route
        threading.Thread(target=self._run, args=(what, url, data, then), daemon=True, name=what).start()

    def _run(self, what: str, url: str, data: dict[str, str], then: Action | None) -> None:
        resp = self._post(url, data=data)
        if resp is None or resp.status_code != 200:
            logging.error("Bad Rest request: %s %s", url, data)
            self._done.put(lambda: self._on_error(f"{what} failed"))
        elif then is not None:
            self._done.put(then)

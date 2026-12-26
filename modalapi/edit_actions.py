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

"""Save the live board through mod-ui, off the UI thread.

mod-ui's edited flags clear on success, so the asterisk is the feedback."""

import logging
import threading
from collections.abc import Callable

from pistomp.httpclient import Response

_SAVE_ROUTE = "pedalboard/save"


class EditActions:
    def __init__(self, root_uri: str, post: Callable[..., Response | None]) -> None:
        self._root_uri = root_uri
        self._post = post
        # mod-ui's title of the live board. Ours is read from the file and can be stale.
        self.title: str | None = None

    def save(self, fallback_title: str) -> None:
        title = self.title or fallback_title
        url = self._root_uri + _SAVE_ROUTE
        data = {"asNew": "0", "title": title}
        threading.Thread(target=self._run, args=(url, data), daemon=True, name="save-pedalboard").start()

    def _run(self, url: str, data: dict[str, str]) -> None:
        resp = self._post(url, data=data)
        if resp is None or resp.status_code != 200:
            logging.error("Bad Rest request: %s %s", url, data)

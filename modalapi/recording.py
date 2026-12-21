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

"""Off-UI-thread calls to mod-ui's recording endpoints."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from pistomp.httpclient import Response


class RecordingController:
    """Sends start/stop on a worker thread.

    The 10ms UI loop must not block on HTTP. The last queued request wins;
    mod-ui remains the single writer of recording state, echoed over WS.
    """

    def __init__(self, root_uri: str, get: Callable[[str], Response | None]) -> None:
        self._root_uri = root_uri
        self._get = get
        self._lock = threading.Lock()
        self._pending: str | None = None
        self._thread: threading.Thread | None = None

    def toggle(self, recording: bool) -> None:
        self._submit("recording/stop" if recording else "recording/start")

    def stop(self) -> None:
        self._submit("recording/stop")

    def join(self, timeout: float | None = None) -> bool:
        thread = self._thread
        if thread is None:
            return True
        thread.join(timeout=timeout)
        return not thread.is_alive()

    def _submit(self, route: str) -> None:
        with self._lock:
            self._pending = route
            if self._thread is not None:
                return
            self._thread = threading.Thread(target=self._run, daemon=True, name="recording-rest")
            self._thread.start()

    def _run(self) -> None:
        while True:
            with self._lock:
                route = self._pending
                if route is None:
                    self._thread = None
                    return
                self._pending = None
            try:
                resp = self._get(self._root_uri + route)
                if resp is not None and route == "recording/start":
                    try:
                        body = resp.json()
                    except Exception:
                        continue
                    if isinstance(body, dict) and body.get("ok") is False:
                        logging.warning("mod-ui refused recording start: %s", body.get("error"))
            except Exception as e:
                logging.error("Recording request %s failed: %s", route, e)

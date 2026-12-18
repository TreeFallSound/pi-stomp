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
"""Point jack at another audio device, then come back to the same snapshot.

The restart stops this process, so the resume point is on disk before the
helper runs. Both run off the UI thread; a failure is reported from ``poll``."""

import logging
import queue
import threading
from collections.abc import Callable
from dataclasses import dataclass

from modalapi import resume
from modalapi.leave_guard import LeaveGuard
from pistomp.audio_select import AudioSelect, AudioSelectError
from pistomp.settings import Settings


@dataclass(frozen=True)
class Where:
    bundle: str
    title: str
    snapshot: str


class AudioRestart:
    def __init__(
        self,
        select: AudioSelect,
        settings: Callable[[], Settings],
        guard: LeaveGuard,
        where: Callable[[], Where | None],
        on_error: Callable[[str], None],
    ) -> None:
        self.select = select
        self._settings = settings
        self._guard = guard
        self._where = where
        self._on_error = on_error
        self._failed: queue.SimpleQueue[str] = queue.SimpleQueue()

    def request(self, target: str) -> None:
        where = self._where()
        if where is None:
            self._spawn(target, None)
            return
        self._guard.backend_restart(where.title, lambda: self._spawn(target, where))

    def poll(self) -> None:
        while not self._failed.empty():
            self._on_error(self._failed.get_nowait())

    def _spawn(self, target: str, where: Where | None) -> None:
        threading.Thread(target=self._run, args=(target, where), daemon=True, name="audio-restart").start()

    def _run(self, target: str, where: Where | None) -> None:
        settings = self._settings()
        if where is not None:
            resume.store(settings, where.bundle, where.snapshot)
        try:
            self.select.select_device(target)
        except AudioSelectError as e:
            logging.error("Audio device change failed: %s", e)
            resume.clear(settings)
            self._failed.put("Audio device change failed")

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

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from modalapi.plugin import Plugin
from modalapi.user_files import same_file
from modalapi.websocket_bridge import AsyncWebSocketBridge

# A plugin that can't read a file may never report back.
REPORT_TIMEOUT_S = 5.0


@dataclass
class _Load:
    path: str
    sent_at: float
    queued: str | None = None


class FileLoads:
    """Sends file loads to plugins, pacing those that drop a load requested during another."""

    def __init__(self, bridge: AsyncWebSocketBridge) -> None:
        self._bridge = bridge
        self._loading: dict[tuple[str, str], _Load] = {}

    def request(self, plugin: Plugin, uri: str, path: str) -> bool:
        """Load *path*, now or once the plugin is ready. False if it can't be sent."""
        load = self._loading.get((plugin.instance_id, uri))
        if load is None:
            return self._send(plugin.instance_id, uri, path, wait=plugin.customization.drops_overlapping_loads)
        if not self._bridge.connected:
            return False
        load.queued = None if path == load.path else path
        return True

    def on_report(self, instance_id: str, uri: str, path: str) -> bool:
        """Take a path mod-ui reported. True if a newer request supersedes it."""
        load = self._loading.get((instance_id, uri))
        if load is None:
            return False
        if not same_file(path, load.path):
            load.queued = None  # something else chose a file since
            return False
        return self._finish(instance_id, uri)

    def poll(self) -> list[tuple[str, str, str]]:
        """The (instance, property, path) of each load given up on, unless a newer one took its place."""
        failed: list[tuple[str, str, str]] = []
        now = time.monotonic()
        for (instance_id, uri), load in list(self._loading.items()):
            if now - load.sent_at >= REPORT_TIMEOUT_S:
                logging.warning("%s never reported loading %s", instance_id, load.path)
                if not self._finish(instance_id, uri):
                    failed.append((instance_id, uri, load.path))
        return failed

    def drop_queued(self) -> None:
        for load in self._loading.values():
            load.queued = None

    def forget(self, instance_id: str) -> None:
        for key in [k for k in self._loading if k[0] == instance_id]:
            del self._loading[key]

    def clear(self) -> None:
        self._loading.clear()

    def _finish(self, instance_id: str, uri: str) -> bool:
        """End a load. True if a queued one took its place."""
        queued = self._loading.pop((instance_id, uri)).queued
        return queued is not None and self._send(instance_id, uri, queued, wait=True)

    def _send(self, instance_id: str, uri: str, path: str, *, wait: bool) -> bool:
        if not self._bridge.send_path_property(instance_id, uri, path):
            return False
        if wait and path:  # emptying a slot is never reported
            self._loading[instance_id, uri] = _Load(path, time.monotonic())
        return True

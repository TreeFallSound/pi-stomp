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
"""Metronome: the click's on/off and level, and the subprocess that plays it."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

import common.token as Token
from pistomp.metronome.client import MetronomeClient

if TYPE_CHECKING:
    from pistomp.settings import Settings

LEVEL_RANGE = (-30.0, 0.0)


class Metronome:
    """Owns the click state and its ``MetronomeClient``, which runs only while the click is on.

    ``enabled`` persists on each toggle. ``level_db`` changes live on every
    ``set_level``; ``store_level`` persists it, because a settings write per
    encoder detent would stall the UI loop. ``on_change`` fires when
    ``enabled`` flips.
    """

    def __init__(self, settings: "Settings", *, on_change: Callable[[], None]) -> None:
        self._settings = settings
        self._on_change = on_change
        self._enabled: bool = bool(settings.get_setting(Token.METRONOME_ENABLED))
        lo, hi = LEVEL_RANGE
        self._level_db: float = max(lo, min(hi, float(settings.get_setting(Token.METRONOME_LEVEL) or 0.0)))
        self._muted = False
        self._client: MetronomeClient | None = None

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def level_db(self) -> float:
        return self._level_db

    def start(self) -> None:
        """Start the click if the player left it on."""
        if self._client is not None or not self._enabled:
            return
        client = MetronomeClient()
        try:
            client.start(self._level_db, muted=self._muted)
        except Exception as e:
            logging.warning("metronome: failed to start: %s", e)
            return
        self._client = client

    def stop(self) -> None:
        if self._client is not None:
            self._client.stop()
            self._client = None

    def toggle(self) -> None:
        self._enabled = not self._enabled
        if self._enabled:
            self.start()
        else:
            self.stop()
        self._settings.set_setting(Token.METRONOME_ENABLED, self._enabled)
        self._on_change()

    def set_muted(self, muted: bool) -> None:
        self._muted = muted
        if self._client is not None:
            self._client.set_muted(muted)

    def set_level(self, level_db: float) -> None:
        self._level_db = level_db
        if self._client is not None:
            self._client.set_level(level_db)

    def store_level(self) -> None:
        self._settings.set_setting(Token.METRONOME_LEVEL, self._level_db)

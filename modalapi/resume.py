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
"""The snapshot to return to after a restart that reloads the board."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

import common.token as Token

if TYPE_CHECKING:
    from pistomp.settings import Settings


def store(settings: Settings, bundle: str, snapshot: str) -> None:
    settings.set_setting(Token.RESUME, {Token.BUNDLE: bundle, "snapshot": snapshot}, flush=True)


def clear(settings: Settings) -> None:
    settings.set_setting(Token.RESUME, None)


def take(settings: Settings, bundle: str, presets: Mapping[int, str]) -> int | None:
    entry = settings.get_setting(Token.RESUME)
    if entry is None:
        return None
    settings.set_setting(Token.RESUME, None)
    if not isinstance(entry, dict) or entry.get(Token.BUNDLE) != bundle:
        return None
    for index, name in presets.items():
        if name == entry.get("snapshot"):
            return index
    return None

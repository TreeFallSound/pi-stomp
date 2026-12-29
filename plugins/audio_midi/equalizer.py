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

from collections.abc import Callable

from modalapi.plugin import Plugin
from pistomp.handler import Handler
from plugins.fil4.panel import Fil4Panel


class GlobalEqPanel(Fil4Panel):
    """x42-eq's own panel, but closing it saves, because no pedalboard holds these settings."""

    _back_label = "Save"
    _back_hint = "Save and close"
    _reset_hint = "Reset to last save"

    def __init__(
        self, *, plugin: Plugin, handler: Handler, on_dismiss: Callable[[], None], on_save: Callable[[], None]
    ) -> None:
        self._on_save = on_save
        super().__init__(plugin=plugin, handler=handler, on_dismiss=on_dismiss)

    def destroy(self) -> None:
        self._flush_param_queue()
        self._on_save()
        super().destroy()

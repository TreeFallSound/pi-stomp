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

import json
import os
import re
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from common.color import RectBorder
from common.parameter import BYPASS_SYMBOL, Parameter, Symbol, json_default
from common.param_source import ParamSink
from modalapi.plugin_customization import PluginCustomization, PluginExtraData
from modalapi.user_files import FileProperty, file_properties
from pistomp.controller import Controller

if TYPE_CHECKING:
    from plugins.base import PluginPanel

Point = tuple[int, int]

# v1 LCDs store (x, y, zone); v2+ LCDs store (xy1, xy2, zone)
LcdPosition = tuple[int, int, int] | tuple[Point, Point, int]


class Plugin:
    def __init__(
        self,
        instance_id: str,
        parameters: dict[Symbol, Parameter],
        info: dict | None,
        category: str | None = None,
        uri: str | None = None,
        customization: PluginCustomization | None = None,
        extra_data: PluginExtraData | None = None,
        instance_number: int | None = None,
    ) -> None:
        self.instance_id: str = instance_id.lstrip("/")
        # mod-host's numeric instance (pedal:instanceNumber). Names its JACK
        # ports "effect_<N>:<symbol>", so panels that tap a plugin's audio need it.
        self.instance_number: int | None = instance_number
        self.info: dict | None = info
        self.name: str = (info or {}).get("name") or self.instance_id
        self.parameters: dict[Symbol, Parameter] = parameters
        self.canvas_x: float = 0.0
        self.canvas_y: float = 0.0
        self.bypass_indicator_xy: tuple[Point, Point] = ((0, 0), (0, 0))
        self.lcd_xyz: LcdPosition | None = None
        self.controllers: list[Controller] = []
        self.uri: str | None = uri
        self.pedalboard_snapshot: dict[Symbol, float] = {}
        c: PluginCustomization = customization or PluginCustomization()
        self.category: str | None = c.category or category
        if extra_data is not None:
            c = replace(c, extra_data=extra_data)
        self.customization: PluginCustomization = c
        self.file_properties: tuple[FileProperty, ...] = file_properties(info)
        # Property URI -> path, as mod-ui last reported it, and as the board was saved.
        self.file_paths: dict[str, str] = {}
        self.saved_file_paths: dict[str, str] = {}
        self._file_observers: list[Callable[[], None]] = []

    @property
    def extra_data(self) -> PluginExtraData | None:
        return self.customization.extra_data

    @property
    def display_name(self) -> str:
        c = self.customization
        if c.display_name_fn:
            override = c.display_name_fn(self)
            if override is not None:
                return override
        if c.display_name:
            return c.display_name
        return self._heuristic_name()

    def _heuristic_name(self) -> str:
        id_base = re.sub(r"_?\d+$", "", self.instance_id).lower()
        raw = self.name if len(self.name) < len(self.instance_id) or id_base in ("mono", "stereo") else self.instance_id
        return raw.replace("_", "")

    @property
    def subtitle(self) -> str | None:
        c = self.customization
        if c.subtitle_fn:
            return c.subtitle_fn(self)
        return None

    @property
    def tile_active_color(self) -> tuple[int, int, int] | None:
        return self.customization.tile_active_color

    @property
    def tile_border(self) -> RectBorder | None:
        return self.customization.tile_border

    @property
    def panel_cls(self) -> type[PluginPanel] | None:
        return self.customization.panel_cls

    @property
    def intercept_shortpress(self) -> bool:
        return self.customization.intercept_shortpress

    @property
    def visible_parameters(self) -> dict[Symbol, Parameter]:
        """Parameters a UI may paint. The hidden ones stay in `parameters` —
        they still take MIDI bindings, snapshot, and reconcile against mod-ui."""
        hidden = self.customization.hidden_params
        return {s: p for s, p in self.parameters.items() if not p.hidden and s not in hidden}

    def is_bypassed(self) -> bool:
        param = self.parameters.get(BYPASS_SYMBOL)
        if param is not None:
            return bool(param.value)
        return True

    def toggle_bypass(self, sink: ParamSink | None) -> None:
        """Flip bypass and publish it as one act."""
        param = self.parameters.get(BYPASS_SYMBOL)
        if param is not None:
            param.commit(0.0 if param.value else 1.0, sink)

    def set_param_value(self, symbol: Symbol, value: float) -> None:
        """Reconcile a param to mod-ui's value. Any bound stateful controller
        (a footswitch keycap) resyncs through its own subscription, so this
        doesn't reach for controllers."""
        param = self.parameters.get(symbol)
        if param is not None:
            param.reconcile(value)

    def set_bypass(self, bypass: bool) -> None:
        self.set_param_value(BYPASS_SYMBOL, 1.0 if bypass else 0.0)

    def subscribe(self, cb: Callable[[Parameter], None]) -> Callable[[], None]:
        """Fan *cb* out over every parameter. Returns a single unsubscriber that
        tears down all per-param subscriptions, so a panel subscribes once."""
        unsubs = [p.subscribe(cb) for p in self.parameters.values()]

        def _unsub() -> None:
            for u in unsubs:
                u()

        return _unsub

    def restore_saved_files(self, paths: dict[str, str]) -> None:
        """Seed the paths a saved board holds. One it leaves out is not necessarily
        empty: some plugins save their files in a form only they can read."""
        self.file_paths = dict(paths)
        self.saved_file_paths = dict(paths)

    def reconcile_file_path(self, uri: str, path: str) -> None:
        """Adopt mod-ui's path. The first one heard counts as saved when the board had none."""
        # Plugins spell "no file" their own way; Ratatouille reports "None".
        if not os.path.isabs(path):
            path = ""
        self.saved_file_paths.setdefault(uri, path)
        self.set_file_path(uri, path)

    def set_file_path(self, uri: str, path: str) -> None:
        """Record a path, and notify observers if it changed."""
        previous = self.file_paths.get(uri, "")
        self.saved_file_paths.setdefault(uri, previous)
        self.file_paths[uri] = path
        if path != previous:
            for cb in list(self._file_observers):
                cb()

    def subscribe_files(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._file_observers.append(cb)

        def _unsub() -> None:
            if cb in self._file_observers:
                self._file_observers.remove(cb)

        return _unsub

    def to_json(self) -> str:
        return json.dumps(self, default=json_default, sort_keys=True, indent=4)

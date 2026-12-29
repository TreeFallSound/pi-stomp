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

"""Full-screen plugin panel: whole 320x240 LCD with a bottom button row."""

from __future__ import annotations

from collections.abc import Callable

from common.parameter import Parameter
from modalapi.plugin import Plugin
from pistomp.handler import Handler
from plugins.base import PluginPanel, TState
from plugins.chrome import build_bottom_row
from uilib.footer import FOOTER_GAP as BTN_GAP, FOOTER_H as BTN_H
from uilib.box import Box
from uilib.config import Config
from uilib.misc import InputEvent, get_text_size
from uilib.panel import Panel

# ── chrome layout ─────────────────────────────────────────────────────────────
_W = 320
_H = 240
_BTN_Y = _H - BTN_H - BTN_GAP


class FullscreenPluginPanel(PluginPanel[TState]):
    """Full-screen plugin UI with a Back / Bypass / Reset button row.

    Parameters
    ----------
    plugin :
        The ``modalapi.plugin.Plugin`` instance this panel edits.
    handler :
        The handler object (e.g. ``Modhandler``) that opened the panel.
    on_dismiss :
        Callback fired when the Back button is pressed. Usually
        ``handler.hide_fullscreen_panel``.
    """

    plugin: Plugin  # narrowing: FullscreenPluginPanel is always a Plugin panel
    _back_label = "Back"

    def __init__(
        self,
        *,
        plugin: Plugin,
        handler: Handler,
        on_dismiss: Callable[[], None],
        badge_fn: Callable[[Parameter], str | None] | None = None,
    ) -> None:
        self._init_plugin_state(plugin, handler, on_dismiss)
        self._badge_fn = badge_fn

        Panel.__init__(self, box=Box.xywh(0, 0, _W, _H), auto_destroy=True, no_dim=True, opaque=True)

        cfg = Config()
        self._btn_font = cfg.get_font("default")
        _, btn_text_h = get_text_size("Bypass", self._btn_font)
        self._btn_v_margin = max(0, (BTN_H - btn_text_h) // 2)

        self._btn_back, self._btn_bypass, self._btn_reset = build_bottom_row(
            parent=self,
            width=_W,
            bottom_y=_BTN_Y,
            font=self._btn_font,
            v_margin=self._btn_v_margin,
            back_label=self._back_label,
            on_back=lambda *_: self._on_dismiss(),
            on_bypass=lambda *_: self._on_toggle_bypass(),
            on_reset=lambda event, *_: self._on_reset_event(event),
        )

        # Subclass widgets first …
        self.build_widgets()

        # … then chrome last so Nav cycles subclass-widgets → Back → Bypass → Reset.
        # build_widgets() may hide individual buttons (e.g. notes hides
        # bypass/reset); skip invisible ones so add_sel_widget's assert holds.
        for btn in (self._btn_back, self._btn_bypass, self._btn_reset):
            if btn.visible:
                self.add_sel_widget(btn)

        self._badge_bypass()
        self._refresh_bypass_style()
        self._start_observing()

    def _on_reset_event(self, event: InputEvent) -> None:
        if event == InputEvent.LONG_CLICK:
            self._on_reset_held()
        else:
            self._on_reset()

    def _on_reset_held(self) -> None:
        self._on_reset()

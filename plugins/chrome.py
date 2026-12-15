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

"""Shared Back / Bypass / Reset bottom row for ``PluginPanel`` children.

``FullscreenPluginPanel`` and ``PluginWindow`` render an identical three-button
row, just at different widths and font sizes. Kept as a free function rather
than a ``PluginPanel`` method — ``plugins.base.PluginPanel`` intentionally owns
no geometry, and this is pure layout, not shared state.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from uilib.box import Box
from uilib.footer import FOOTER_GAP as BTN_GAP, FOOTER_H as BTN_H
from uilib.text import Button
from uilib.widget import Widget

# Below this, three button labels start clipping/overlapping.
MIN_CHROME_WIDTH = 210


def build_button_row(
    *,
    parent: Widget,
    width: int,
    bottom_y: int,
    font,
    v_margin: int,
    buttons: Sequence[tuple[str, Callable[..., None]]],
) -> tuple[Button, ...]:
    """Create one equal-width button per ``(label, action)``, left to right across
    *width*, parented to *parent*. Returns them in Nav order. Callers are
    responsible for ``add_sel_widget``."""
    btn_w = (width - (len(buttons) + 1) * BTN_GAP) // len(buttons)
    return tuple(
        Button(
            box=Box.xywh(BTN_GAP + i * (btn_w + BTN_GAP), bottom_y, btn_w, BTN_H),
            text=text,
            font=font,
            v_margin=v_margin,
            outline_radius=4,
            parent=parent,
            action=action,
        )
        for i, (text, action) in enumerate(buttons)
    )


def build_bottom_row(
    *,
    parent: Widget,
    width: int,
    bottom_y: int,
    font,
    v_margin: int,
    on_back: Callable[..., None],
    on_bypass: Callable[..., None],
    on_reset: Callable[..., None],
) -> tuple[Button, Button, Button]:
    """Create a Back / Bypass / Reset row spanning *width*, parented to *parent*.

    *parent* is a panel when the row is fixed chrome, or a scrolling
    ``ContainerWidget`` when the row is the last thing in a scrolling body —
    it must be the real parent at construction, since ``Widget.attach`` is what
    puts a widget in a container's child list.

    Returns the three buttons in Nav order. Callers are responsible for
    ``add_sel_widget``.
    """
    back, bypass, reset = build_button_row(
        parent=parent,
        width=width,
        bottom_y=bottom_y,
        font=font,
        v_margin=v_margin,
        buttons=(("Back", on_back), ("Bypass", on_bypass), ("Reset", on_reset)),
    )
    return back, bypass, reset

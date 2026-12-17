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

"""The System menu: a grid of tiles over Shut down · Reboot · Close."""

import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import pygame
from typing_extensions import override

from common.color import ColorRGB
from uilib.box import Box
from uilib.config import Config
from uilib.dialog import Dialog
from uilib.footer import RULE_SPACE, FooterButton, build_footer, button_top
from uilib.glyphs.tint import tint_mask
from uilib.image import load_surface
from uilib.misc import get_line_height, get_text_size
from uilib.text import Button

TileKey = Literal["tuner", "banks", "backup", "boards", "audio", "capture", "recovery", "about"]

WHITE: ColorRGB = (235, 235, 235)
DIM: ColorRGB = (100, 100, 100)
CARD: ColorRGB = (61, 220, 132)
UPDATES: ColorRGB = (90, 160, 230)

ICON = 28
ICON_GAP = 3
LABEL_CYCLE_S = 1.5


@dataclass(frozen=True)
class SystemMenuState:
    card_name: str
    usb_stick: bool
    recovery: bool
    updates: bool = False


@dataclass(frozen=True)
class TileSpec:
    key: TileKey
    icon: str
    label: str
    color: ColorRGB = WHITE
    dim: bool = False


def recovery_spec(updates: bool, label: str = "Recovery") -> TileSpec:
    if updates:
        return TileSpec("recovery", "updates", label, UPDATES)
    return TileSpec("recovery", "recovery", label)


def tile_specs(state: SystemMenuState) -> list[TileSpec]:
    specs = [
        TileSpec("tuner", "tuner", "Tuner"),
        TileSpec("banks", "banks", "Banks"),
        TileSpec("boards", "boards", "Boards"),
        TileSpec("backup", "backup", "Backup", dim=not state.usb_stick),
        TileSpec("audio", "chip", state.card_name, CARD),
        TileSpec("capture", "capture", "Capture"),
    ]
    if state.recovery:
        specs.append(recovery_spec(state.updates))
    specs.append(TileSpec("about", "about", "About"))
    return specs


@lru_cache(maxsize=None)
def _mask(path: str) -> pygame.Surface:
    return load_surface(path)


def icon_path(imagedir: str, name: str) -> str:
    return os.path.join(imagedir, "system", f"{name}.png")


@dataclass(frozen=True)
class TintedIcon:
    """A white icon mask from images/system, tinted; a rich-text Glyph."""

    path: str
    color: ColorRGB

    @property
    def width(self) -> int:
        return _mask(self.path).get_width()

    @property
    def height(self) -> int:
        return _mask(self.path).get_height()

    def render(self) -> pygame.Surface:
        return tint_mask(_mask(self.path), self.color)


class Tile(Button):
    def __init__(self, *, spec: TileSpec, imagedir: str, **kwargs) -> None:
        self.spec = spec
        self._imagedir = imagedir
        super().__init__(text="", outline_radius=6, sel_width=3, **kwargs)

    def set_spec(self, spec: TileSpec) -> None:
        if spec != self.spec:
            self.spec = spec
            self.refresh()

    @override
    def _draw(self, ctx):
        s = self.spec
        font = Config().get_font("small")
        tw, _ = get_text_size(s.label, font)
        top = (ctx.height - (ICON + ICON_GAP + get_line_height(font))) // 2
        icon = TintedIcon(icon_path(self._imagedir, s.icon), DIM if s.dim else s.color)
        ctx.paste(icon.render(), ((ctx.width - ICON) // 2, top))
        ctx.draw_text(((ctx.width - tw) // 2, top + ICON + ICON_GAP), s.label, fill=DIM if s.dim else WHITE, font=font)


def _tile_action(on_tile: Callable[[TileKey], None], key: TileKey) -> Callable[..., None]:
    return lambda *_: on_tile(key)


class SystemMenu(Dialog):
    W, H = 312, 168
    M = 6
    COLUMNS = 4

    def __init__(
        self,
        state: SystemMenuState,
        *,
        imagedir: str,
        on_tile: Callable[[TileKey], None],
        on_shutdown: Callable[[], None],
        on_reboot: Callable[[], None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(width=self.W, height=self.H, title="System", auto_destroy=True)
        self._state = state
        self._clock = clock
        self._cycle_from: float | None = None
        self.tiles: dict[TileKey, Tile] = {}

        m = self.M
        rule_y = button_top(self.H) - RULE_SPACE
        cell_w = (self.W - (self.COLUMNS + 1) * m) // self.COLUMNS
        cell_h = (rule_y - 3 * m) // 2
        for i, spec in enumerate(tile_specs(state)):
            row, col = divmod(i, self.COLUMNS)
            tile = Tile(
                box=Box.xywh(m + col * (cell_w + m), m + row * (cell_h + m), cell_w, cell_h),
                spec=spec,
                imagedir=imagedir,
                parent=self,
                action=_tile_action(on_tile, spec.key),
            )
            self.add_sel_widget(tile)
            self.tiles[spec.key] = tile

        footer = [
            FooterButton("Shut down", on_shutdown),
            FooterButton("Reboot", on_reboot),
            FooterButton("Close", self._close),
        ]
        for b in build_footer(parent=self, width=self.W, bottom=self.H, slots=footer, rule=True):
            self.add_sel_widget(b)
        self.sel_widget(self.tiles["tuner"])

    def _close(self) -> None:
        stack = self._get_stack()
        if stack is not None:
            stack.pop_panel(self)

    def apply(self, state: SystemMenuState) -> None:
        """Repaint only the tiles whose spec changed. The set of tiles is fixed at open."""
        self._state = state
        for spec in tile_specs(state):
            tile = self.tiles.get(spec.key)
            if tile is not None:
                tile.set_spec(spec)
        self._cycle_from = None

    @override
    def tick(self) -> None:
        tile = self.tiles.get("recovery")
        if tile is None or not self._state.updates:
            return
        label = "Recovery"
        if self.sel_ref is tile:
            now = self._clock()
            if self._cycle_from is None:
                self._cycle_from = now
            if int((now - self._cycle_from) / LABEL_CYCLE_S) % 2:
                label = "Updates"
        else:
            self._cycle_from = None
        tile.set_spec(recovery_spec(True, label))

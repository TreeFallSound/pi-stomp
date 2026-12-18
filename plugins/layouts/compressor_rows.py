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

"""Scrollable compressor parameter rows (right of the transfer graph)."""

from __future__ import annotations

from collections.abc import Sequence

from common.param_roles import ParamRole
from common.parameter import Symbol
from plugins.layouts.compressor_spec import CompressorSpec
from uilib.box import Box
from uilib.container import ContainerWidget
from uilib.glyphs.badge import BadgeGlyph
from uilib.glyphs.bar import READOUT_COLOR
from uilib.glyphs.circle import CircleGlyph
from uilib.glyphs.tint import tint_mask
from uilib.misc import INACTIVE_SHADE, InputEvent, get_text_size, shade_color
from uilib.widget import Widget

ROW_H = 24
ROW_W = 140
_BG = (0, 0, 0)
_NAME_COLOR = (255, 255, 255)
_NAME_X = 14
_NAME_Y = 2
_VALUE_Y = 3
_RIGHT_MARGIN = 4
_BADGE_GAP = 2
_SWATCH_CX = 7
_SWATCH_CY = 11
_SWATCH_R = 3


class CompressorRow(Widget):
    def __init__(
        self,
        *,
        box: Box,
        panel,
        symbol: Symbol,
        label: str,
        color: tuple[int, int, int] | None,
        name_font,
        value_font,
        parent: Widget,
    ) -> None:
        super().__init__(box=box, bkgnd_color=_BG, parent=parent, visible=True)
        self.symbol = symbol
        self._panel = panel
        self._label = label
        self._color = color
        self._name_font = name_font
        self._value_font = value_font
        self._value_text = ""
        self._bypassed = False

    def set_value_text(self, text: str) -> None:
        if text == self._value_text:
            return
        self._value_text = text
        self.refresh()

    def set_badge_char(self, char: str | None) -> None:
        badge = BadgeGlyph(char) if char is not None else None
        if (badge.char if badge is not None else None) == (self._badge.char if self._badge is not None else None):
            return
        self.set_badge(badge)

    def set_label(self, label: str) -> None:
        if label == self._label:
            return
        self._label = label
        self.refresh()

    def set_bypassed(self, bypassed: bool) -> None:
        if bypassed == self._bypassed:
            return
        self._bypassed = bypassed
        self.refresh()

    def input_event(self, event) -> bool:
        if event == InputEvent.LONG_CLICK:
            self._panel._reset_symbol(self.symbol)
            return True
        return False

    def symbol_for(self, role: ParamRole) -> Symbol | None:
        return self.symbol

    def _draw_erase(self, ctx) -> None:
        ctx.draw_rectangle(ctx.bounds, fill=_BG)

    def _draw(self, ctx) -> None:
        shade = INACTIVE_SHADE if self._bypassed else 1.0
        selected = self.selected
        if self._color is not None:
            swatch_shade = shade if selected else min(shade, 0.55)
            swatch = CircleGlyph(_SWATCH_R)
            ctx.paste(
                tint_mask(swatch.render(), shade_color(self._color, swatch_shade)),
                (_SWATCH_CX - _SWATCH_R, _SWATCH_CY - _SWATCH_R),
            )
        ctx.draw_text(
            (_NAME_X, _NAME_Y),
            self._label,
            fill=shade_color(_NAME_COLOR, shade),
            font=self._name_font,
        )
        vw, _ = get_text_size(self._value_text, self._value_font)
        ctx.draw_text(
            (ctx.width - _RIGHT_MARGIN - vw, _VALUE_Y),
            self._value_text,
            fill=shade_color(READOUT_COLOR, shade),
            font=self._value_font,
        )

    def _draw_badge(self, ctx) -> None:
        if self._badge is None:
            return
        nw, _ = get_text_size(self._label, self._name_font)
        bx = _NAME_X + nw + _BADGE_GAP
        by = (ctx.height - self._badge.height) // 2
        ctx.paste(self._badge.render(), (bx, by))


class _ScrollContainer(ContainerWidget):
    """Pixel-precise vertical scroll container for the row list."""

    def _scroll_delta(self, box, movex, movey, orig_box):
        return 0, movey


class CompressorRowsWidget(_ScrollContainer):
    def __init__(
        self,
        *,
        box: Box,
        panel,
        spec: CompressorSpec,
        symbols: Sequence[Symbol],
        name_font,
        value_font,
        parent: Widget,
    ) -> None:
        total_h = len(symbols) * ROW_H
        needs_scroll = total_h > box.height
        super().__init__(
            box=box,
            bkgnd_color=_BG,
            virtual=needs_scroll,
            content_height=total_h if needs_scroll else None,
            parent=parent,
        )
        self._panel = panel
        self._spec = spec
        self._rows: list[CompressorRow] = []
        self._row_by_symbol: dict[Symbol, CompressorRow] = {}
        for i, sym in enumerate(symbols):
            param = panel.plugin.parameters.get(sym)
            label = spec.label(sym, param)
            row = CompressorRow(
                box=Box.xywh(0, i * ROW_H, ROW_W, ROW_H),
                panel=panel,
                symbol=sym,
                label=label,
                color=spec.color_for(sym),
                name_font=name_font,
                value_font=value_font,
                parent=self,
            )
            self._rows.append(row)
            self._row_by_symbol[sym] = row
            self.add_sel_widget(row)
        self.sync()

    @property
    def rows(self) -> Sequence[CompressorRow]:
        return self._rows

    def row_for(self, symbol: Symbol) -> CompressorRow | None:
        return self._row_by_symbol.get(symbol)

    def sync(self) -> None:
        for sym, row in self._row_by_symbol.items():
            param = self._panel.plugin.parameters.get(sym)
            if param is None:
                row.set_value_text("--")
                continue
            row.set_label(self._spec.label(sym, param))
            row.set_value_text(self._spec.format_row(sym, float(param.value), param))

    def sync_symbol(self, symbol: Symbol) -> None:
        row = self._row_by_symbol.get(symbol)
        if row is None:
            return
        param = self._panel.plugin.parameters.get(symbol)
        if param is None:
            row.set_value_text("--")
        else:
            row.set_value_text(self._spec.format_row(symbol, float(param.value), param))

    def set_bypassed(self, bypassed: bool) -> None:
        for row in self._rows:
            row.set_bypassed(bypassed)

    def set_badges(self, badges: dict[Symbol, str]) -> None:
        for sym, row in self._row_by_symbol.items():
            row.set_badge_char(badges.get(sym))

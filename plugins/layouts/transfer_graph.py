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

"""Transfer graph: compressor curve, handles, grid and live GR marker."""

from __future__ import annotations

import numpy as np
import pygame

from common.parameter import Symbol
from plugins.layouts.compressor_laws import TransferCurve
from plugins.layouts.compressor_spec import MAKEUP_COLOR, RATIO_COLOR, THRESH_COLOR, KNEE_COLOR
from uilib.box import Box
from uilib.glyphs.circle import CircleGlyph
from uilib.glyphs.circle_handle import HALO_R, paint_circle_handle
from uilib.glyphs.tint import tint_mask
from uilib.misc import INACTIVE_SHADE, get_text_size, shade_color
from uilib.widget import Widget

GRAPH_SIDE = 172
_S = GRAPH_SIDE - 1
_A_MIN = -60.0
_A_MAX = 0.0
_SPAN = _A_MAX - _A_MIN

_BG = (0, 0, 0)
_GRID_DIM = (40, 40, 40)
_GRID_BRIGHT = (70, 70, 70)
_FRAME = (70, 70, 70)
_LABEL = (110, 110, 110)
_UNITY = (85, 85, 85)
_THRESH_GUIDE = (120, 90, 45)
_CURVE = (225, 225, 225)
_GR = (240, 95, 70)
_DOT = (255, 255, 255)
_CURVE_THICKNESS = 1.4

_GRID_6 = tuple(range(-54, 0, 6))
_GRID_12 = tuple(range(-48, 0, 12))
_BRACKET_TOP = _S - 20
_BRACKET_BOTTOM = _S - 17


def _x_px(db: float) -> float:
    return (db - _A_MIN) / _SPAN * _S


def _y_px(db: float) -> float:
    d = max(_A_MIN, min(_A_MAX, db))
    return (_A_MAX - d) / _SPAN * _S


class TransferGraphWidget(Widget):
    def __init__(
        self,
        *,
        box: Box,
        font,
        thr_sym: Symbol,
        rat_sym: Symbol,
        mak_sym: Symbol,
        kn_sym: Symbol | None,
        parent: Widget,
    ) -> None:
        super().__init__(box=box, bkgnd_color=_BG, parent=parent, visible=True)
        self._font = font
        self._thr_sym = thr_sym
        self._rat_sym = rat_sym
        self._mak_sym = mak_sym
        self._kn_sym = kn_sym
        self._curve: TransferCurve | None = None
        self._y_f: np.ndarray | None = None
        self._y_lo: np.ndarray | None = None
        self._y_hi: np.ndarray | None = None
        self._handles: dict[Symbol, tuple[int, int]] = {}
        self._bracket: tuple[int, int] | None = None
        self._selected: Symbol | None = None
        self._bypassed = False
        self._dot_x: int | None = None
        self._dot_y: int | None = None
        self._red_top: int | None = None
        self._red_top_left: int | None = None
        self._red_top_right: int | None = None
        self._last_gr: float | None = None
        self._last_in: float = -60.0
        self._last_valid = False

    # ── state ───────────────────────────────────────────────────────────────

    def set_curve(self, curve: TransferCurve) -> None:
        self._curve = curve
        xs_db = _A_MIN + np.arange(GRAPH_SIDE) / _S * _SPAN
        outs = np.asarray(curve.out_db(xs_db), dtype=float)
        outs = np.clip(outs, _A_MIN, _A_MAX)
        self._y_f = (_A_MAX - outs) / _SPAN * _S
        mids = (self._y_f[:-1] + self._y_f[1:]) * 0.5
        y_left = np.empty_like(self._y_f)
        y_right = np.empty_like(self._y_f)
        y_left[0] = self._y_f[0]
        y_left[1:] = mids
        y_right[:-1] = mids
        y_right[-1] = self._y_f[-1]
        self._y_lo = np.minimum(y_left, y_right)
        self._y_hi = np.maximum(y_left, y_right)

        self._handles = {}
        # Makeup at the curve's left end (x = 7).
        left_x = 7
        left_in = _A_MIN + left_x / _S * _SPAN
        self._handles[self._mak_sym] = (left_x, int(round(_y_px(float(curve.out_db(left_in))))))
        thr_x = int(round(max(0.0, min(float(_S), _x_px(curve.threshold_db)))))
        thr_in = _A_MIN + thr_x / _S * _SPAN
        self._handles[self._thr_sym] = (thr_x, int(round(_y_px(float(curve.out_db(thr_in))))))
        rat_x = int(round(_x_px(-6.0)))
        self._handles[self._rat_sym] = (rat_x, int(round(_y_px(float(curve.out_db(-6.0))))))
        if curve.knee_span is not None:
            lo, hi = curve.knee_span
            xlo = int(round(max(0.0, min(float(_S), _x_px(lo)))))
            xhi = int(round(max(0.0, min(float(_S), _x_px(hi)))))
            if xhi < xlo:
                xlo, xhi = xhi, xlo
            self._bracket = (xlo, xhi)
        else:
            self._bracket = None

        self._dot_x = None
        self._dot_y = None
        self._red_top = None
        self._red_top_left = None
        self._red_top_right = None
        self._update_dot(self._last_gr, self._last_in, self._last_valid)
        self.refresh()

    def set_active_symbol(self, symbol: Symbol | None) -> None:
        if symbol == self._selected:
            return
        old = self._selected
        self._selected = symbol
        old_handle = self._selected_handle(old)
        new_handle = self._selected_handle(symbol)
        for sym in (old_handle, new_handle):
            if sym is not None:
                self._refresh_handle_box(sym)
        if self._bracket_highlight(old) != self._bracket_highlight(symbol) or (
            (old in (self._thr_sym, self._kn_sym)) != (symbol in (self._thr_sym, self._kn_sym))
        ):
            self._refresh_bracket_box()

    def set_bypassed(self, bypassed: bool) -> None:
        if bypassed == self._bypassed:
            return
        self._bypassed = bypassed
        self.refresh()

    def set_gr(self, gr_db: float | None, in_db: float, valid: bool) -> None:
        if self._curve is None:
            return
        self._last_gr = gr_db
        self._last_in = in_db
        self._last_valid = valid
        old = (self._dot_x, self._dot_y, self._red_top, self._red_top_left, self._red_top_right)
        self._update_dot(gr_db, in_db, valid)
        new = (self._dot_x, self._dot_y, self._red_top, self._red_top_left, self._red_top_right)
        if old == new:
            return
        for x in {old[0], new[0]}:
            if x is not None:
                self._refresh_strip(x)

    # ── geometry helpers ────────────────────────────────────────────────────

    def _selected_handle(self, symbol: Symbol | None) -> Symbol | None:
        if symbol is None:
            return None
        if symbol in (self._thr_sym, self._kn_sym):
            return self._thr_sym
        if symbol in (self._rat_sym, self._mak_sym):
            return symbol
        return None

    def _bracket_highlight(self, symbol: Symbol | None) -> bool:
        return symbol in (self._thr_sym, self._kn_sym)

    def _update_dot(self, gr_db: float | None, in_db: float, valid: bool) -> None:
        curve = self._curve
        if curve is None or gr_db is None or not valid:
            self._dot_x = None
            self._dot_y = None
            self._red_top = None
            self._red_top_left = None
            self._red_top_right = None
            return
        if gr_db < 0.1:
            lo = curve.knee_span[0] if curve.knee_span is not None else curve.threshold_db
            dot_in = min(in_db, lo)
            dot_in = max(_A_MIN, min(_A_MAX, dot_in))
            x = int(round(max(0.0, min(float(_S), _x_px(dot_in)))))
            y = int(round(_y_px(float(curve.out_db(dot_in)))))
            self._dot_x, self._dot_y, self._red_top = x, y, None
            self._red_top_left = None
            self._red_top_right = None
            return
        dot_in = curve.inverse_gr(gr_db, in_db)
        dot_in = max(_A_MIN - 20.0, min(_A_MAX, dot_in))
        x = int(round(max(0.0, min(float(_S), _x_px(dot_in)))))
        y = int(round(_y_px(float(curve.out_db(dot_in)))))
        top_db = dot_in + curve.makeup_db
        top_y = int(round(_y_px(top_db)))
        if top_db > _A_MAX:
            top_y = 0
        self._dot_x, self._dot_y = x, y
        if top_y < y:
            self._red_top = top_y
            self._red_top_left = self._unity_y_for_x(x - 1, curve)
            self._red_top_right = self._unity_y_for_x(x + 1, curve)
        else:
            self._red_top = None
            self._red_top_left = None
            self._red_top_right = None

    @staticmethod
    def _unity_y_for_x(x: int, curve: TransferCurve) -> int | None:
        if not 0 <= x <= _S:
            return None
        db = _A_MIN + x / _S * _SPAN
        return int(round(_y_px(db + curve.makeup_db)))

    def _refresh_strip(self, x: int) -> None:
        bx = self.box
        assert bx is not None
        self.refresh(Box(bx.x0 + x - 5, bx.y0, bx.x0 + x + 6, bx.y1))

    def _refresh_handle_box(self, symbol: Symbol) -> None:
        pos = self._handles.get(symbol)
        if pos is None:
            return
        bx = self.box
        assert bx is not None
        cx, cy = pos[0], pos[1]
        r = HALO_R + 1
        self.refresh(
            Box(
                bx.x0 + max(0, cx - r),
                bx.y0 + max(0, cy - r),
                bx.x0 + min(GRAPH_SIDE, cx + r + 1),
                bx.y0 + min(GRAPH_SIDE, cy + r + 1),
            )
        )

    def _refresh_bracket_box(self) -> None:
        if self._bracket is None:
            return
        bx = self.box
        assert bx is not None
        xlo, xhi = self._bracket
        self.refresh(
            Box(
                bx.x0 + max(0, xlo - 2),
                bx.y0 + max(0, _BRACKET_TOP - 2),
                bx.x0 + min(GRAPH_SIDE, xhi + 3),
                bx.y0 + min(GRAPH_SIDE, _BRACKET_BOTTOM + 3),
            )
        )

    # ── paint ───────────────────────────────────────────────────────────────

    def _draw(self, ctx) -> None:
        shade = INACTIVE_SHADE if self._bypassed else 1.0
        db = ctx.dirty_bounds
        rx0, rx1 = db.x0, db.x1
        ry0, ry1 = db.y0, db.y1
        self._draw_grid(ctx, shade)
        self._draw_unity(ctx, shade)
        self._draw_threshold_guide(ctx, shade)
        self._draw_bracket(ctx, shade)
        self._draw_curve(ctx, rx0, ry0, rx1, ry1, shade)
        self._draw_gr(ctx, shade)
        self._draw_handles(ctx, shade)
        self._draw_frame(ctx, shade)

    def _draw_grid(self, ctx, shade: float) -> None:
        s = _S
        for xd in _GRID_6:
            gx = int(round(_x_px(xd)))
            col = _GRID_BRIGHT if xd % 12 == 0 else _GRID_DIM
            ctx.draw_line([(gx, 0), (gx, s)], fill=shade_color(col, shade), width=1)
        for yd in _GRID_6:
            gy = int(round(_y_px(yd)))
            col = _GRID_BRIGHT if yd % 12 == 0 else _GRID_DIM
            ctx.draw_line([(0, gy), (s, gy)], fill=shade_color(col, shade), width=1)
        label = shade_color(_LABEL, shade)
        for xd in _GRID_12:
            gx = int(round(_x_px(xd)))
            txt = f"{xd:.0f}"
            tw, _th = get_text_size(txt, self._font)
            ctx.draw_text((gx - tw // 2 - 1, s - 13), txt, fill=label, font=self._font)
        for yd in _GRID_12:
            gy = int(round(_y_px(yd)))
            ctx.draw_text((3, gy - 7), f"{yd:.0f}", fill=label, font=self._font)

    def _draw_frame(self, ctx, shade: float) -> None:
        s = _S
        corner = shade_color(_FRAME, shade)
        ctx.draw_line([(0, 0), (s, 0), (s, s), (0, s), (0, 0)], fill=corner, width=1)
        for cx, cy, dx, dy in ((0, 0, 1, 1), (s, 0, -1, 1), (0, s, 1, -1), (s, s, -1, -1)):
            ctx.draw_line([(cx, cy), (cx + dx * 8, cy)], fill=corner, width=1)
            ctx.draw_line([(cx, cy), (cx, cy + dy * 8)], fill=corner, width=1)

    def _draw_unity(self, ctx, shade: float) -> None:
        curve = self._curve
        if curve is None:
            return
        col = shade_color(_UNITY, shade)
        makeup = curve.makeup_db
        for x in range(0, GRAPH_SIDE, 6):
            xe = min(x + 3, _S)
            x_db = _A_MIN + x / _S * _SPAN
            y0 = int(round(_y_px(x_db + makeup)))
            x2_db = _A_MIN + xe / _S * _SPAN
            y1 = int(round(_y_px(x2_db + makeup)))
            ctx.draw_line([(x, y0), (xe, y1)], fill=col, width=1)

    def _draw_threshold_guide(self, ctx, shade: float) -> None:
        if self._curve is None:
            return
        gx = int(round(max(0.0, min(float(_S), _x_px(self._curve.threshold_db)))))
        if self._curve.threshold_db < _A_MIN or self._curve.threshold_db > _A_MAX:
            return
        col = shade_color(_THRESH_GUIDE, shade)
        for y in range(0, GRAPH_SIDE, 5):
            ye = min(GRAPH_SIDE, y + 2)
            ctx.draw_line([(gx, y), (gx, ye)], fill=col, width=1)

    def _draw_bracket(self, ctx, shade: float) -> None:
        if self._bracket is None:
            return
        bright = self._bracket_highlight(self._selected)
        col = shade_color(KNEE_COLOR if bright else (60, 110, 126), shade)
        xlo, xhi = self._bracket
        ctx.draw_line([(xlo, _BRACKET_TOP), (xlo, _BRACKET_BOTTOM)], fill=col, width=1)
        ctx.draw_line([(xhi, _BRACKET_TOP), (xhi, _BRACKET_BOTTOM)], fill=col, width=1)
        ctx.draw_line([(xlo, _BRACKET_BOTTOM), (xhi, _BRACKET_BOTTOM)], fill=col, width=1)

    def _draw_curve(self, ctx, rx0: int, ry0: int, rx1: int, ry1: int, shade: float) -> None:
        if self._y_f is None or self._y_lo is None or self._y_hi is None:
            return
        cx0 = max(0, rx0)
        cx1 = min(GRAPH_SIDE, rx1)
        cy0 = max(0, ry0)
        cy1 = min(GRAPH_SIDE, ry1)
        if cx1 <= cx0 or cy1 <= cy0:
            return
        ox, oy = ctx._f().topleft
        surf = ctx.surface
        px = None
        sub = None
        try:
            px = pygame.surfarray.pixels3d(surf)
            sub = px[ox + cx0 : ox + cx1, oy + cy0 : oy + cy1, :]
            bg = sub.astype(np.float32)
            yl = self._y_lo[cx0:cx1].astype(np.float32)
            yh = self._y_hi[cx0:cx1].astype(np.float32)
            mid = (yl + yh) * 0.5
            half_extent = np.sqrt(1.0 + (yh - yl) ** 2) * (_CURVE_THICKNESS * 0.5)
            lo = mid - half_extent
            hi = mid + half_extent
            rows = np.arange(cy0, cy1, dtype=np.float32)
            overlap = np.minimum(rows[None, :] + 1.0, hi[:, None]) - np.maximum(rows[None, :], lo[:, None])
            alpha = np.clip(overlap, 0.0, 1.0)
            cc = np.array(shade_color(_CURVE, shade), dtype=np.float32)
            blended = bg + (cc - bg) * alpha[:, :, None]
            mask = alpha > 0.0
            result = np.where(mask[:, :, None], blended, bg)
            np.clip(result, 0, 255, out=result)
            sub[:] = result.astype(np.uint8)
        finally:
            del sub
            del px

    def _draw_gr(self, ctx, shade: float) -> None:
        if self._dot_x is None or self._dot_y is None:
            return
        x, y = self._dot_x, self._dot_y
        if self._red_top is not None:
            color = shade_color(_GR, shade)
            for col, top in ((x - 1, self._red_top_left), (x, self._red_top), (x + 1, self._red_top_right)):
                if top is not None and top < y:
                    ctx.draw_line([(col, top), (col, y)], fill=color, width=1)
        dot = CircleGlyph(3)
        ctx.paste(tint_mask(dot.render(), shade_color(_DOT, shade)), (x - 3, y - 3))

    def _draw_handles(self, ctx, shade: float) -> None:
        selected_handle = self._selected_handle(self._selected)
        colors: dict[Symbol, tuple[int, int, int]] = {
            self._thr_sym: THRESH_COLOR,
            self._rat_sym: RATIO_COLOR,
            self._mak_sym: MAKEUP_COLOR,
        }
        order: list[Symbol] = [self._mak_sym, self._rat_sym, self._thr_sym]
        if selected_handle is not None:
            order.remove(selected_handle)
            order.append(selected_handle)
        for sym in order:
            pos = self._handles.get(sym)
            if pos is None:
                continue
            paint_circle_handle(
                ctx,
                pos[0],
                pos[1],
                shade_color(colors[sym], shade),
                sym == selected_handle,
            )

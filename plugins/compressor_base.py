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
import math
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from common.contexts import (
    BindingDecl,
    ContextKind,
    ContextRef,
    ControlClass,
    ControlRef,
    EventKind,
    ParamEffect,
    SelectionEditEffect,
)
from common.parameter import Parameter, Symbol, Type
from common.parameter_editing import EditContext
from modalapi.plugin import Plugin
from pistomp.compmeter.client import GrMeterClient
from pistomp.controller import ControlType
from pistomp.input.dispatch import resolve_local
from plugins.fullscreen import FullscreenPluginPanel
from plugins.layouts.compressor_laws import TransferCurve
from plugins.layouts.compressor_rows import CompressorRow, CompressorRowsWidget
from plugins.layouts.compressor_spec import CompressorSpec
from plugins.layouts.gr_readout import GrReadoutWidget
from plugins.layouts.readout_bar import ReadoutBar
from plugins.layouts.transfer_graph import TransferGraphWidget
from uilib.box import Box
from uilib.config import Config
from uilib.glyphs.badge import BadgeGlyph


@dataclass(frozen=True)
class CompressorState(Mapping[Symbol, float]):
    _items: tuple[tuple[Symbol, float], ...]

    def __getitem__(self, key: Symbol) -> float:
        for sym, value in self._items:
            if sym == key:
                return value
        raise KeyError(key)

    def __iter__(self) -> Iterator[Symbol]:
        return (sym for sym, _ in self._items)

    def __len__(self) -> int:
        return len(self._items)


_W = 320
_STRIP_H = 22
_GRAPH_X = 4
_GRAPH_Y = 26
_GRAPH_SIDE = 172
_COL_X = 178
_COL_Y = 26
_COL_W = 142
_ROW_X = 180
_ROW_W = 138
_COL_H = 144
_GR_Y = 170
_GR_H = 28

_GR_ATTACK_S = 0.010
_GR_RELEASE_S = 0.300
_GR_PEAK_HOLD_S = 1.5
_GR_PEAK_FALL_DB_S = 20.0
_GR_IDLE_DB = 0.05
_GR_IDLE_S = 1.5


class CompressorPanel(FullscreenPluginPanel[CompressorState]):
    SPEC: CompressorSpec
    plugin: Plugin

    def snapshot_state(self) -> CompressorState:
        items: list[tuple[Symbol, float]] = []
        for sym in self._symbols:
            param = self.plugin.parameters.get(sym)
            if param is not None:
                items.append((sym, float(param.value)))
        return CompressorState(tuple(items))

    def apply_state(self, state: CompressorState) -> None:
        curve = self._sync_curve(state)
        self._graph.set_curve(curve)
        self._rows.sync()
        self._update_readout()

    def build_widgets(self) -> None:
        cfg = Config()
        strip_font = cfg.get_font("default")
        name_font = cfg.get_font("default")
        value_font = cfg.get_font("small")
        axis_font = cfg.get_font("tiny")

        core = self.SPEC.core_symbols
        extras = tuple(s for s in self.SPEC.extras if s in self.plugin.parameters and s not in core)
        self._symbols = tuple(s for s in core if s in self.plugin.parameters) + extras

        self._strip = ReadoutBar(
            box=Box.xywh(0, 0, _W, _STRIP_H),
            font=strip_font,
            parent=self,
        )
        self._graph = TransferGraphWidget(
            box=Box.xywh(_GRAPH_X, _GRAPH_Y, _GRAPH_SIDE, _GRAPH_SIDE),
            font=axis_font,
            thr_sym=self.SPEC.thr_sym,
            rat_sym=self.SPEC.rat_sym,
            mak_sym=self.SPEC.mak_sym,
            kn_sym=self.SPEC.kn_sym,
            parent=self,
        )
        self._gr_readout = GrReadoutWidget(
            box=Box.xywh(_COL_X, _GR_Y, _COL_W, _GR_H),
            font=value_font,
            parent=self,
        )
        self._rows = CompressorRowsWidget(
            box=Box.xywh(_ROW_X, _COL_Y, _ROW_W, _COL_H),
            panel=self,
            spec=self.SPEC,
            symbols=self._symbols,
            name_font=name_font,
            value_font=value_font,
            parent=self,
        )

        self._selection_badge_char: str | None = None
        self._badge_glyphs: dict[str, BadgeGlyph] = {}
        self._meter: GrMeterClient | None = None
        self._meter_attempted = False
        self._last_makeup: float | None = None
        self._gr_db: float | None = None
        self._peak_db: float | None = None
        self._peak_ts: float = 0.0
        self._last_tick_ts: float | None = None
        self._idle_since: float | None = None

        self._curve: TransferCurve = self.SPEC.law.curve(self.snapshot_state())
        self._graph.set_curve(self._curve)
        self._rows.refresh()
        self.add_sel_widget(self._rows)
        self._refresh_binding_badges()
        self._refresh_bypass_style()

    def declare_bindings(self) -> tuple[BindingDecl, ...]:
        panel_ctx = ContextRef(kind=ContextKind.PANEL, name="compressor")
        # enc3 is chassis-labeled Tweak3/Volume; rat stays bound there as a
        # deliberate, explicit override (see ContextLayer.add in common/contexts.py).
        volume_ctx = ContextRef(kind=ContextKind.PANEL, name="compressor", override_volume=True)
        return (
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=1),
                event_kind=EventKind.ROTATE,
                effects=(SelectionEditEffect(),),
                context=panel_ctx,
            ),
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=2),
                event_kind=EventKind.ROTATE,
                effects=(ParamEffect(plugin=self.plugin, symbol=self.SPEC.thr_sym),),
                context=panel_ctx,
            ),
            BindingDecl(
                control=ControlRef(cls=ControlClass.VOLUME, id=3),
                event_kind=EventKind.ROTATE,
                effects=(ParamEffect(plugin=self.plugin, symbol=self.SPEC.rat_sym),),
                context=volume_ctx,
            ),
        )

    def _present_controls(self) -> list[tuple[int, ControlClass]]:
        out: list[tuple[int, ControlClass]] = []
        for enc in self.handler.hardware.encoders:
            if enc.disabled or enc.id is None:
                continue
            if enc.type is ControlType.KNOB:
                cls = ControlClass.TWEAK
            elif enc.type is ControlType.VOLUME:
                cls = ControlClass.VOLUME
            else:
                continue
            out.append((enc.id, cls))
        return out

    def _refresh_binding_badges(self) -> None:
        super()._refresh_binding_badges()
        rows = self.declare_bindings()
        badges: dict[Symbol, str] = {}
        selection_char: str | None = None
        for cid, cls in self._present_controls():
            decl = resolve_local(rows, ControlRef(cls=cls, id=cid), EventKind.ROTATE)
            if decl is None:
                continue
            for effect in decl.effects:
                if isinstance(effect, SelectionEditEffect):
                    if selection_char is None:
                        selection_char = str(cid)
                elif isinstance(effect, ParamEffect) and isinstance(effect.symbol, str):
                    badges[Symbol(effect.symbol)] = str(cid)
        self._selection_badge_char = selection_char
        self._rows.set_badges(badges)
        self._update_readout()

    def _badge_glyph(self, char: str | None) -> BadgeGlyph | None:
        if char is None:
            return None
        glyph = self._badge_glyphs.get(char)
        if glyph is None:
            glyph = BadgeGlyph(char)
            self._badge_glyphs[char] = glyph
        return glyph

    def selection_edit_context(self, parameter: Parameter) -> EditContext:
        symbol = parameter.symbol
        return EditContext(
            parameter,
            self.handler.parameter_ui_value_commit,
            format_value=lambda value: self.SPEC.format_row(symbol, value, parameter),
            inverted=symbol in self.SPEC.inverted,
        )

    def edit_symbol(self, symbol: Symbol, rotations: int, multiplier: float = 1.0) -> bool:
        if symbol in self.SPEC.inverted:
            rotations = -rotations
        param = self.plugin.parameters.get(symbol)
        if param is None:
            return False
        if param.type in (Type.ENUMERATION, Type.TOGGLED):
            if rotations == 0:
                return False
            if param.type is Type.ENUMERATION:
                vals = [v for _, v in param.get_enum_value_list()]
            else:
                vals = [0.0, 1.0]
            if not vals:
                return False
            idx = min(range(len(vals)), key=lambda i: abs(vals[i] - param.value))
            step = 1 if rotations > 0 else -1
            new_idx = max(0, min(len(vals) - 1, idx + step * abs(rotations)))
            new_val = vals[new_idx]
            if new_val == param.value:
                return False
            self.set_param(symbol, new_val)
            return True
        return super().edit_symbol(symbol, rotations, multiplier)

    def _reset_symbol(self, symbol: Symbol) -> None:
        snap = self.plugin.pedalboard_snapshot
        if symbol not in snap or self._is_symbol_locked(self.plugin.instance_id, symbol):
            return
        self.set_param(symbol, snap[symbol])

    def _select_widget_ref(self, w) -> None:
        super()._select_widget_ref(w)
        if isinstance(w, CompressorRow):
            self._graph.set_active_symbol(w.symbol)
        else:
            self._graph.set_active_symbol(None)
        self._update_readout()

    def _update_readout(self) -> None:
        sel = self.sel_ref
        if isinstance(sel, CompressorRow):
            param = self.plugin.parameters.get(sel.symbol)
            if param is not None:
                name = self.SPEC.label(sel.symbol, param)
                value = self.SPEC.format_strip(sel.symbol, float(param.value), param)
                selection_badge = self._badge_glyph(self._selection_badge_char)
                left = (name, selection_badge, value) if selection_badge is not None else (name, value)
                self._strip.set_content(left)
                return
        self._strip.set_badge(None)
        if sel is self._btn_bypass:
            self._strip.set_message("Plugin bypassed" if self.plugin.is_bypassed() else "Bypass plugin")
        elif sel is self._btn_back:
            self._strip.set_message("Close")
        elif sel is self._btn_reset:
            self._strip.set_message("Reset to pedalboard")
        else:
            self._strip.set_message("")

    def tick(self) -> None:
        visible = self.is_top_panel()
        full = visible or self.handler.hardware.version >= 3
        if full:
            super().tick()
        else:
            # v2 cannot afford background panel redraws; the meter still runs
            # and its latest reading paints when the compressor returns to top.
            self._flush_param_queue()
            if self._model_dirty:
                self._sync_curve(self.snapshot_state())
        if self._meter is None and not self._meter_attempted:
            self._start_meter()
        if self._meter is None:
            return
        reading = self._meter.get_reading()
        if reading is None or not reading.valid:
            self._clear_gr()
            if full:
                self._graph.set_gr(None, -60.0, False)
                self._gr_readout.set_gr(None, None)
            return
        self._advance_gr(reading.gr_db)
        idle = self._is_gr_idle()
        if idle:
            self._peak_db = None
        if full:
            if idle:
                # Keep the live input dot while the numeric readout idles.
                self._graph.set_gr(0.0, reading.in_db, True)
                self._gr_readout.set_gr(None, None)
            else:
                assert self._gr_db is not None
                self._graph.set_gr(self._gr_db, reading.in_db, True)
                self._gr_readout.set_gr(self._gr_db, self._peak_db)

    def _sync_curve(self, state: CompressorState) -> TransferCurve:
        curve = self.SPEC.law.curve(state)
        self._curve = curve
        if self._meter is not None and curve.makeup_db != self._last_makeup:
            self._meter.set_makeup(curve.makeup_db)
            self._last_makeup = curve.makeup_db
        return curve

    def _advance_gr(self, gr_db: float) -> None:
        now = time.monotonic()
        if self._gr_db is None:
            self._gr_db = gr_db
            self._peak_db = gr_db
            self._peak_ts = now
        else:
            dt = 0.0 if self._last_tick_ts is None else max(0.0, now - self._last_tick_ts)
            tau = _GR_ATTACK_S if gr_db >= self._gr_db else _GR_RELEASE_S
            alpha = 1.0 - math.exp(-dt / tau) if dt > 0.0 else 0.0
            self._gr_db += (gr_db - self._gr_db) * alpha
            if self._peak_db is None or self._gr_db >= self._peak_db:
                self._peak_db = self._gr_db
                self._peak_ts = now
            elif now - self._peak_ts > _GR_PEAK_HOLD_S:
                self._peak_db = max(self._gr_db, self._peak_db - _GR_PEAK_FALL_DB_S * dt)
        self._last_tick_ts = now
        if gr_db < _GR_IDLE_DB and self._gr_db < _GR_IDLE_DB:
            self._idle_since = now if self._idle_since is None else self._idle_since
        else:
            self._idle_since = None

    def _is_gr_idle(self) -> bool:
        return (
            self._idle_since is not None
            and self._gr_db is not None
            and self._gr_db < _GR_IDLE_DB
            and time.monotonic() - self._idle_since >= _GR_IDLE_S
        )

    def _clear_gr(self) -> None:
        self._gr_db = None
        self._peak_db = None
        self._last_tick_ts = None
        self._idle_since = None

    def _refresh_bypass_style(self) -> None:
        super()._refresh_bypass_style()
        bypassed = self.plugin.is_bypassed()
        self._graph.set_bypassed(bypassed)
        self._gr_readout.set_bypassed(bypassed)
        self._rows.set_bypassed(bypassed)
        self._strip.set_bypassed(bypassed)

    def destroy(self) -> None:
        self._stop_meter()
        super().destroy()

    def _start_meter(self) -> None:
        self._meter_attempted = True
        n = self.plugin.instance_number
        if n is None:
            return
        try:
            meter = GrMeterClient()
            in_port = f"effect_{n}:{self.SPEC.in_audio_sym}"
            out_port = f"effect_{n}:{self.SPEC.out_audio_sym}"
            meter.start(in_port, out_port, self._curve.makeup_db)
            self._meter = meter
            self._last_makeup = self._curve.makeup_db
        except Exception as exc:
            logging.warning("compressor GR meter failed to start: %s", exc)
            self._meter = None

    def _stop_meter(self) -> None:
        if self._meter is not None:
            try:
                self._meter.stop()
            except Exception:
                pass
            self._meter = None

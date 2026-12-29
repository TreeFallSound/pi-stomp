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

import functools
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

import numpy as np
import pygame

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
from common.param_roles import ParamRole
from common.parameter import Parameter, Symbol
from modalapi.sync import SyncMode
from pistomp.metronome.service import LEVEL_RANGE as METRONOME_LEVEL_RANGE
from plugins.audio_midi.equalizer import GlobalEqPanel
from plugins.audio_midi.source import METRONOME_LEVEL, AudioMidiParamSource
from plugins.chrome import BTN_GAP, BTN_H
from plugins.eq.curve import GRAPH_W, CurveCache, EqState, db_to_y_float
from plugins.eq.parametric import DB_MAX, read_eq_state
from plugins.fil4.band_spec import BAND_SPECS
from plugins.layouts.arc_knob import ArcKnobWidget
from plugins.modal_dialog import ModalDialog
from uilib.arc_dial import DialVariant
from uilib.box import Box
from uilib.config import Config
from uilib.footer import FooterRule
from uilib.glyphs.badge import BadgeGlyph
from uilib.glyphs.bar import READOUT_COLOR, TRACK_COLOR, paint_bar
from uilib.glyphs.circle_handle import paint_circle_handle
from uilib.glyphs.curve import paint_curve
from uilib.misc import INACTIVE_SHADE, InputEvent, color_for_param, get_text_size, shade_color
from uilib.text import Button
from uilib.widget import Widget

if TYPE_CHECKING:
    from modalapi.modhandler import Modhandler

# ── layout (within the body, after footer) ───────────────────────────────────

_MARGIN = 4  # top/left/right inset for the arc column and the rows
_W = 288  # AudioMidiPanel.WIN_W
_ARC_COL_W = 69  # right column for the two arc dials (dial_box_size r=26)
_ARC_COL_X = _W - _MARGIN - _ARC_COL_W
_ARC_RADIUS = 26
_ARC_H = 78
_ARC_GAP = 8  # extra spacing between the two arc-rings
_ARC_IN_Y = _MARGIN
_ARC_OUT_Y = _ARC_IN_Y + _ARC_H + _ARC_GAP

_ROWS_X = _MARGIN
_ROWS_Y = 2
_ROWS_W = _ARC_COL_X - 2 * _MARGIN
_ROW_H = 24  # matches parameter_window's plugin-menu row height
_ROW_PAD = 5
_EQ_ROW_H = 3 * _ROW_H
_BAR_LEN = 56
_BAR_THICK = 3
_BAR_GAP = 9  # between the bar and the widest value

# ── the EQ preview: the full EQ's graph, a quarter as high ───────────────────

_CURVE_W = _ROWS_W - 2 * _ROW_PAD
_CURVE_H = 43
_CURVE_BOX = Box.xywh(_ROW_PAD, _ROW_H, _CURVE_W, _CURVE_H)
_GRID_ROWS = tuple(range(0, _CURVE_H, 7))  # every 6 dB
_GRID_COLS = tuple(round(i * (_CURVE_W - 1) / 8) for i in range(9))
_GRID_COLOR = (30, 30, 30)
_CURVE_COLOR = (119, 200, 230)
_FILL_ALPHA = 71  # of 255; the grid shows through

_BADGE_TWEAK2 = BadgeGlyph("2")
_BADGE_TWEAK3 = BadgeGlyph("3")

_IN_COLOR = (120, 150, 255)
_OUT_COLOR = (255, 191, 63)
_BTN_MUTE_ACTIVE_COLOR = (140, 50, 0)  # matches pistomp/tuner/panel.py
NAME_COLOR = (255, 255, 255)

_CLOCK_NAMES = {SyncMode.INTERNAL: "Internal", SyncMode.LINK: "Ableton Link", SyncMode.MIDI_CLOCK_SLAVE: "MIDI Clock"}


def _fmt_vol(value: float) -> tuple[str, str]:
    return f"{value:+.1f}", "dB"


def _fmt_click_level(value: float) -> str:
    return f"{value:+.0f}dB"


@dataclass(frozen=True)
class AudioMidiState:
    in_gain: float
    out_vol: float
    click_level: float
    equalizer: EqState
    equalizer_on: bool


# ── rows ─────────────────────────────────────────────────────────────────────


class _Row(Widget):
    """A name and its value. ``symbol_for`` returns None, so Tweak1 does nothing on it."""

    def __init__(self, *, box: Box, name: str, action: Callable[[InputEvent], bool], parent: Widget) -> None:
        super().__init__(box=box, parent=parent, action=action)
        self._row_action = action
        self._name = name
        self._value = ""
        self._on = True
        self._name_font = Config().get_font("default")
        self._value_font = Config().get_font("small")

    def show_value(self, value: str, *, on: bool = True) -> None:
        if (value, on) == (self._value, self._on):
            return
        self._value = value
        self._on = on
        self.refresh()

    def symbol_for(self, role: ParamRole) -> Symbol | None:  # noqa: ARG002
        return None

    def input_event(self, event) -> bool:  # type: ignore[override]
        return self._row_action(event)

    @property
    def _shade(self) -> float:
        return 1.0 if self._on else INACTIVE_SHADE

    def _draw(self, ctx) -> None:
        for text, font, color, right in (
            (self._name, self._name_font, NAME_COLOR, False),
            (self._value, self._value_font, READOUT_COLOR, True),
        ):
            w, _ = get_text_size(text, font)
            _, line_h = get_text_size("", font)
            x = ctx.width - _ROW_PAD - w if right else _ROW_PAD
            ctx.draw_text((x, (_ROW_H - line_h) // 2), text, fill=shade_color(color, self._shade), font=font)


class _EqualizerRow(_Row):
    """The value is On or Off; below it, the curve, over a grid while the EQ is on."""

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._cache = CurveCache()
        self._state: Optional[EqState] = None
        self._ys = np.zeros(_CURVE_W)
        self._base_y = 0

    def show_curve(self, state: EqState) -> None:
        if state == self._state:
            return
        self._state = state
        curve_db = self._cache.compute(BAND_SPECS, state)
        columns = np.interp(np.linspace(0, GRAPH_W - 1, _CURVE_W), np.arange(GRAPH_W), curve_db)
        self._ys = db_to_y_float(columns, 0, _CURVE_H - 1, DB_MAX)
        self._base_y = round(float(db_to_y_float(np.array([state.global_gain_db]), 0, _CURVE_H - 1, DB_MAX)[0]))
        self.refresh()

    def _draw(self, ctx) -> None:
        super()._draw(ctx)
        with ctx.painting(_CURVE_BOX.offset(ctx.frame.topleft)) as graph:
            if graph.clip.is_empty():
                return
            color = shade_color(_CURVE_COLOR, self._shade)
            if self._on:
                for y in _GRID_ROWS:
                    graph.draw_line([(0, y), (_CURVE_W - 1, y)], fill=_GRID_COLOR, width=1)
                for x in _GRID_COLS:
                    graph.draw_line([(x, 0), (x, _CURVE_H - 1)], fill=_GRID_COLOR, width=1)
            tint = pygame.Surface(_CURVE_BOX.size, pygame.SRCALPHA)
            for x, y in enumerate(np.rint(self._ys).astype(int)):
                tint.fill((*color, _FILL_ALPHA), (x, min(y, self._base_y), 1, abs(y - self._base_y)))
            graph.paste(tint, (0, 0))
            paint_curve(graph, self._ys, color)


class _ClickLevelRow(_Row):
    """Tweak1 trims the click level, whether or not the metronome is on."""

    def __init__(self, *, parameter: Parameter, **kwargs) -> None:
        super().__init__(**kwargs)
        self._parameter = parameter
        self._value_w, _ = get_text_size(_fmt_click_level(METRONOME_LEVEL_RANGE[0]), self._value_font)

    def symbol_for(self, role: ParamRole) -> Symbol | None:
        return METRONOME_LEVEL if role is ParamRole.GENERIC else None

    def set_selected(self, selected: bool) -> None:
        super().set_selected(selected)
        self.refresh()

    def _draw(self, ctx) -> None:
        super()._draw(ctx)
        lo, hi = METRONOME_LEVEL_RANGE
        color = shade_color(color_for_param(self._parameter), self._shade)
        x1 = ctx.width - _ROW_PAD - self._value_w - _BAR_GAP
        x, y = paint_bar(
            ctx,
            box=Box(x1 - _BAR_LEN, 0, x1, ctx.height),
            orientation="horizontal",
            frac=(self._parameter.value - lo) / (hi - lo),
            track_color=TRACK_COLOR,
            fill_color=color if self.selected else shade_color(color, 0.55),
            thickness=_BAR_THICK,
        )
        paint_circle_handle(ctx, x, y, color, self.selected)


# ── the panel ────────────────────────────────────────────────────────────────


class AudioMidiPanel(ModalDialog[AudioMidiState]):
    """The Audio & MIDI menu surface."""

    WIN_W = _W  # narrower than the 304 plugin window — menu-idiom, not full-bleed
    WIN_H = 208

    def footer_buttons(self, btn_y: int, btn_v_margin: int) -> tuple[Button, ...]:
        w = self._win_w
        btn_w = (w - 3 * BTN_GAP) // 2
        FooterRule(width=w, btn_y=btn_y, parent=self)

        def _btn(text: str, x: int, action: Callable[..., None]) -> Button:
            return Button(
                box=Box.xywh(x, btn_y, btn_w, BTN_H),
                text=text,
                font=self._btn_font,
                v_margin=btn_v_margin,
                outline_radius=4,
                parent=self,
                action=action,
            )

        mute_btn = _btn("Mute", BTN_GAP * 2 + btn_w, lambda *_: self._on_toggle_mute())
        self._mute_btn = mute_btn
        self._apply_mute_style()
        return (
            _btn("Back", BTN_GAP, lambda *_: self._on_dismiss()),
            mute_btn,
        )

    def title_text(self) -> str:
        return "Audio & MIDI"

    def scheme(self):
        return None  # default dialog scheme — menu-idiom, not plugin-coloured

    def __init__(self, *, handler: "Modhandler", on_dismiss: Callable[[], None]) -> None:
        self._handler: Modhandler = handler
        self._equalizer = handler.equalizer_plugin
        self._in_arc: Optional[ArcKnobWidget] = None
        self._out_arc: Optional[ArcKnobWidget] = None
        self._mute_btn: Optional[Button] = None
        self._unsub_equalizer: Optional[Callable[[], None]] = None
        source = AudioMidiParamSource(
            handler.audiocard,
            handler.hardware,
            metronome_level_db=handler.metronome.level_db,
            set_metronome_level=handler.metronome.set_level,
        )
        super().__init__(
            plugin=source,  # type: ignore[arg-type]  # ParamSource, not Plugin
            handler=handler,
            on_dismiss=on_dismiss,
            badge_fn=None,
        )
        self.sel_widget(self._eq_row)

    def _start_observing(self) -> None:
        super()._start_observing()
        self._unsub_equalizer = self._equalizer.subscribe(self._on_param_changed)

    # ── PluginPanel behaviour contract ─────────────────────────────────────

    def _level(self, symbol: str | None) -> float:
        p = self.plugin.parameters.get(Symbol(symbol)) if symbol is not None else None
        return float(p.value) if p is not None else 0.0

    def snapshot_state(self) -> AudioMidiState:
        ac = self._handler.audiocard
        parameters = self._equalizer.parameters
        return AudioMidiState(
            in_gain=self._level(ac.CAPTURE_VOLUME),
            out_vol=self._level(ac.MASTER),
            click_level=self._level(METRONOME_LEVEL),
            equalizer=read_eq_state(parameters, BAND_SPECS, parameters[Symbol("gain")].value),
            equalizer_on=not self._equalizer.is_bypassed(),
        )

    def apply_state(self, state: AudioMidiState) -> None:
        self._state = state
        if self._in_arc is not None:
            self._in_arc.set_value(state.in_gain)
        if self._out_arc is not None:
            self._out_arc.set_value(state.out_vol)
        self._eq_row.show_value("On" if state.equalizer_on else "Off", on=state.equalizer_on)
        self._eq_row.show_curve(state.equalizer)
        self._show_services()

    def tick(self) -> None:
        super().tick()
        self._show_services()

    def _show_services(self) -> None:
        """Footswitches, MOD-UI and other clocks change these too, so read them on every tick."""
        handler = self._handler
        metronome_on = handler.metronome.enabled
        self._clock_row.show_value(_CLOCK_NAMES[handler.sync_mode])
        self._transport_row.show_value("Playing" if handler.transport_rolling else "Stopped")
        self._metronome_row.show_value("On" if metronome_on else "Off", on=metronome_on)
        self._click_level_row.show_value(_fmt_click_level(self._state.click_level), on=metronome_on)

    def build_widgets(self) -> None:
        self._build_rows()
        self._build_arcs()
        self.apply_state(self.snapshot_state())

    def _build_rows(self) -> None:
        cb = self.content_box
        x, y = cb.x0 + _ROWS_X, cb.y0 + _ROWS_Y
        self._eq_row = _EqualizerRow(
            box=Box.xywh(x, y, _ROWS_W, _EQ_ROW_H), name="Equalizer", action=self._on_eq_row, parent=self
        )
        y += _EQ_ROW_H

        def _box(index: int) -> Box:
            return Box.xywh(x, y + index * _ROW_H, _ROWS_W, _ROW_H)

        self._clock_row = _Row(box=_box(0), name="Clock Source", action=self._on_clock_row, parent=self)
        self._transport_row = _Row(box=_box(1), name="Transport", action=self._on_transport_row, parent=self)
        self._metronome_row = _Row(box=_box(2), name="Metronome", action=self._on_metronome_row, parent=self)
        self._click_level_row = _ClickLevelRow(
            box=_box(3),
            name="Click Level",
            action=self._on_click_level_row,
            parent=self,
            parameter=self.plugin.parameters[METRONOME_LEVEL],
        )
        for row in (
            self._eq_row,
            self._clock_row,
            self._transport_row,
            self._metronome_row,
            self._click_level_row,
        ):
            self.add_sel_widget(row)

    def _build_arcs(self) -> None:
        cb = self.content_box
        ac = self._handler.audiocard
        arc = functools.partial(
            ArcKnobWidget, formatter=_fmt_vol, radius=_ARC_RADIUS, panel=self, parent=self, variant=DialVariant.MEDIUM
        )
        if ac.CAPTURE_VOLUME is not None:
            self._in_arc = arc(
                box=Box.xywh(cb.x0 + _ARC_COL_X, cb.y0 + _ARC_IN_Y, _ARC_COL_W, _ARC_H),
                symbol=Symbol(ac.CAPTURE_VOLUME),
                label="IN",
                color=_IN_COLOR,
                minimum=-19.75,
                maximum=12.0,
            )
            self._in_arc.set_badge(_BADGE_TWEAK2)
            self.add_sel_widget(self._in_arc)
        if ac.MASTER is not None:
            self._out_arc = arc(
                box=Box.xywh(cb.x0 + _ARC_COL_X, cb.y0 + _ARC_OUT_Y, _ARC_COL_W, _ARC_H),
                symbol=Symbol(ac.MASTER),
                label="OUT",
                color=_OUT_COLOR,
                minimum=-25.75,
                maximum=6.0,
            )
            self._out_arc.set_badge(_BADGE_TWEAK3)
            self.add_sel_widget(self._out_arc)

    # ── declared bindings ───────────────────────────────────────────────────

    def declare_bindings(self) -> tuple[BindingDecl, ...]:
        ctx = ContextRef(kind=ContextKind.PANEL, name="audio_midi")
        ac = self._handler.audiocard
        rows: list[BindingDecl] = [
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=1),
                event_kind=EventKind.ROTATE,
                effects=(SelectionEditEffect(role=ParamRole.GENERIC),),
                context=ctx,
            ),
        ]
        for control_id, symbol in ((2, ac.CAPTURE_VOLUME), (3, ac.MASTER)):
            if symbol is not None:
                rows.append(
                    BindingDecl(
                        control=ControlRef(cls=ControlClass.TWEAK, id=control_id),
                        event_kind=EventKind.ROTATE,
                        effects=(ParamEffect(plugin=self.plugin, symbol=Symbol(symbol)),),
                        context=ctx,
                    )
                )
        return tuple(rows)

    def _send_param(self, symbol: Symbol, value: float) -> None:
        # The card is the single writer, so the ALSA write is the send and there
        # is nothing to refuse. Riding the tick keeps alsactl off every detent.
        self.plugin.set_param_value(symbol, value)

    # ── row actions ──────────────────────────────────────────────────────────

    def _on_eq_row(self, event: InputEvent) -> bool:
        if event == InputEvent.CLICK:
            lcd = self._handler.lcd
            panel = GlobalEqPanel(
                plugin=self._equalizer,
                handler=self._handler,
                on_dismiss=lambda: lcd._dismiss_panel(GlobalEqPanel),
                on_save=self._handler.save_equalizer,
            )
            lcd.pstack.push_panel(panel)
            return True
        if event == InputEvent.LONG_CLICK:
            self._handler.toggle_plugin_bypass(self._equalizer)
            self.apply_state(self.snapshot_state())
            return True
        return False

    def _on_clock_row(self, event: InputEvent) -> bool:
        if event != InputEvent.CLICK:
            return False
        current = self._handler.sync_mode
        items = [
            (name, self._handler.set_sync_mode, mode, current is mode)
            for name, mode in (
                ("Internal", SyncMode.INTERNAL),
                ("Ableton Link", SyncMode.LINK),
                ("MIDI Clock Slave", SyncMode.MIDI_CLOCK_SLAVE),
            )
        ]
        self._handler.lcd.draw_selection_menu(items, "Clock Source", auto_dismiss=True)
        return True

    def _on_transport_row(self, event: InputEvent) -> bool:
        if event != InputEvent.CLICK:
            return False
        self._handler.set_transport_rolling(not self._handler.transport_rolling)
        self._show_services()
        return True

    def _on_metronome_row(self, event: InputEvent) -> bool:
        if event != InputEvent.CLICK:
            return False
        self._handler.metronome.toggle()
        self._show_services()
        return True

    def _on_click_level_row(self, event: InputEvent) -> bool:
        if event != InputEvent.CLICK:
            return False
        return self.open_selection_dialog(self.plugin.parameters[METRONOME_LEVEL])

    # ── parameter dialogs opened from NAV ─────────────────────────────────────

    def open_selection_dialog(self, parameter: Parameter) -> bool:
        def _commit(symbol: str, value: float) -> None:
            self.plugin.set_param_value(Symbol(symbol), value)

        self._handler.open_audio_parameter_dialog(parameter, _commit)
        return True

    def _refresh_bypass_style(self) -> None:
        pass  # no bypass button

    def _reset_to_default(self, symbol: Symbol) -> None:
        p = self.plugin.parameters.get(symbol)
        if p is not None:
            self.set_param(symbol, p.default)

    # ── footer actions ──────────────────────────────────────────────────────

    def _apply_mute_style(self) -> None:
        # Tuner-style: label stays "Mute"; the background flags the state.
        if self._mute_btn is None:
            return
        jm = self._handler.jack_mute
        muted = jm is not None and jm.is_muted()
        self._mute_btn.set_background(_BTN_MUTE_ACTIVE_COLOR if muted else (0, 0, 0))

    def _on_toggle_mute(self) -> None:
        jm = self._handler.jack_mute
        if jm is None:
            return
        if jm.is_muted():
            jm.unmute()
        else:
            jm.mute()
        self._apply_mute_style()
        if self._mute_btn is not None:
            self._mute_btn.refresh()
        # Keep the home-screen tile in sync — the panel covers the tile while
        # open, but the next dismiss must show the post-toggle state.
        self._handler.lcd.update_audio_midi_tile()

    def destroy(self) -> None:
        self._handler.metronome.store_level()
        if self._unsub_equalizer is not None:
            self._unsub_equalizer()
            self._unsub_equalizer = None
        super().destroy()

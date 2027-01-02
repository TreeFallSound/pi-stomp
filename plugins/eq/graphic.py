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

"""Graphic EQ panel — vertical bar visualization.

``GraphicEqPanel`` is the abstract base; subclasses provide band specs via
``build_band_specs()``. ``BarWidget`` renders a 4 px wide track + fill bar
per band, centered in equal-width columns, with a coloured selection handle.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional

from common.contexts import (
    BindingDecl,
    ContextKind,
    ContextRef,
    ControlClass,
    ControlRef,
    EventKind,
    NoneEffect,
    SelectionEditEffect,
)
from common.param_roles import ParamRole
from common.parameter import Symbol
from common.parameter_editing import ParameterSteps, effective_multiplier, resolution
from plugins.fullscreen import FullscreenPluginPanel
from plugins.eq.band_spec import GraphicBandSpec
from plugins.eq.parametric import _fmt_freq as _fmt_freq_long
from uilib.glyphs.circle_handle import paint_circle_handle
from uilib.box import Box
from uilib.config import Config
from uilib.glyphs.badge import BadgeGlyph
from uilib.glyphs.bar import FILL_ACTIVE, FILL_INACTIVE, READOUT_COLOR, TRACK_COLOR, paint_bar
from uilib.misc import INACTIVE_SHADE, InputEvent, get_text_size
from uilib.widget import Widget
from modalapi.plugin import Plugin

# ── layout constants ────────────────────────────────────────────────────────

_W = 320
_H = 240

VISIBLE_BANDS = 10
COL_W = _W // VISIBLE_BANDS  # 32 px per column
BAR_W = 3  # track + fill width (matches node diameter)

READOUT_H = 22
FREQ_LABEL_H = 14
BAR_Y0 = 7  # bars start 7px from widget top (halo clearance from readout)
BAR_Y1 = 164  # bar area ends 8px before freq labels (halo clearance)
BAR_H = BAR_Y1 - BAR_Y0  # 157
FREQ_LABEL_Y = BAR_Y1 + 8  # 172 — 7px halo + 1px padding below bars
WIDGET_H = FREQ_LABEL_Y + FREQ_LABEL_H  # 186 — includes freq labels

# ── colours ──────────────────────────────────────────────────────────────────

BG_BLACK = (0, 0, 0)
FREQ_LABEL_COLOR = (110, 110, 110)

# enc1 is always SelectionEditEffect here — badge lives in the readout, not
# on any bar, since the dense 32px columns have no room for it.
_BADGE_TWEAK1 = BadgeGlyph("1")
_BADGE_GAP = 3


# ── label helpers ────────────────────────────────────────────────────────────


def _fmt_freq(hz: float) -> str:
    """Format a frequency as ≤3 chars."""
    if hz >= 10_000:
        return f"{int(round(hz / 1000))}k"
    if hz >= 1_000:
        v = hz / 1000.0
        return f"{v:.3g}k"
    return f"{int(round(hz))}"


def _fmt_db(db: float) -> str:
    """Format a dB value as ≤3 chars (e.g. +6, -12, 0)."""
    v = int(round(db))
    if v == 0:
        return "0"
    return f"{v:+d}"


# ── coordinate helper ────────────────────────────────────────────────────────


def _gain_to_y(gain: float, band: GraphicBandSpec) -> int:
    """Map gain_db to a pixel row; gain_min → BAR_Y1 (bottom), gain_max → BAR_Y0 (top)."""
    span = band.gain_max - band.gain_min
    if span <= 0:
        return BAR_Y1
    norm = (gain - band.gain_min) / span
    norm = max(0.0, min(1.0, norm))
    return int(BAR_Y1 - norm * BAR_H)


# ── palette helper ──────────────────────────────────────────────────────────


def _graphic_palette(n: int) -> list[tuple[int, int, int]]:
    """Generate *n* RGB colours sweeping hue 0°→300°."""
    import colorsys

    out: list[tuple[int, int, int]] = []
    for i in range(n):
        hue = (i / max(n - 1, 1)) * 300.0 / 360.0
        r, g, b = colorsys.hsv_to_rgb(hue, 0.8, 0.9)
        out.append((int(r * 255), int(g * 255), int(b * 255)))
    return out


# ── BarWidget ────────────────────────────────────────────────────────────────


class BarWidget(Widget):
    """3 px-wide track+fill bars for graphic EQs, 10 bands visible at once.

    Each column is COL_W pixels wide. The track and fill bar are BAR_W=3 px,
    centred in the column. A coloured handle sits at the fill's top edge for
    the selected band. Bands scroll horizontally as selection moves.
    """

    def __init__(
        self,
        box: Box,
        bands: Sequence[GraphicBandSpec],
        font,
        **kwargs,
    ) -> None:
        kwargs.setdefault("bkgnd_color", BG_BLACK)
        super().__init__(box=box, **kwargs)
        self._bands = bands
        self._font = font
        self._state: Optional[GraphicEqState] = None
        self._selected_band: Optional[str] = None
        self._bypassed: bool = False
        self._first_visible: int = 0

    @property
    def first_visible(self) -> int:
        return self._first_visible

    def set_first_visible(self, n: int) -> None:
        n = max(0, min(n, max(0, len(self._bands) - VISIBLE_BANDS)))
        if n != self._first_visible:
            self._first_visible = n
            self.refresh()

    def set_state(self, state: GraphicEqState) -> None:
        self._state = state
        self.refresh()

    def set_selected(self, band_name: Optional[str]) -> None:  # type: ignore[override]
        if band_name == self._selected_band:
            return
        self._selected_band = band_name
        self.refresh()

    def set_bypassed(self, bypassed: bool) -> None:
        if self._bypassed == bypassed:
            return
        self._bypassed = bypassed
        self.refresh()

    # ── paint ───────────────────────────────────────────────────────────────

    def _draw_erase(self, ctx) -> None:
        pass

    def _draw(self, ctx) -> None:
        # TODO: a Tweak1 detent redraws every visible band's full-height
        # track+fill even though only the selected column's fill length moved.
        # Dirty just the edited column (and the old/new node halo rows) and skip
        # untouched bars — this repaints on every 10ms tick while spinning.
        ctx.draw_rectangle(ctx.dirty_bounds, fill=BG_BLACK)

        if self._state is None:
            return

        shade = INACTIVE_SHADE if self._bypassed else 1.0
        fv = self._first_visible
        visible = self._bands[fv : fv + VISIBLE_BANDS]

        # 0 dB reference line — faint grey across full width
        zero_y = _gain_to_y(0.0, visible[0]) if visible else BAR_Y0
        ctx.draw_line(
            [(ctx.dirty_bounds.x0, zero_y), (ctx.dirty_bounds.x1 - 1, zero_y)],
            fill=(60, 60, 60),
            width=1,
        )

        for col, band in enumerate(visible):
            cx = col * COL_W + COL_W // 2

            p = self._state.bands.get(band.name)

            is_sel = band.name == self._selected_band
            fill_color: tuple[int, int, int] = FILL_ACTIVE if is_sel else FILL_INACTIVE
            if shade < 1.0:
                fill_color = tuple(int(c * shade) for c in fill_color)  # type: ignore[assignment]

            span = band.gain_max - band.gain_min
            if p is None:
                frac = 0.0
            else:
                gain = p.gain_db if p.enabled else band.gain_min
                frac = 0.0 if span <= 0 else (gain - band.gain_min) / span

            bar_x = cx - BAR_W // 2
            _, gain_y = paint_bar(
                ctx,
                box=Box(bar_x, BAR_Y0, bar_x + BAR_W, BAR_Y1),
                orientation="vertical",
                frac=frac,
                track_color=TRACK_COLOR,
                fill_color=fill_color,
                thickness=BAR_W,
            )

            if p is None:
                continue

            # Node — same circle style as parametric EQ
            node_color: tuple[int, int, int] = band.color
            if shade < 1.0:
                node_color = tuple(int(c * shade) for c in node_color)  # type: ignore[assignment]
            paint_circle_handle(ctx, cx, gain_y, node_color, is_sel)

            # Frequency label — below bars, above chrome
            if self._font is not None:
                label = _fmt_freq(band.freq_hz)
                tw, th = get_text_size(label, self._font)
                tx = cx - tw // 2
                ctx.draw_text((tx, FREQ_LABEL_Y), label, fill=FREQ_LABEL_COLOR, font=self._font)


# ── ReadoutWidget ────────────────────────────────────────────────────────────


class GraphicReadoutWidget(Widget):
    """Top-bar with band-number / frequency / dB, left/center/right aligned."""

    def __init__(self, box: Box, font, **kwargs) -> None:
        kwargs.setdefault("bkgnd_color", BG_BLACK)
        super().__init__(box=box, **kwargs)
        self._font = font
        self._band_idx: int = 0
        self._band_total: int = 0
        self._freq: str = ""
        self._gain: str = ""
        self._message: Optional[str] = None

    def set_fields(self, band_idx: int, band_total: int, freq: str, gain: str) -> None:
        if (
            self._message is None
            and band_idx == self._band_idx
            and band_total == self._band_total
            and freq == self._freq
            and gain == self._gain
        ):
            return
        self._band_idx = band_idx
        self._band_total = band_total
        self._freq = freq
        self._gain = gain
        self._message = None
        self.refresh()

    def set_message(self, text: str) -> None:
        if self._message == text:
            return
        self._message = text
        self.refresh()

    def _draw_erase(self, ctx) -> None:
        ctx.draw_rectangle(ctx.bounds, fill=BG_BLACK)

    def _draw(self, ctx) -> None:
        if self._message is not None:
            ctx.draw_text((6, 1), self._message, fill=READOUT_COLOR, font=self._font)
            return
        # Left: badge (if any, drawn by `_draw_badge`) + band number
        band_x = 6
        if self._badge is not None:
            band_x += self._badge.width + _BADGE_GAP
        band_str = f"Band {self._band_idx + 1}/{self._band_total}"
        ctx.draw_text((band_x, 1), band_str, fill=READOUT_COLOR, font=self._font)
        # Center: frequency
        if self._freq:
            tw, _ = get_text_size(self._freq, self._font)
            ctx.draw_text((_W // 2 - tw // 2, 1), self._freq, fill=READOUT_COLOR, font=self._font)
        # Right: gain
        if self._gain:
            tw, _ = get_text_size(self._gain, self._font)
            ctx.draw_text((_W - 6 - tw, 1), self._gain, fill=READOUT_COLOR, font=self._font)

    def _draw_badge(self, ctx) -> None:
        """enc1 badge for the selected band — see `_BADGE_TWEAK1`. Suppressed
        while a message occupies the strip (no band selected)."""
        if self._badge is None or self._message is not None:
            return
        by = (ctx.height - self._badge.height) // 2
        ctx.paste(self._badge.render(), (6, by))


# ── GraphicEqState ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class GraphicBandParams:
    enabled: bool
    gain_db: float = 0.0


@dataclass(frozen=True)
class GraphicEqState:
    """State for graphic EQ panels — gain per band."""

    plugin_enabled: bool
    bands: dict[str, GraphicBandParams]  # keyed by GraphicBandSpec.name


# ── GraphicBandSelectable ────────────────────────────────────────────────────


class GraphicBandSelectable(Widget):
    """Nav-cycle target for graphic EQ bands.

    CLICK is a no-op (returns False so the event falls through).
    LONG_CLICK resets the band to the pedalboard snapshot.
    """

    def __init__(self, panel: GraphicEqPanel, band: GraphicBandSpec) -> None:
        super().__init__(box=Box.xywh(0, 0, 1, 1), parent=panel, visible=True)
        self._panel: GraphicEqPanel = panel
        self.band = band

    def set_selected(self, selected: bool) -> None:  # type: ignore[override]
        self.selected = selected

    def input_event(self, event) -> bool:  # type: ignore[override]
        if event == InputEvent.LONG_CLICK:
            self._panel._reset_band_gain(self.band)
            return True
        return False

    def scroll_into_view(self) -> bool:
        return False

    def _draw(self, ctx) -> None:
        pass

    def _draw_erase(self, ctx) -> None:
        pass

    def _draw_selection(self, ctx) -> None:
        pass

    def symbol_for(self, role: ParamRole) -> Symbol | None:
        return self.band.gain_sym if role in (ParamRole.GAIN_DB, ParamRole.GENERIC) else None


# ── GraphicEqPanel (ABC) ─────────────────────────────────────────────────────


class GraphicEqPanel(FullscreenPluginPanel[GraphicEqState]):
    """Abstract base for graphic EQ panels.

    Subclasses provide ``build_band_specs()`` returning the list of
    ``GraphicBandSpec`` for this plugin.
    """

    plugin: Plugin  # narrowing: graphic EQ panels are always Plugin panels

    # ── subclass contract ──────────────────────────────────────────────────

    def build_band_specs(self) -> Sequence[GraphicBandSpec]:
        raise NotImplementedError

    # ── PluginPanel subclass contract ────────────────────────────────────────

    def snapshot_state(self) -> GraphicEqState:
        params = self.plugin.parameters

        def _val(symbol: Symbol, default: float) -> float:
            p = params.get(symbol)
            return float(p.value) if p is not None else default

        bands: dict[str, GraphicBandParams] = {}
        for band in self.bands:
            bands[band.name] = GraphicBandParams(
                enabled=True,
                gain_db=_val(band.gain_sym, 0.0),
            )
        return GraphicEqState(
            plugin_enabled=bool(_val(Symbol("enable"), 1.0)),
            bands=bands,
        )

    def apply_state(self, state: GraphicEqState) -> None:
        self._state = state
        self._bar_widget.set_state(state)
        self._update_readout()

    def build_widgets(self) -> None:
        self.bands = self.build_band_specs()
        self._state = self.snapshot_state()
        cfg = Config()
        font = cfg.get_font("tiny")
        btn_font = cfg.get_font("default")

        self._readout = GraphicReadoutWidget(
            box=Box.xywh(0, 0, _W, READOUT_H),
            font=btn_font,
            parent=self,
        )
        self._bar_widget = BarWidget(
            box=Box.xywh(0, READOUT_H, _W, WIDGET_H),
            bands=self.bands,
            font=font,
            parent=self,
        )

        self._band_sels: dict[str, GraphicBandSelectable] = {}
        for band in self.bands:
            sel = GraphicBandSelectable(self, band)
            self._band_sels[band.name] = sel
            self.add_sel_widget(sel)

        self._bar_widget.set_bypassed(self.plugin.is_bypassed())
        self.apply_state(self.snapshot_state())
        self.sel_widget(self._band_sels[self.bands[0].name])

    def declare_bindings(self) -> tuple[BindingDecl, ...]:
        # Only gain (Tweak1) is per-band; Tweak2 absorbs. Tweak3 has no band role,
        # so it's left unclaimed and always reaches the volume encoder.
        ctx = ContextRef(kind=ContextKind.PANEL, name="graphic_eq")
        return (
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=1),
                event_kind=EventKind.ROTATE,
                effects=(SelectionEditEffect(role=ParamRole.GAIN_DB),),
                context=ctx,
            ),
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=2),
                event_kind=EventKind.ROTATE,
                effects=(NoneEffect(),),
                context=ctx,
            ),
        )

    def edit_symbol(self, symbol: Symbol, rotations: int, multiplier: float = 1.0) -> bool:
        band = self.selected_band
        if band is None or symbol != band.gain_sym:
            return super().edit_symbol(symbol, rotations, multiplier)
        p = self._state.bands[band.name]
        lv2 = self.plugin.parameters.get(symbol)
        if lv2 is None:
            return False
        steps = ParameterSteps(band.gain_min, band.gain_max, lv2.is_logarithmic, resolution(lv2))
        steps.set_value(p.gain_db)
        delta = int(round(rotations * effective_multiplier(multiplier, lv2)))
        if delta == 0:
            return False
        new_gain = steps.move(delta)
        if new_gain == p.gain_db:
            return False
        self.set_param(band.gain_sym, new_gain)
        self._replace_band(band, gain_db=new_gain)
        return True

    def _refresh_bypass_style(self) -> None:
        super()._refresh_bypass_style()
        self._bar_widget.set_bypassed(self.plugin.is_bypassed())
        self._update_readout()

    # ── state helpers ───────────────────────────────────────────────────────

    @property
    def selected_band(self) -> Optional[GraphicBandSpec]:
        if self.sel_ref is None:
            return None
        w = self.sel_ref
        return w.band if isinstance(w, GraphicBandSelectable) else None

    def _replace_band(self, band: GraphicBandSpec, **changes) -> None:
        old = self._state.bands[band.name]
        new = type(old)(**{**old.__dict__, **changes})
        new_bands = dict(self._state.bands)
        new_bands[band.name] = new
        self._state = type(self._state)(
            plugin_enabled=self._state.plugin_enabled,
            bands=new_bands,
        )
        self._bar_widget.set_state(self._state)
        self._update_readout()

    def _update_readout(self) -> None:
        sel_w = self.sel_ref
        if isinstance(sel_w, GraphicBandSelectable):
            p = self._state.bands.get(sel_w.band.name)
            if p is None:
                self._readout.set_message("")
            else:
                idx = next((i for i, b in enumerate(self.bands) if b.name == sel_w.band.name), 0)
                freq = _fmt_freq_long(sel_w.band.freq_hz)
                if not p.enabled:
                    gain = "disabled"
                else:
                    gain = f"{p.gain_db:+.1f} dB"
                self._readout.set_fields(idx, len(self.bands), freq, gain)
            self._readout.set_badge(_BADGE_TWEAK1)
        elif sel_w is self._btn_bypass:
            self._readout.set_message("Plugin bypassed" if self.plugin.is_bypassed() else "Bypass plugin")
            self._readout.set_badge(None)
        elif sel_w is self._btn_back:
            self._readout.set_message("Close EQ")
            self._readout.set_badge(None)
        elif sel_w is self._btn_reset:
            self._readout.set_message("Reset to pedalboard, hold to flatten")
            self._readout.set_badge(None)
        else:
            self._readout.set_message("")
            self._readout.set_badge(None)

    def _select_widget_ref(self, w):  # type: ignore[override]
        super()._select_widget_ref(w)
        if isinstance(w, GraphicBandSelectable):
            band_name = w.band.name
            self._bar_widget.set_selected(band_name)
            # Scroll to keep selected band in view
            idx = next((i for i, b in enumerate(self.bands) if b.name == band_name), 0)
            fv = self._bar_widget.first_visible
            if idx < fv:
                self._bar_widget.set_first_visible(idx)
            elif idx >= fv + VISIBLE_BANDS:
                self._bar_widget.set_first_visible(idx - VISIBLE_BANDS + 1)
        else:
            self._bar_widget.set_selected(None)
        self._update_readout()

    def _on_reset_held(self) -> None:
        self._set_unlocked(self.plugin, {band.gain_sym: 0.0 for band in self.bands})

    # ── band-selectable callbacks ───────────────────────────────────────────

    def _reset_band_gain(self, band: GraphicBandSpec) -> None:
        """Reset the band's gain to 0 dB."""
        p = self._state.bands.get(band.name)
        if p is None or p.gain_db == 0.0:
            return
        self.set_param(band.gain_sym, 0.0)
        self._replace_band(band, gain_db=0.0)

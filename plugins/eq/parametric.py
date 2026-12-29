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

"""Abstract parametric EQ panel — frequency-response curve visualization.

Subclasses provide band specs via ``build_band_specs()``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Optional

import numpy as np
import pygame

from common.contexts import (
    BindingDecl,
    ContextKind,
    ContextRef,
    ControlClass,
    ControlRef,
    EventKind,
    SelectionEditEffect,
)
from common.param_roles import ParamRole
from common.parameter import Parameter, Symbol
from common.parameter_editing import EditContext, ParameterSteps, effective_multiplier, resolution
from plugins.fullscreen import FullscreenPluginPanel
from plugins.eq.band_spec import BandSpec
from plugins.eq.filters import as_q
from plugins.eq.curve import (
    GRAPH_W,
    BandParams,
    CurveCache,
    EqState,
    db_to_y,
    db_to_y_float,
    freq_to_x,
)
from uilib.box import Box
from uilib.config import Config
from uilib.glyphs.badge import BadgeGlyph
from uilib.glyphs.circle_handle import HALO_COLOR, HALO_R, paint_circle_handle
from uilib.glyphs.curve import CURVE_BLEED, paint_curve, paint_curve_smear, smear_end
from uilib.misc import INACTIVE_SHADE, InputEvent, get_text_size, shade_color
from uilib.widget import Widget
from modalapi.plugin import Plugin

# Type alias for the per-band geometry we cache for diff-paint
# (image_x, image_y, color_rgb, enabled).
_NodePos = tuple[int, int, tuple[int, int, int], bool]


# ── layout constants ────────────────────────────────────────────────────────

_W = 320
_H = 240

READOUT_Y0 = 0
READOUT_Y1 = 22

GRAPH_Y0 = 22
GRAPH_Y1 = 200
GRAPH_H = GRAPH_Y1 - GRAPH_Y0

DB_MAX = 18.0

# ── colours ──────────────────────────────────────────────────────────────────

BG_BLACK = (0, 0, 0)
GRID_DIM = (45, 45, 45)
GAIN_LINE_COLOR = (140, 140, 140)
CURVE_COLOR = (220, 220, 220)
READOUT_COLOR = (200, 200, 200)


SMEAR_ALPHA = 0.65
SMEAR_LENGTH_MAX = 60


# ── grid helpers ─────────────────────────────────────────────────────────────

_FREQ_MAJOR_STEP_PX = 80
_FREQ_MINOR_STEP_PX = 40
_DB_GRID = (-18.0, -12.0, -6.0, 0.0, 6.0, 12.0, 18.0)


def _x_to_freq(x: int) -> float:
    import math as _m

    norm = x / (GRAPH_W - 1)
    log_min = _m.log10(20.0)
    log_max = _m.log10(20000.0)
    return 10.0 ** (log_min + norm * (log_max - log_min))


def _fmt_axis_freq(hz: float, with_unit: bool = False) -> str:
    if hz < 1000.0:
        s = f"{int(round(hz))}"
        return f"{s}Hz" if with_unit else s
    k = hz / 1000.0
    if k >= 10.0:
        return f"{int(round(k))}k"
    return f"{k:.1f}k"


_FREQ_MAJORS_X: tuple[int, ...] = (0,) + tuple(x for x in range(_FREQ_MAJOR_STEP_PX, GRAPH_W, _FREQ_MAJOR_STEP_PX))
_FREQ_MINORS_X: tuple[int, ...] = tuple(
    x for x in range(_FREQ_MINOR_STEP_PX, GRAPH_W, _FREQ_MINOR_STEP_PX) if x not in _FREQ_MAJORS_X
)
_FREQ_GRID_X: frozenset[int] = frozenset(_FREQ_MAJORS_X) | frozenset(_FREQ_MINORS_X)

_FREQ_LABELS: tuple[tuple[str, int], ...] = tuple(
    (_fmt_axis_freq(_x_to_freq(x), with_unit=(x == 0)), x) for x in sorted(_FREQ_GRID_X)
)
_DB_LABELS: tuple[tuple[str, float], ...] = (("+18dB", 18.0),)
_AXIS_LABEL_COLOR = (110, 110, 110)


def _db_to_y_scalar(db: float) -> int:
    return int(db_to_y(np.array([db]), GRAPH_Y0, GRAPH_Y1, DB_MAX)[0])


_ZERO_DB_Y: int = _db_to_y_scalar(0.0)


def _render_grid() -> pygame.Surface:
    # Masks spelled out: see "Surface formats" in uilib/README.md.
    surf = pygame.Surface((GRAPH_W, GRAPH_H), depth=32, masks=(0xFF0000, 0xFF00, 0xFF, 0))
    surf.fill(BG_BLACK)
    for db in _DB_GRID:
        surf.fill(GRID_DIM, (0, _db_to_y_scalar(db) - GRAPH_Y0, GRAPH_W, 1))
    for x in _FREQ_GRID_X:
        surf.fill(GRID_DIM, (x, 0, 1, GRAPH_H))
    return surf


_GRID = _render_grid()


# ── smear (comet-tail) helpers ──────────────────────────────────────────────


def _smear_colors_for_state(state: EqState, bands: Sequence[BandSpec]) -> Optional[np.ndarray]:
    """RGB color per graph column, ease-in-out interpolated across the x
    positions of currently-enabled bands. Returns (GRAPH_W, 3) float array,
    or None if no bands are enabled (no smear)."""
    anchors: list[tuple[int, tuple[int, int, int]]] = []
    for band in bands:
        p = state.bands.get(band.name)
        if p is None or not p.enabled:
            continue
        anchors.append((int(freq_to_x(p.freq)), band.color))
    if not anchors:
        return None
    anchors.sort(key=lambda t: t[0])
    xs = np.array([a[0] for a in anchors], dtype=int)
    cs = np.array([a[1] for a in anchors], dtype=float)
    all_x = np.arange(GRAPH_W)
    if len(xs) == 1:
        out = np.broadcast_to(cs[0], (GRAPH_W, 3)).copy()
        return out
    idx = np.clip(np.searchsorted(xs, all_x, side="right"), 1, len(xs) - 1)
    x0 = xs[idx - 1]
    x1 = xs[idx]
    span = np.maximum(x1 - x0, 1)
    t = np.clip((all_x - x0) / span, 0.0, 1.0)
    t_s = t * t * (3.0 - 2.0 * t)
    out = cs[idx - 1] + (cs[idx] - cs[idx - 1]) * t_s[:, None]
    out[all_x <= xs[0]] = cs[0]
    out[all_x >= xs[-1]] = cs[-1]
    return out


def _smear_intensity_from_db(curve_db: np.ndarray) -> np.ndarray:
    return np.clip(np.abs(curve_db) / DB_MAX, 0.0, 1.0)


# ── GraphWidget ──────────────────────────────────────────────────────────────


class GraphWidget(Widget):
    """Owns the curve, grid, output-gain line and band nodes. The output gain
    carries the curve, smear and nodes up and down with its line.

    State-change setters (`set_state`, `set_selected`, `set_bypassed`) refresh
    only the box that changed; `_draw` paints from scratch, clipped to it.

    Assumes the widget spans the full panel width with image x == local x.
    """

    def __init__(
        self, box: Box, bands: Sequence[BandSpec], axis_font=None, show_axis_labels: bool = True, **kwargs
    ) -> None:
        kwargs.setdefault("bkgnd_color", BG_BLACK)
        super().__init__(box=box, **kwargs)
        self._bands = bands
        self._axis_font = axis_font
        self._show_axis_labels = show_axis_labels
        self._cache = CurveCache()
        self._state: Optional[EqState] = None
        self._selected_band: Optional[str] = None
        self._curve_y: Optional[np.ndarray] = None
        self._gain_y: int = _ZERO_DB_Y - GRAPH_Y0
        self._gain_selected: bool = False
        self._node_positions: dict[str, _NodePos] = {}
        self._bypassed: bool = False
        self._smear_colors: Optional[np.ndarray] = None
        self._smear_intensity: Optional[np.ndarray] = None

    # ── state setters (self-refresh with surgical sub-box) ──────────────────

    def set_state(self, state: EqState) -> None:
        new_curve_db = self._cache.compute(self._bands, state)
        # The last visible row, so a curve that runs off the bottom still shows.
        new_curve_y = np.minimum(db_to_y_float(new_curve_db, 0, GRAPH_H, DB_MAX), GRAPH_H - 1)
        new_nodes = self._compute_nodes(state)
        new_smear_colors = _smear_colors_for_state(state, self._bands)
        new_smear_intensity = _smear_intensity_from_db(new_curve_db - state.global_gain_db)
        new_gain_y = min(_db_to_y_scalar(state.global_gain_db) - GRAPH_Y0, GRAPH_H - 1)

        old_curve = self._curve_y
        gain_moved = new_gain_y != self._gain_y
        old_nodes = self._node_positions

        self._state = state
        self._node_positions = new_nodes

        if old_curve is None or self._smear_intensity is None:
            self._curve_y = new_curve_y
            self._smear_colors = new_smear_colors
            self._smear_intensity = new_smear_intensity
            self._gain_y = new_gain_y
            return

        dirty = self._changed_nodes_box(old_nodes, new_nodes)
        if gain_moved:
            changed = 0, GRAPH_W
            dirty = dirty.union(self._gain_line_box())
        else:
            changed = self._changed_columns(new_curve_y, new_smear_colors, new_smear_intensity)
        if changed is not None:
            x0, x1 = changed
            dirty = dirty.union(self._curve_box(x0, x1))
            self._gain_y = new_gain_y
            old_curve[x0:x1] = new_curve_y[x0:x1]
            self._smear_intensity[x0:x1] = new_smear_intensity[x0:x1]
            if new_smear_colors is not None and self._smear_colors is not None:
                self._smear_colors[x0:x1] = new_smear_colors[x0:x1]
            else:
                self._smear_colors = new_smear_colors
            dirty = dirty.union(self._curve_box(x0, x1))
        if gain_moved:
            dirty = dirty.union(self._gain_line_box())

        if not dirty.is_empty() and self.box is not None:
            self.refresh(dirty.offset(self.box))

    def set_selected(self, band_name: Optional[str]) -> None:  # type: ignore[override]
        if band_name == self._selected_band:
            return
        old = self._selected_band
        self._selected_band = band_name
        for name in (old, band_name):
            self._refresh_node_bbox(name)

    def set_gain_selected(self, selected: bool) -> None:
        if selected == self._gain_selected:
            return
        self._gain_selected = selected
        if self.box is not None:
            self.refresh(self._gain_line_box().offset(self.box))

    def _refresh_node_bbox(self, name: Optional[str]) -> None:
        if name is None:
            return
        pos = self._node_positions.get(name)
        if pos is None:
            return
        if self.box is not None:
            self.refresh(self._node_box(pos).offset(self.box))

    def set_bypassed(self, bypassed: bool) -> None:
        if self._bypassed == bypassed:
            return
        self._bypassed = bypassed
        self.refresh()

    # ── dirty-extent helpers (widget-relative) ──────────────────────────────

    def _changed_columns(
        self, curve_y: np.ndarray, smear_colors: Optional[np.ndarray], smear_intensity: np.ndarray
    ) -> Optional[tuple[int, int]]:
        """Columns that differ visibly from what is on screen."""
        assert self._curve_y is not None and self._smear_intensity is not None
        old_colors = self._smear_colors
        if (old_colors is None) != (smear_colors is None):
            return 0, GRAPH_W
        # Mixing in squares, a line edge that moves 0.02 px over black changes by up to 31/255.
        changed = np.abs(self._curve_y - curve_y) > 0.02
        changed |= np.abs(self._smear_intensity - smear_intensity) > 1.0 / 255.0
        if old_colors is not None and smear_colors is not None:
            changed |= np.any(np.abs(old_colors - smear_colors) > 2.0, axis=1)
        xs = np.flatnonzero(changed)
        return (int(xs[0]), int(xs[-1]) + 1) if xs.size else None

    def _curve_box(self, x0: int, x1: int) -> Box:
        """Everything the line and smear paint because of columns x0..x1."""
        assert self._curve_y is not None
        # One more sample each way: the segments leading to it move too.
        ys = self._curve_y[max(0, x0 - 1) : x1 + 1]
        ends = smear_end(ys, self._gain_y, SMEAR_LENGTH_MAX)
        y0 = int(min(ys.min(), ends.min())) - CURVE_BLEED
        y1 = int(max(ys.max(), ends.max())) + CURVE_BLEED + 2
        return Box(x0 - CURVE_BLEED, y0, x1 + CURVE_BLEED, y1).intersection(Box(0, 0, GRAPH_W, GRAPH_H))

    def _gain_line_box(self) -> Box:
        return Box(0, self._gain_y - 1, GRAPH_W, self._gain_y + 1).intersection(Box(0, 0, GRAPH_W, GRAPH_H))

    def _changed_nodes_box(self, old: dict[str, _NodePos], new: dict[str, _NodePos]) -> Box:
        box = Box(0, 0, 0, 0)
        for name in set(old) | set(new):
            before, after = old.get(name), new.get(name)
            if before == after:
                continue
            for pos in (before, after):
                if pos is not None:
                    box = box.union(self._node_box(pos))
        return box

    @staticmethod
    def _node_box(pos: _NodePos) -> Box:
        cx, cy, _, _ = pos
        r = HALO_R + 1
        cy -= GRAPH_Y0
        return Box(cx - r, cy - r, cx + r + 1, cy + r + 1).intersection(Box(0, 0, GRAPH_W, GRAPH_H))

    def _compute_nodes(self, state: EqState) -> dict[str, _NodePos]:
        out: dict[str, _NodePos] = {}
        for band in self._bands:
            p = state.bands.get(band.name)
            if p is None:
                continue
            cx = int(freq_to_x(p.freq))
            band_gain_db = 0.0 if band.gain_sym is None else p.gain_db
            cy = _db_to_y_scalar(band_gain_db + state.global_gain_db)
            color: tuple[int, int, int] = band.color if p.enabled else (80, 80, 80)
            out[band.name] = (cx, cy, color, p.enabled)
        return out

    # ── paint ───────────────────────────────────────────────────────────────

    def _draw_erase(self, ctx) -> None:
        pass

    def _draw(self, ctx) -> None:
        db = ctx.dirty_bounds
        rx0, rx1 = db.x0, db.x1

        ctx.paste(_GRID, (0, 0))
        if not self._gain_selected:
            ctx.draw_rectangle(Box(0, self._gain_y, GRAPH_W, self._gain_y + 1), fill=GAIN_LINE_COLOR)

        if self._curve_y is not None:
            shade = INACTIVE_SHADE if self._bypassed else 1.0
            if self._smear_colors is not None and self._smear_intensity is not None:
                paint_curve_smear(
                    ctx,
                    self._curve_y,
                    self._gain_y,
                    SMEAR_LENGTH_MAX,
                    self._smear_colors * shade,
                    self._smear_intensity * SMEAR_ALPHA,
                )
            paint_curve(ctx, self._curve_y, shade_color(CURVE_COLOR, shade))

        if self._gain_selected:
            # Over the curve, which would hide it on a flat EQ.
            ctx.draw_rectangle(self._gain_line_box(), fill=HALO_COLOR)

        if self._state is not None and self._node_positions:
            node_r = HALO_R + 1
            ordered: list[BandSpec] = [b for b in self._bands if b.name != self._selected_band]
            sel = next((b for b in self._bands if b.name == self._selected_band), None)
            if sel is not None:
                ordered.append(sel)
            for band in ordered:
                pos = self._node_positions.get(band.name)
                if pos is None:
                    continue
                cx, cy, color, _enabled = pos
                if cx + node_r <= rx0 or cx - node_r >= rx1:
                    continue
                self._paint_node(ctx, cx, cy - GRAPH_Y0, color, band.name == self._selected_band)

        if self._axis_font is not None and self._show_axis_labels:
            self._paint_axis_labels(ctx, rx0, rx1)

    def _paint_axis_labels(self, ctx, rx0: int, rx1: int) -> None:
        font = self._axis_font
        for text, db_val in _DB_LABELS:
            tw, th = get_text_size(text, font)
            x = 2
            if x + tw <= rx0 or x >= rx1:
                continue
            y = _db_to_y_scalar(db_val) - GRAPH_Y0
            if db_val > 0:
                ty = y + 1
            else:
                ty = y - th - 1
            ctx.draw_text((x, ty), text, fill=_AXIS_LABEL_COLOR, font=font)
        for text, fx in _FREQ_LABELS:
            tw, th = get_text_size(text, font)
            tx = fx + 2
            if tx + tw <= rx0 or tx >= rx1:
                continue
            ty = GRAPH_H - th - 1
            ctx.draw_text((tx, ty), text, fill=_AXIS_LABEL_COLOR, font=font)

    def _paint_node(self, ctx, cx: int, cy: int, color: tuple[int, int, int], selected: bool) -> None:
        paint_circle_handle(ctx, cx, cy, color, selected)


# ── ReadoutWidget ────────────────────────────────────────────────────────────


_READOUT_COLS_LEFT: tuple[tuple[str, int], ...] = (
    ("name", 6),
    ("gain", 60),
    ("freq", 160),
    ("q", 250),
)

# enc1/2/3 are all live simultaneously here (gain/freq/Q of the selected
# band) — unlike every other migrated panel's readout, which needs at most
# one badge at a time. `ReadoutWidget` stores its own three glyphs, keyed by
# column, and overrides `_draw_badge` to paint all of them, leaving the
# inherited single-slot `Widget._badge`/`set_badge()` untouched and unused
# on this class (see the multi-badge pattern in uilib/README.md's Badges section).
# Column order mirrors the tweak-knob order (1=gain, 2=freq, 3=q), not the
# tuple's insertion order.
_COL_BADGES: dict[str, BadgeGlyph] = {
    "gain": BadgeGlyph("1"),
    "freq": BadgeGlyph("2"),
    "q": BadgeGlyph("3"),
}
_BADGE_GAP = 3


class ReadoutWidget(Widget):
    """Top-bar with statically-positioned name / freq / Q / gain columns."""

    def __init__(self, box: Box, font, **kwargs) -> None:
        kwargs.setdefault("bkgnd_color", BG_BLACK)
        super().__init__(box=box, **kwargs)
        self._font = font
        self._fields: dict[str, str] = {k: "" for k, _ in _READOUT_COLS_LEFT}
        self._fields["gain"] = ""
        self._message: Optional[str] = None
        self._badged: bool = False

    def set_fields(self, name: str, freq: str, q: str, gain: str) -> None:
        new = {"name": name, "freq": freq, "q": q, "gain": gain}
        if self._message is None and new == self._fields:
            return
        self._fields = new
        self._message = None
        self.refresh()

    def set_message(self, text: str) -> None:
        if self._message == text:
            return
        self._message = text
        self.refresh()

    def set_badged(self, badged: bool) -> None:
        """Show/hide the gain/freq/Q badges — on whenever a band is
        selected (all three encoders are then live), off otherwise."""
        if badged == self._badged:
            return
        self._badged = badged
        self.refresh()

    def _draw_erase(self, ctx) -> None:
        ctx.draw_rectangle(ctx.bounds, fill=BG_BLACK)

    def _draw(self, ctx) -> None:
        if self._message is not None:
            ctx.draw_text((6, 1), self._message, fill=READOUT_COLOR, font=self._font)
            return
        for key, x in _READOUT_COLS_LEFT:
            text = self._fields.get(key, "")
            if text:
                ctx.draw_text((x, 1), text, fill=READOUT_COLOR, font=self._font)

    def _draw_badge(self, ctx) -> None:
        """One badge per live encoder, each sitting in its column's left
        gutter without shifting that column's (fixed-position) text. A column
        with no text (e.g. gain on a band with no gain param) gets no badge
        either — nothing for that encoder to do."""
        if not self._badged or self._message is not None:
            return
        for key, x in _READOUT_COLS_LEFT:
            badge = _COL_BADGES.get(key)
            if badge is None or not self._fields.get(key, ""):
                continue
            by = (ctx.height - badge.height) // 2
            ctx.paste(badge.render(), (x - _BADGE_GAP - badge.width, by))


# ── invisible selectables ─────────────────────────────────────────────────────


class _GraphSelectable(Widget):
    """Nav-cycle target with no visual presence of its own; the graph shows
    what is selected."""

    def __init__(self, panel: ParametricEqPanel) -> None:
        super().__init__(box=Box.xywh(0, 0, 1, 1), parent=panel, visible=True)
        self._panel: ParametricEqPanel = panel

    def set_selected(self, selected: bool) -> None:  # type: ignore[override]
        self.selected = selected

    def scroll_into_view(self) -> bool:
        return False

    def _draw(self, ctx) -> None:
        pass

    def _draw_erase(self, ctx) -> None:
        pass

    def _draw_selection(self, ctx) -> None:
        pass


class GainSelectable(_GraphSelectable):
    """The output gain, shown as the line the curve sits on."""

    def __init__(self, panel: ParametricEqPanel, symbol: Symbol) -> None:
        super().__init__(panel)
        self._symbol = symbol

    def input_event(self, event) -> bool:  # type: ignore[override]
        if event in (InputEvent.CLICK, InputEvent.LONG_CLICK):
            return self._panel._open_editor_for_selection()
        return False

    def symbol_for(self, role: ParamRole) -> Symbol | None:
        return self._symbol if role in (ParamRole.GAIN_DB, ParamRole.GENERIC) else None


class BandSelectable(_GraphSelectable):
    """A band, shown as its coloured circle (halo when selected)."""

    def __init__(self, panel: ParametricEqPanel, band: BandSpec) -> None:
        super().__init__(panel)
        self.band = band

    def input_event(self, event) -> bool:  # type: ignore[override]
        if event == InputEvent.CLICK:
            self._panel._toggle_band_enable(self.band)
            return True
        if event == InputEvent.LONG_CLICK:
            return self._panel._open_editor_for_selection()
        return False

    def symbol_for(self, role: ParamRole) -> Symbol | None:
        match role:
            case ParamRole.GAIN_DB:
                return self.band.gain_sym
            case ParamRole.FREQUENCY_HZ:
                return self.band.freq_sym
            case ParamRole.Q_FACTOR:
                return self.band.q_sym
            case _:
                return None

    def menu_title(self) -> str:
        return f"{self._panel.plugin.name}:{self.band.name}"

    def menu_rows(self) -> tuple[tuple[str, Symbol], ...]:
        """NAV LONGPRESS on a band: a submenu over whichever of gain/freq/Q
        this band actually has (some bands, e.g. HP/LP filters, lack gain)."""
        rows: list[tuple[str, Symbol]] = []
        if self.band.gain_sym is not None:
            rows.append(("Gain", self.band.gain_sym))
        if self.band.freq_sym is not None:
            rows.append(("Freq", self.band.freq_sym))
        if self.band.q_sym is not None:
            rows.append(("Q", self.band.q_sym))
        return tuple(rows)


# ── readout formatting ──────────────────────────────────────────────────────


def _fmt_freq(hz: float) -> str:
    if hz >= 1000.0:
        k = hz / 1000.0
        if k >= 10.0:
            return f"{k:.1f} kHz"
        return f"{k:.2f} kHz"
    return f"{hz:.0f} Hz"


def _fmt_gain(db: float) -> str:
    return f"{db:+.1f} dB"


def band_readout_fields(band: BandSpec, p: BandParams) -> tuple[str, str, str, str]:
    """Format readout fields for a parametric band. Returns (name, freq, q, gain).

    gain is "" for bands with no gain param at all (e.g. HP/LP filters) \u2014 enc1
    is a no-op there (see ParametricEqPanel.edit_symbol), so a live-looking
    badge over a permanent em-dash was just noise.
    """
    name = band.name
    freq = _fmt_freq(p.freq)
    # Q column empty for plugins with no q_sym (plain TAP EQ has a fixed BW
    # the user cannot control) — the (3) badge keys off non-empty text.
    q = f"Q {as_q(band.q_units, p.q):.2f}" if band.q_units is not None else ""
    if band.gain_sym is None:
        gain = ""
    elif not p.enabled:
        gain = "disabled"
    else:
        gain = _fmt_gain(p.gain_db)
    return name, freq, q, gain


def read_eq_state(params: Mapping[Symbol, Parameter], specs: Sequence[BandSpec], output_gain_db: float) -> EqState:
    def _val(symbol: Symbol, default: float) -> float:
        p = params.get(symbol)
        return float(p.value) if p is not None else default

    bands: dict[str, BandParams] = {}
    for band in specs:
        enable_val = _val(band.enable_sym, 0.0) if band.enable_sym is not None else 1.0
        bands[band.name] = BandParams(
            enabled=bool(enable_val),
            freq=_val(band.freq_sym, 0.5 * (band.freq_min + band.freq_max)),
            q=_val(band.q_sym, 0.7) if band.q_sym is not None else 1.0,
            gain_db=_val(band.gain_sym, 0.0) if band.gain_sym else 0.0,
        )
    return EqState(plugin_enabled=bool(_val(Symbol("enable"), 1.0)), global_gain_db=output_gain_db, bands=bands)


# ── ParametricEqPanel (ABC) ──────────────────────────────────────────────────


class ParametricEqPanel(FullscreenPluginPanel[EqState]):
    """Abstract base for parametric EQ panels with frequency-response curve.

    Subclasses must implement ``build_band_specs()`` returning the list of
    ``BandSpec`` for this plugin.
    """

    plugin: Plugin  # narrowing: parametric EQ panels are always Plugin panels

    _show_axis_labels: bool = True
    gain_sym: Symbol | None = None  # output gain, if the plugin has one
    _back_hint = "Close EQ"
    _reset_hint = "Reset to pedalboard"

    # ── subclass contract ──────────────────────────────────────────────────

    def build_band_specs(self) -> Sequence[BandSpec]:
        raise NotImplementedError

    def _port_value_for_band_param(self, band: BandSpec, field_name: str, value: float) -> float:
        """Override when the LV2 port uses a different unit than the panel's
        internal representation (e.g. linear gain vs dB). Default: pass through."""
        return value

    def _output_gain_db(self, port_value: float) -> float:
        """Override when the output gain port isn't in dB."""
        return port_value

    def _output_gain_port_value(self, db: float) -> float:
        """The inverse of ``_output_gain_db``."""
        return db

    # ── PluginPanel subclass contract ────────────────────────────────────────

    def snapshot_state(self) -> EqState:
        return read_eq_state(self.plugin.parameters, self.bands, self._read_output_gain_db())

    def _read_output_gain_db(self) -> float:
        param = self.plugin.parameters.get(self.gain_sym) if self.gain_sym is not None else None
        return self._output_gain_db(param.value) if param is not None else 0.0

    def apply_state(self, state: EqState) -> None:
        self._state = state
        self._graph.set_state(state)
        self._update_readout()

    def tick(self) -> None:
        if not self.is_top_panel() and self.handler.hardware.version < 3:
            self._flush_param_queue()
            return
        super().tick()

    def _replace_band(self, band: BandSpec, **changes) -> None:
        old = self._state.bands[band.name]
        new = replace(old, **changes)
        new_bands = dict(self._state.bands)
        new_bands[band.name] = new
        self._state = replace(self._state, bands=new_bands)
        if self.is_top_panel() or self.handler.hardware.version >= 3:
            self._graph.set_state(self._state)
            self._update_readout()

    def build_widgets(self) -> None:
        self.bands = self.build_band_specs()
        self._state = self.snapshot_state()
        cfg = Config()
        btn_font = cfg.get_font("default")
        axis_font = cfg.get_font("tiny")

        self._readout = ReadoutWidget(
            box=Box.xywh(0, READOUT_Y0, _W, READOUT_Y1 - READOUT_Y0),
            font=btn_font,
            parent=self,
        )
        self._graph = GraphWidget(
            box=Box.xywh(0, GRAPH_Y0, _W, GRAPH_H),
            bands=self.bands,
            axis_font=axis_font,
            show_axis_labels=self._show_axis_labels,
            parent=self,
        )

        self._band_sels: dict[str, BandSelectable] = {}
        for band in self.bands:
            sel = BandSelectable(self, band)
            self._band_sels[band.name] = sel
            self.add_sel_widget(sel)
        if self.gain_sym is not None and self.gain_sym in self.plugin.parameters:
            self.add_sel_widget(GainSelectable(self, self.gain_sym))

        self._graph.set_bypassed(self.plugin.is_bypassed())
        self.apply_state(self.snapshot_state())
        self.sel_widget(self._band_sels[self.bands[0].name])

    def declare_bindings(self) -> tuple[BindingDecl, ...]:
        ctx = ContextRef(kind=ContextKind.PANEL, name="parametric_eq")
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
                effects=(SelectionEditEffect(role=ParamRole.FREQUENCY_HZ),),
                context=ctx,
            ),
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=3),
                event_kind=EventKind.ROTATE,
                effects=(SelectionEditEffect(role=ParamRole.Q_FACTOR),),
                context=ctx,
                # Chrome focused: Q yields to volume instead of absorbing.
                enabled_when=lambda: self.selected_band is not None,
            ),
        )

    def edit_symbol(self, symbol: Symbol, rotations: int, multiplier: float = 1.0) -> bool:
        if symbol == self.gain_sym:
            return super().edit_symbol(symbol, rotations, multiplier)
        band = self.selected_band
        if band is None:
            return False
        p = self._state.bands[band.name]
        if symbol == band.gain_sym:
            current, lo, hi, field_name = p.gain_db, band.gain_min, band.gain_max, "gain_db"
        elif symbol == band.freq_sym:
            current, lo, hi, field_name = p.freq, band.freq_min, band.freq_max, "freq"
        elif symbol == band.q_sym:
            _role, current, lo, hi, field_name = ParamRole.Q_FACTOR, p.q, band.q_min, band.q_max, "q"
            # Bandwidth runs opposite to Q, so invert to keep clockwise = narrower.
            if band.q_units == "bw_oct":
                rotations = -rotations
        else:
            return super().edit_symbol(symbol, rotations, multiplier)
        lv2 = self.plugin.parameters.get(symbol)
        if lv2 is None:
            return False
        steps = ParameterSteps(lo, hi, lv2.is_logarithmic, resolution(lv2))
        steps.set_value(current)
        delta = int(round(rotations * effective_multiplier(multiplier, lv2)))
        if delta == 0:
            return False
        new_val = steps.move(delta)
        if new_val == current:
            return False
        self.set_param(symbol, self._port_value_for_band_param(band, field_name, new_val))
        self._replace_band(band, **{field_name: new_val})
        return True

    def selection_edit_context(self, parameter: Parameter) -> EditContext:
        context = super().selection_edit_context(parameter)
        if parameter.symbol != self.gain_sym:
            return context
        return replace(context, format_value=lambda value: _fmt_gain(self._output_gain_db(value)))

    def _refresh_bypass_style(self) -> None:
        super()._refresh_bypass_style()
        self._graph.set_bypassed(self.plugin.is_bypassed())
        self._update_readout()

    # ── state helpers ───────────────────────────────────────────────────────

    @property
    def selected_band(self) -> Optional[BandSpec]:
        if self.sel_ref is None:
            return None
        w = self.sel_ref
        return w.band if isinstance(w, BandSelectable) else None

    def _update_readout(self) -> None:
        sel_w = self.sel_ref
        if isinstance(sel_w, BandSelectable):
            p = self._state.bands.get(sel_w.band.name)
            if p is None:
                self._readout.set_message("")
                self._readout.set_badged(False)
            else:
                name, freq, q, gain = band_readout_fields(sel_w.band, p)
                self._readout.set_fields(name, freq, q, gain)
                self._readout.set_badged(True)
        elif isinstance(sel_w, GainSelectable):
            self._readout.set_fields("Gain", "", "", _fmt_gain(self._state.global_gain_db))
            self._readout.set_badged(True)
        elif sel_w is self._btn_bypass:
            self._readout.set_message("Plugin bypassed" if self.plugin.is_bypassed() else "Bypass plugin")
            self._readout.set_badged(False)
        elif sel_w is self._btn_back:
            self._readout.set_message(self._back_hint)
            self._readout.set_badged(False)
        elif sel_w is self._btn_reset:
            self._readout.set_message(f"{self._reset_hint}, hold to flatten")
            self._readout.set_badged(False)
        else:
            self._readout.set_message("")
            self._readout.set_badged(False)

    def _select_widget_ref(self, w):  # type: ignore[override]
        super()._select_widget_ref(w)
        band_name = w.band.name if isinstance(w, BandSelectable) else None
        self._graph.set_selected(band_name)
        self._graph.set_gain_selected(isinstance(w, GainSelectable))
        self._update_readout()

    def _on_reset_held(self) -> None:
        """Flatten, but keep each band's frequency and width to shape it again."""
        flat: dict[Symbol, float] = {}
        for band in self.bands:
            if band.gain_sym is not None:
                flat[band.gain_sym] = self._port_value_for_band_param(band, "gain_db", 0.0)
            elif band.enable_sym is not None:
                flat[band.enable_sym] = 0.0
        if self.gain_sym is not None:
            flat[self.gain_sym] = self._output_gain_port_value(0.0)
        self._set_unlocked(self.plugin, flat)

    # ── band-selectable callbacks ───────────────────────────────────────────

    def _toggle_band_enable(self, band: BandSpec) -> None:
        if band.enable_sym is None:
            return
        p = self._state.bands[band.name]
        new_enabled = not p.enabled
        self.set_param(band.enable_sym, 1.0 if new_enabled else 0.0)
        self._replace_band(band, enabled=new_enabled)

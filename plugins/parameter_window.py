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

"""Combined parameter window: scrollable arc rings and rows above a fixed footer.

The one window for any plugin without a bespoke panel. Pinned params render as
arc rings, the rest as text rows. Pinning is declared, not coded —
``PluginCustomization.pinned_params``; with none declared a heuristic pins the
first few continuous params.

Ports the plugin exposes but no UI should paint (``Plugin.visible_parameters``)
never appear in either.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Sequence

from common.contexts import (
    BindingDecl,
    ContextKind,
    ContextRef,
    ControlClass,
    ControlRef,
    EventKind,
    SelectionEditEffect,
)
from common.parameter import BYPASS_SYMBOL, Parameter, PortInfo, Symbol, Type
from common.parameter_editing import ParameterSteps, effective_multiplier
from common.param_roles import ParamRole
from modalapi.plugin import Plugin
from modalapi.plugin_customization import PinnedParam
from modalapi.user_files import FileProperty, Folder, UserFile, same_file
from pistomp.controller import ControlType
from pistomp.input.event import ControllerEvent, EncoderEvent
from plugins.chrome import BTN_GAP, BTN_H, MIN_CHROME_WIDTH, build_bottom_row
from plugins.file_picker import PENDING_COLOR, SETTLE_S
from uilib.glyphs.circle_handle import paint_circle_handle
from plugins.scheme import scheme_for_category
from plugins.window import PluginWindow
from uilib.box import Box
from uilib.config import Config
from uilib.container import ContainerWidget
from uilib.dialog import Dialog, DialogDecorator
from uilib.arc_dial import ArcDialWidget, dial_box_size
from uilib.glyphs.badge import BadgeGlyph
from uilib.glyphs.bar import READOUT_COLOR, TRACK_COLOR, paint_bar
from uilib.misc import INACTIVE_SHADE, InputEvent, color_for_param, get_text_size, shade_color, truncate_middle
from uilib.widget import Widget

# ── layout constants ──────────────────────────────────────────────────────────

_ARC_RADIUS = 28
_MAX_H = 189
_MAX_PINNED = 4
# Below this the Back/Bypass/Reset labels start to clip; a window with fewer than
# _MAX_PINNED rings narrows to its ring row but never past this floor.
_MIN_WINDOW_W = 240
_MIN_ROW_WINDOW_W = 256

_BADGE_TWEAK1 = BadgeGlyph("1")

_ROW_H = 24
_NAME_MARGIN = 4
_NAME_BADGE_GAP = 2  # between the left-column badge and the name text
_RIGHT_MARGIN = 4
_BAR_LEN = 72
_BAR_THICK = 3  # matches graphic EQ BAR_W / node diameter
_VALUE_GAP = 5  # between bar and value readout
_TITLE_BADGE_GAP = 8
_FILE_NAME_GAP = 10  # between a file row's label and the file name
_VALUE_W = 42  # fixed value-column width so the bar's right edge doesn't jump

_EMPTY_LABEL = "No editable parameters"


def _fit_text(text: str, font, max_w: int) -> str:
    """Trim from the end until *text* fits in *max_w* px — enum labels can be
    wider than the fixed value column; a clip keeps the bar edge put."""
    if get_text_size(text, font)[0] <= max_w:
        return text
    while text and get_text_size(text + "…", font)[0] > max_w:
        text = text[:-1]
    return text + "…" if text else ""


def _slot_box_size() -> tuple[int, int]:
    return dial_box_size(_ARC_RADIUS, Config().get_font("arc_label"))


def _discrete_formatter(param: Parameter) -> Callable[[float], tuple[str, str]] | None:
    """A discrete param's ring shows its picked label, not the raw port value:
    an ordered enum's scale-point label (Order 0/1/2 → "1"/"2"/"3") or a
    toggle's On/Off. Continuous params keep the default."""
    if param.type == Type.TOGGLED:
        minimum, maximum = param.declared_extents
        midpoint = (minimum + maximum) / 2

        def fmt_toggle(value: float) -> tuple[str, str]:
            return ("On" if value >= midpoint else "Off", "")

        return fmt_toggle
    if not param.is_ordered_enum():
        return None
    pairs = param.get_enum_value_list()

    def fmt(value: float) -> tuple[str, str]:
        idx = min(range(len(pairs)), key=lambda i: abs(pairs[i][1] - value))
        return (pairs[idx][0], "")

    return fmt


class ParamSlotWidget(ArcDialWidget):
    """One pinned parameter as an arc dial. The base owns the rendering; this
    adds the plugin binding — edits route through the owner window."""

    def __init__(
        self,
        *,
        box: Box,
        slot: PinnedParam,
        owner: PluginWindow,
        parent: Widget,
        badge_char: str | None = None,
    ) -> None:
        self.slot = slot
        self._owner = owner
        param = owner.plugin.parameters.get(slot.symbol)
        super().__init__(
            box=box,
            label=slot.label,
            minimum=param.declared_minimum if param is not None else 0.0,
            maximum=param.declared_maximum if param is not None else 1.0,
            color=color_for_param(param),
            formatter=self._format,
            parent=parent,
            radius=_ARC_RADIUS,
            two_line=True,
            label_pos="top",
        )
        if badge_char is not None:
            self.set_badge(BadgeGlyph(badge_char))
        self.sync()

    def _param(self) -> Parameter | None:
        return self._owner.plugin.parameters.get(self.slot.symbol)

    def _t(self) -> float:
        param = self._param()
        if param is not None and param.type == Type.TOGGLED:
            lo, hi = param.declared_extents
            return float(self.value >= (lo + hi) / 2)
        return super()._t()

    def _format(self, value: float) -> tuple[str, str]:
        param = self._param()
        if param is None:
            return ("--", "")
        if self.slot.display_fn is not None:
            return self.slot.display_fn(value)
        unit = "°" if param.unit_symbol == "deg" else param.unit_symbol or ""
        return (param.format_value(value), unit)

    def sync(self) -> None:
        param = self._param()
        if param is not None and param.value is not None:
            self.set_value(float(param.value))

    def set_param(self, value: float) -> None:
        self.set_value(value)
        self._owner.set_param(self.slot.symbol, value)

    def input_event(self, event) -> bool:
        if event == InputEvent.LONG_CLICK:
            snap = self._owner.plugin.pedalboard_snapshot
            if self.slot.symbol in snap:
                self.set_param(snap[self.slot.symbol])
            return True
        return False

    def on_encoder_rotation(self, rotations: int, multiplier: float = 1.0) -> bool:
        param = self._param()
        if param is None:
            return False
        extents = param.declared_extents
        steps = ParameterSteps.for_parameter(param, extents)
        delta = int(round(rotations * effective_multiplier(multiplier, param, *extents)))
        if delta == 0:
            return False
        new_val = steps.move(delta)
        if new_val == self.value:
            return False
        self.set_param(new_val)
        return True

    def symbol_for(self, role: ParamRole) -> Symbol | None:
        return self.slot.symbol

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self.refresh()
        if selected:
            self.scroll_into_view()


class _ListRow(Widget):
    """A live parameter row: left-aligned name, then a right-aligned block of
    badge + horizontal EQ-style bar + value readout. Tweak1-reactive on the
    selected row; the brighter fill + node halo is its selection cue."""

    def __init__(
        self,
        *,
        box: Box,
        symbol: Symbol,
        badge_char: str | None,
        owner: ParameterWindow,
        font,
        value_font,
        parent: Widget,
    ) -> None:
        super().__init__(box=box, parent=parent, visible=True)
        self.symbol = symbol
        self._badge_char = badge_char
        self._owner = owner
        self._font = font
        self._value_font = value_font
        self._bypassed: bool = False
        self._shown: tuple[float, PortInfo | None] | None = None
        self.take_change()

    def take_change(self) -> bool:
        """True once after its value or description moved."""
        param = self._param()
        shown = (param.value, param.description) if param is not None else None
        changed = shown != self._shown
        self._shown = shown
        return changed

    def set_badge_char(self, badge_char: str | None) -> None:
        if badge_char == self._badge_char:
            return
        self._badge_char = badge_char
        self.refresh()

    def _param(self) -> Parameter | None:
        return self._owner.plugin.parameters.get(self.symbol)

    @property
    def unused(self) -> bool:
        param = self._param()
        return param is not None and param.unused

    @staticmethod
    def _is_discrete(param: Parameter) -> bool:
        """Enums and toggles read as a picked label, not a level — no bar."""
        return param.type in (Type.ENUMERATION, Type.TOGGLED)

    @staticmethod
    def _discrete_label(param: Parameter, value: float) -> str:
        """The chosen enum scale-point label, or On/Off for a toggle."""
        if param.type == Type.ENUMERATION:
            pairs = param.get_enum_value_list()
            if pairs:
                idx = min(range(len(pairs)), key=lambda i: abs(pairs[i][1] - value))
                return pairs[idx][0]
            return "%d" % round(value)
        minimum, maximum = param.declared_extents
        on = value >= (minimum + maximum) / 2
        return "On" if on else "Off"

    @staticmethod
    def _continuous_readout(param: Parameter, value: float) -> tuple[str, float]:
        """(text, 0..1 fill fraction) for a level-style param: compact numeric
        (≤1 decimal, no space before the unit) filling over min..max."""
        if param.type == Type.INTEGER:
            num = "%d" % round(value)
        else:
            num = f"{param.shown(value):.1f}".rstrip("0").rstrip(".")
        minimum, maximum = param.declared_extents
        span = maximum - minimum
        frac = 0.0 if span <= 0 else (value - minimum) / span
        return f"{num}{param.unit_symbol or ''}", frac

    def set_bypassed(self, bypassed: bool) -> None:
        if bypassed == self._bypassed:
            return
        self._bypassed = bypassed
        self.refresh()

    def symbol_for(self, role: ParamRole) -> Symbol | None:
        return self.symbol

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self.refresh()
        if selected:
            self.scroll_into_view()

    def on_encoder_rotation(self, rotations: int, multiplier: float = 1.0) -> bool:
        param = self._param()
        if param is None:
            return False
        extents = param.declared_extents
        steps = ParameterSteps.for_parameter(param, extents)
        delta = int(round(rotations * effective_multiplier(multiplier, param, *extents)))
        if delta == 0:
            return False
        new_val = steps.move(delta)
        if new_val == param.value:
            return False
        self._owner.set_param(self.symbol, new_val)
        self.take_change()
        self.refresh()
        return True

    def _draw_erase(self, ctx) -> None:
        ctx.draw_rectangle(ctx.bounds, fill=self.bkgnd_color)

    def _draw(self, ctx) -> None:
        shade = INACTIVE_SHADE if self._bypassed else 1.0
        fg = shade_color((255, 255, 255), shade)
        _, line_h = get_text_size("", self._font)
        vy = (ctx.height - line_h) // 2

        param = self._param()

        # Right block: bar+value for level params, a picked label for enum/toggle.
        if param is not None and param.value is not None:
            if self._is_discrete(param):
                self._draw_label(ctx, param, float(param.value), shade)
            else:
                self._draw_bar(ctx, param, float(param.value), shade)

        # Left column: the name, then its badge (nudged 1px low) just to its right.
        right_start = ctx.width - _RIGHT_MARGIN - _VALUE_W - _VALUE_GAP - _BAR_LEN
        badge_w = BadgeGlyph(self._badge_char).width + _NAME_BADGE_GAP if self._badge_char else 0
        name = self._owner.label_for(param) if param is not None else self.symbol
        label = _fit_text(name, self._font, max(0, right_start - _NAME_MARGIN - 9 - badge_w))
        ctx.draw_text((_NAME_MARGIN, vy), label, font=self._font, fill=fg)
        if self._badge_char is not None:
            badge = BadgeGlyph(self._badge_char)
            tw, _ = get_text_size(label, self._font)
            bx = _NAME_MARGIN + tw + _NAME_BADGE_GAP
            ctx.paste(badge.render(), (bx, (ctx.height - badge.height) // 2))

    def _draw_label(self, ctx, param: Parameter, value: float, shade: float) -> None:
        """Enum/toggle: right-aligned picked label, no bar."""
        label = self._discrete_label(param, value)
        choice_fn = self._owner.plugin.customization.param_choice_fns.get(self.symbol)
        if choice_fn is not None:
            label = choice_fn(label)
        label = _fit_text(label, self._value_font, _BAR_LEN + _VALUE_GAP + _VALUE_W)
        _, val_h = get_text_size("", self._value_font)
        val_vy = (ctx.height - val_h) // 2
        lw, _ = get_text_size(label, self._value_font)
        lx = ctx.width - _RIGHT_MARGIN - lw
        # An engaged toggle lifts its label out of the muted readout grey.
        minimum, maximum = param.declared_extents
        on = param.type == Type.TOGGLED and value >= (minimum + maximum) / 2
        color = (255, 255, 255) if on else READOUT_COLOR
        ctx.draw_text((lx, val_vy), label, font=self._value_font, fill=shade_color(color, shade))

    def _draw_bar(self, ctx, param: Parameter, value: float, shade: float) -> None:
        """Level-style param: horizontal bar + right-aligned readout. The value's
        right edge is pinned so it stays put and, when too wide for its column,
        spills left over the bar (drawn last, on top); the fill takes the same
        colour the param would get as a pinned arc ring."""
        value_str, frac = self._continuous_readout(param, value)
        display_fn = self._owner.plugin.customization.param_display_fns.get(self.symbol)
        if display_fn is not None:
            number, unit = display_fn(value)
            value_str = number + unit
        elif param.unit_symbol == "deg":
            value_str = f"{value:.0f}°"
        value_str = _fit_text(value_str, self._value_font, _VALUE_W)
        bar_x0 = ctx.width - _RIGHT_MARGIN - _VALUE_W - _VALUE_GAP - _BAR_LEN

        ring_color = color_for_param(param)
        fill_color = ring_color if self.selected else shade_color(ring_color, 0.55)
        if shade < 1.0:
            fill_color = shade_color(fill_color, shade)
        node_x, node_y = paint_bar(
            ctx,
            box=Box(bar_x0, 0, bar_x0 + _BAR_LEN, ctx.height),
            orientation="horizontal",
            frac=frac,
            track_color=TRACK_COLOR,
            fill_color=fill_color,
            thickness=_BAR_THICK,
        )
        node_color = shade_color(ring_color, shade) if shade < 1.0 else ring_color
        paint_circle_handle(ctx, node_x, node_y, node_color, self.selected)

        _, val_h = get_text_size("", self._value_font)
        val_vy = (ctx.height - val_h) // 2
        vw, _ = get_text_size(value_str, self._value_font)
        ctx.draw_text(
            (ctx.width - _RIGHT_MARGIN - vw, val_vy),
            value_str,
            font=self._value_font,
            fill=shade_color(READOUT_COLOR, shade),
        )


class _FileRow(Widget):
    """One file property: its label, and the loaded file's name. CLICK browses;
    Tweak1 steps through the loaded file's folder, loading where it rests."""

    def __init__(self, *, box: Box, prop: FileProperty, owner: PluginWindow, font, value_font, parent: Widget) -> None:
        self.prop = prop
        self._owner = owner
        self._font = font
        self._value_font = value_font
        self._folders: tuple[Folder, ...] = ()
        self._listing = False
        self._unlisted_steps = 0  # turned before the listing arrived
        self._pending: UserFile | None = None
        self._pending_since = 0.0
        self._snapshot = owner.handler.current.preset_index
        self._shown_path = self._loaded_path()
        super().__init__(box=box, parent=parent, action=lambda *_: self._browse())

    def _loaded_path(self) -> str:
        return self._owner.plugin.file_paths.get(self.prop.uri, "")

    def take_change(self) -> bool:
        """True once after the loaded file changed."""
        path = self._loaded_path()
        changed, self._shown_path = path != self._shown_path, path
        return changed

    def _browse(self) -> None:
        self.load_pending()
        self._owner.handler.open_file_picker(self._owner.plugin, self.prop)

    def step(self, rotations: int) -> None:
        if self._folders:
            self._step_listed(rotations)
            return
        self._unlisted_steps += rotations
        if not self._listing:
            self._listing = True
            self._owner.handler.list_user_files(self.prop.file_types, self._on_listed)

    def _on_listed(self, folders: tuple[Folder, ...] | None) -> None:
        steps, self._unlisted_steps = self._unlisted_steps, 0
        self._listing = False
        self._folders = folders or ()
        if self._folders and steps and self.parent is not None:
            self._step_listed(steps)

    def _step_listed(self, rotations: int) -> None:
        path = self._pending.path if self._pending is not None else self._loaded_path()
        for folder in self._folders:
            index = next((i for i, f in enumerate(folder.files) if same_file(f.path, path)), None)
            if index is not None:
                break
        else:
            folder = next(f for f in self._folders if f.files)
            index = -1 if rotations > 0 else 0  # the first step lands on an end of the list
        self._pending = folder.files[(index + rotations) % len(folder.files)]
        self._pending_since = time.monotonic()
        self.refresh()

    def tick(self) -> None:
        snapshot = self._owner.handler.current.preset_index
        if snapshot != self._snapshot:
            self._snapshot = snapshot
            self.abandon_pending()
        if self._pending is not None and time.monotonic() - self._pending_since >= SETTLE_S:
            self.load_pending()

    def load_pending(self) -> None:
        file, self._pending = self._pending, None
        if file is None:
            return
        if not same_file(file.path, self._loaded_path()):
            self._owner.handler.load_plugin_file(self._owner.plugin, self.prop.uri, file.path)
        self.refresh()

    def abandon_pending(self) -> None:
        self._unlisted_steps = 0
        if self._pending is not None:
            self._pending = None
            self.refresh()

    def _draw_erase(self, ctx) -> None:
        ctx.draw_rectangle(ctx.bounds, fill=self.bkgnd_color)

    def _draw(self, ctx) -> None:
        shade = INACTIVE_SHADE if self._owner.plugin.is_bypassed() else 1.0
        label_w, label_h = get_text_size(self.prop.label, self._font)
        ctx.draw_text(
            (_NAME_MARGIN, (ctx.height - label_h) // 2),
            self.prop.label,
            font=self._font,
            fill=shade_color((255, 255, 255), shade),
        )
        if self._pending is not None:
            name, color = self._pending.name, PENDING_COLOR
        else:
            name, color = os.path.splitext(os.path.basename(self._loaded_path()))[0] or "None", READOUT_COLOR
        room = ctx.width - _NAME_MARGIN - label_w - _FILE_NAME_GAP - _RIGHT_MARGIN
        name = truncate_middle(name, self._value_font, room)
        name_w, _ = get_text_size(name, self._value_font)
        _, line_h = get_text_size("", self._value_font)
        ctx.draw_text(
            (ctx.width - _RIGHT_MARGIN - name_w, (ctx.height - line_h) // 2),
            name,
            font=self._value_font,
            fill=shade_color(color, shade),
        )


class _EmptyRow(Widget):
    """Placeholder when every port is pinned, bypass, or hidden. Never added to
    the container's sel-widget list — there is nothing here to select."""

    def __init__(self, *, box: Box, font, parent: Widget) -> None:
        super().__init__(box=box, parent=parent, visible=True)
        self._font = font

    def _draw_erase(self, ctx) -> None:
        ctx.draw_rectangle(ctx.bounds, fill=self.bkgnd_color)

    def _draw(self, ctx) -> None:
        fg = shade_color((255, 255, 255), INACTIVE_SHADE)
        tw, line_h = get_text_size(_EMPTY_LABEL, self._font)
        ctx.draw_text(((ctx.width - tw) // 2, (ctx.height - line_h) // 2), _EMPTY_LABEL, font=self._font, fill=fg)


class _ScrollContainer(ContainerWidget):
    """A container that scrolls pixel-precise (no page-snap)."""

    def _scroll_delta(self, box, movex, movey, orig_box):
        return 0, movey

    def sel_children(self):
        return [w for w in super().sel_children() if w.visible]

    def fit(self, box: Box, content_height: int) -> None:
        """Resize, scrolling only if the content is taller than *box*."""
        self.virtual = content_height > box.height
        self._content_height = content_height if self.virtual else None
        self.offset = (0, min(self.offset[1], max(0, content_height - box.height)))
        self.set_box(box, refresh=False)
        self._setup()


class ParameterWindow(PluginWindow[None]):
    """Windowed arc-ring + scrollable-list UI for any plugin.

    Pinned params (from ``build_slots()`` or ``pinned_params`` customization)
    render as arc rings before the text rows. Both scroll above the fixed
    Back/Bypass/Reset footer inherited from ``PluginWindow``.
    """

    plugin: Plugin  # narrowing: ParameterWindow is always a Plugin panel

    def __init__(
        self,
        *,
        plugin,
        handler,
        on_dismiss,
        badge_fn: Callable[[Parameter], str | None] | None = None,
    ) -> None:
        self._init_plugin_state(plugin, handler, on_dismiss)
        self._badge_fn = badge_fn
        self._styled_bypassed: bool | None = None

        w, h = self._window_size()
        w = max(w, MIN_CHROME_WIDTH)
        self._win_w, self._win_h = w, h

        cfg = Config()
        self._title_font = cfg.get_font("default_title")
        self._btn_font = cfg.get_font("small")

        scheme = scheme_for_category(plugin.category)

        Dialog.__init__(
            self,
            width=w,
            height=h,
            title=self._title_text(),
            title_font=self._title_font,
            auto_destroy=True,
            scheme=scheme,
        )

        self.content_box = Box.xywh(0, BTN_GAP, w, h - BTN_H - 2 * BTN_GAP)
        self.build_widgets()

        self._footer = footer = ContainerWidget(box=Box.xywh(0, self.content_box.y1 + BTN_GAP, w, BTN_H), parent=self)
        _, btn_text_h = get_text_size("Bypass", self._btn_font)
        self._btn_back, self._btn_bypass, self._btn_reset = build_bottom_row(
            parent=footer,
            width=w,
            bottom_y=0,
            font=self._btn_font,
            v_margin=max(0, (BTN_H - btn_text_h) // 2),
            on_back=lambda *_: self._on_back(),
            on_bypass=lambda *_: self._on_toggle_bypass(),
            on_reset=lambda *_: self._on_reset(),
        )
        for btn in (self._btn_back, self._btn_bypass, self._btn_reset):
            footer.add_sel_widget(btn)
        self.add_sel_widget(footer)

        self._badge_bypass()
        self._refresh_bypass_style()
        self._start_observing()

    # ── subclass contract ──────────────────────────────────────────────────

    def build_slots(self) -> Sequence[PinnedParam]:
        """Return pinned slots. Override in subclasses for custom pinning.

        Default: read ``pinned_params`` from customization, or heuristic
        (first up-to-4 continuous params in sorted order).
        """
        customization = self.plugin.customization
        pinned = customization.pinned_params
        if pinned is None:
            return self._heuristic_slots()
        result = []
        for slot in pinned:
            param = self.plugin.visible_parameters.get(slot.symbol)
            if param is None or param.is_trigger:
                continue
            if param.type == Type.ENUMERATION and not slot.allow_enum:
                continue
            formatter = (
                slot.display_fn or customization.param_display_fns.get(slot.symbol) or _discrete_formatter(param)
            )
            result.append(PinnedParam(slot.symbol, slot.label, formatter, slot.allow_enum))
        return result

    def label_for(self, param: Parameter) -> str:
        return self.plugin.customization.param_labels.get(param.symbol, param.name)

    def _heuristic_slots(self) -> list[PinnedParam]:
        """First up-to-4 numeric or on/off parameters.

        Iterates in LV2 port-index order (dict insertion order) — the plugin
        author's intended priority — rather than alphabetically by symbol."""
        slots: list[PinnedParam] = []
        for name, param in self.plugin.visible_parameters.items():
            if name == BYPASS_SYMBOL:
                continue
            if param.is_trigger or param.type == Type.ENUMERATION:
                continue
            if len(slots) >= _MAX_PINNED:
                break
            slots.append(PinnedParam(symbol=name, label=self.label_for(param), display_fn=_discrete_formatter(param)))
        return slots

    # ── PluginWindow contract ───────────────────────────────────────────────

    def _is_empty(self) -> bool:
        """Every port pinned, bypass, or hidden — nothing left to list or select."""
        return not self.slots and not self._file_properties() and not self._list_params()

    def _file_properties(self) -> tuple[FileProperty, ...]:
        return self.plugin.file_properties

    def _window_size(self) -> tuple[int, int]:
        self.slots = self.build_slots()
        n = len(self.slots)
        cols = min(_MAX_PINNED, n)
        rows = (n + cols - 1) // cols if cols else 0
        ring_wh, row_h = _slot_box_size()
        list_params = self._list_params()
        content_h = rows * row_h + len(self._file_properties()) * _ROW_H + self._list_height()
        if n >= _MAX_PINNED:
            w = self.WIN_W
        else:
            w = max(_MIN_WINDOW_W, min(self.WIN_W, cols * ring_wh))
        if list_params:
            font = Config().get_font("default")
            widest = max(get_text_size(self.label_for(p), font)[0] for _, p in list_params)
            w = min(self.WIN_W, max(w, _MIN_ROW_WINDOW_W, widest + 4 + 8 + 72 + 5 + 42 + 4 + 16))
        if n:
            label_font = Config().get_font("arc_label")
            limit = w // cols - 4
            self.slots = [
                PinnedParam(s.symbol, _fit_text(s.label.upper(), label_font, limit), s.display_fn, s.allow_enum)
                for s in self.slots
            ]
        return (w, self._height_for(content_h))

    def _list_height(self) -> int:
        if self._is_empty():
            return _ROW_H
        return sum(not param.unused for _, param in self._list_params()) * _ROW_H

    @staticmethod
    def _height_for(content_h: int) -> int:
        return min(_MAX_H, content_h + BTN_H + 2 * BTN_GAP)

    def snapshot_state(self) -> None:
        return None

    def _place_rows(self) -> bool:
        """Show the rows whose controls the loaded model has, without gaps. True if they changed."""
        rows = [row for row in self._list_rows if not row.unused]
        if rows == self._placed_rows:
            return False
        for row in self._list_rows:
            row.hide(refresh=False)
        for idx, row in enumerate(rows):
            row.set_box(Box.xywh(0, self._list_y + idx * _ROW_H, self._content.box.width, _ROW_H), refresh=False)
            row.show(refresh=False)
        self._placed_rows = rows
        return True

    def _fit_rows(self) -> bool:
        """Match the window's height to the rows it shows. True if it changed. The
        width stays: it would move the dials and buttons too."""
        content_h = self._list_y + len(self._placed_rows) * _ROW_H
        height = self._height_for(content_h)
        self.content_box = Box.xywh(0, BTN_GAP, self._win_w, height - BTN_H - 2 * BTN_GAP)
        self._content.fit(self.content_box, content_h)
        if height == self._win_h:
            return False
        self._win_h = height
        self.set_box(Box.xywh(0, 0, self._win_w, height), refresh=False)
        self._setup()
        self._dialog_decorator()._setup()
        self._footer.set_box(Box.xywh(0, self.content_box.y1 + BTN_GAP, self._win_w, BTN_H), refresh=False)
        return True

    def _sync_rows(self) -> None:
        """Repaint what changed, once: composing the window takes several ticks on a Pi 3.
        The model can change under the selection; a row that goes hands it to the
        nearest one above."""
        before = self._flat_sel()
        stale = [row for row in self._list_rows if row.take_change()]
        if self._place_rows():
            resized = self._fit_rows()
            self._content.refresh()
            if self.sel_ref in before:
                above = reversed(before[: before.index(self.sel_ref) + 1])
                self._select_widget_ref(next(w for w in (*above, *self._flat_sel()) if w.visible))
            if resized and self.parent is not None:
                self.refresh()
                self.parent.refresh()  # what a taller window covered
        elif len(stale) == 1:
            stale[0].refresh()
        elif stale:
            self._content.refresh()

    def apply_state(self, state: None) -> None:
        self._sync_rows()
        for w in self._slot_widgets:
            w.sync()
        changed_files = [row for row in self._file_rows if row.take_change()]
        for w in changed_files:
            w.refresh()
        if changed_files:
            # A plugin can be named after the file it has loaded.
            self._dialog_decorator().title.set_text(self._title_text())

    def _list_params(self) -> list[tuple[Symbol, Parameter]]:
        """Params not pinned, in LV2 port-index order, excluding :bypass and
        hidden ports."""
        pinned_symbols = {s.symbol for s in self.slots}
        result: list[tuple[Symbol, Parameter]] = []
        for name, param in self.plugin.visible_parameters.items():
            if name == BYPASS_SYMBOL:
                continue
            if name in pinned_symbols:
                continue
            result.append((name, param))
        return result

    def build_widgets(self) -> None:
        cfg = Config()
        row_font = cfg.get_font("default")
        value_font = cfg.get_font("small")

        self._slot_widgets: list[ParamSlotWidget] = []
        self._list_rows: list[_ListRow] = []
        self._file_rows: list[_FileRow] = []

        cb = self.content_box
        n = len(self.slots)
        cols = min(_MAX_PINNED, n)
        rows = (n + cols - 1) // cols if cols else 0
        cell_w = cb.width // cols if cols else cb.width
        ring_wh, box_h = _slot_box_size()
        ring_area_h = rows * box_h
        file_props = self._file_properties()
        list_y = ring_area_h + len(file_props) * _ROW_H
        list_params = self._list_params()
        is_empty = self._is_empty()
        content_h = list_y + self._list_height()
        needs_scroll = content_h > cb.height

        content_container = _ScrollContainer(
            box=cb,
            virtual=needs_scroll,
            content_height=content_h if needs_scroll else None,
            parent=self,
        )

        for i, slot in enumerate(self.slots):
            col = i % cols
            row = i // cols
            cx = col * cell_w + cell_w // 2
            cy = row * box_h + box_h // 2
            box = Box.xywh(cx - cell_w // 2, cy - box_h // 2, cell_w, box_h)
            w = ParamSlotWidget(
                box=box,
                slot=slot,
                owner=self,
                badge_char=self._badge_for(slot.symbol),
                parent=content_container,
            )
            self._slot_widgets.append(w)
            content_container.add_sel_widget(w)

        for idx, prop in enumerate(file_props):
            file_row = _FileRow(
                box=Box.xywh(0, ring_area_h + idx * _ROW_H, cb.width, _ROW_H),
                prop=prop,
                owner=self,
                font=row_font,
                value_font=value_font,
                parent=content_container,
            )
            self._file_rows.append(file_row)
            content_container.add_sel_widget(file_row)

        for idx, (name, _) in enumerate(list_params):
            y = list_y + idx * _ROW_H
            row = _ListRow(
                box=Box.xywh(0, y, cb.width, _ROW_H),
                symbol=name,
                badge_char=self._badge_for(name),
                owner=self,
                font=row_font,
                value_font=value_font,
                parent=content_container,
            )
            self._list_rows.append(row)
            content_container.add_sel_widget(row)

        if is_empty:
            _EmptyRow(box=Box.xywh(0, list_y, cb.width, _ROW_H), font=row_font, parent=content_container)

        self._content = content_container
        self._list_y = list_y
        self._placed_rows = list(self._list_rows)
        self._place_rows()
        content_container.refresh()
        self.add_sel_widget(content_container)

        self._dialog_decorator().title.set_badge(_BADGE_TWEAK1)

    def _title_text(self) -> str:
        badge_room = 2 * (_BADGE_TWEAK1.width + _TITLE_BADGE_GAP)  # both sides: the title is centred
        return truncate_middle(self.plugin.display_name, self._title_font, self._win_w - badge_room)

    def _dialog_decorator(self) -> DialogDecorator:
        deco = self.decorator
        assert isinstance(deco, DialogDecorator), "ParameterWindow is always Dialog-decorated"
        return deco

    def _on_back(self) -> None:
        for row in self._file_rows:
            row.load_pending()
        self._on_dismiss()

    def tick(self) -> None:
        super().tick()
        for row in self._file_rows:
            row.tick()

    def on_event(self, event: ControllerEvent) -> bool:
        row = self.sel_ref
        if (
            isinstance(row, _FileRow)
            and isinstance(event, EncoderEvent)
            and event.controller.type != ControlType.VOLUME
            and event.controller.id == 1
        ):
            row.step(event.rotations)
            return True
        return super().on_event(event)

    def _on_reset(self) -> None:
        for row in self._file_rows:
            row.abandon_pending()
        super()._on_reset()
        for prop in self._file_properties():
            saved = self.plugin.saved_file_paths.get(prop.uri, "")
            if saved != self.plugin.file_paths.get(prop.uri, ""):
                self.handler.load_plugin_file(self.plugin, prop.uri, saved)

    def declare_bindings(self) -> tuple[BindingDecl, ...]:
        return (
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=1),
                event_kind=EventKind.ROTATE,
                effects=(SelectionEditEffect(),),
                context=ContextRef(kind=ContextKind.PANEL, name="parameter_window"),
            ),
        )

    def edit_symbol(self, symbol: Symbol, rotations: int, multiplier: float = 1.0) -> bool:
        widget = next((w for w in self._slot_widgets if w.slot.symbol == symbol), None)
        if widget is not None:
            return widget.on_encoder_rotation(rotations, multiplier)
        row = next((r for r in self._list_rows if r.symbol == symbol), None)
        if row is not None:
            return row.on_encoder_rotation(rotations, multiplier)
        return super().edit_symbol(symbol, rotations, multiplier)

    def _refresh_binding_badges(self) -> None:
        super()._refresh_binding_badges()
        for widget in self._slot_widgets:
            badge_char = self._badge_for(widget.slot.symbol)
            widget.set_badge(BadgeGlyph(badge_char) if badge_char is not None else None)
        for row in self._list_rows:
            row.set_badge_char(self._badge_for(row.symbol))

    def _refresh_bypass_style(self) -> None:
        bypassed = self.plugin.is_bypassed()
        if bypassed == self._styled_bypassed:
            return
        self._styled_bypassed = bypassed
        super()._refresh_bypass_style()
        for w in self._slot_widgets:
            w.set_bypassed(bypassed)
        for w in self._list_rows:
            w.set_bypassed(bypassed)
        for w in self._file_rows:
            w.refresh()

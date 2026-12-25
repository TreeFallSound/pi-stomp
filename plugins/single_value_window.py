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

import math
from dataclasses import dataclass
from typing import Literal

from common.contexts import BindingDecl, ContextKind, ContextRef, ControlClass, ControlRef, EventKind, ParamEffect
from common.parameter import BYPASS_SYMBOL, Parameter, Symbol, Type, is_hidden_port
from common.parameter_editing import EditContext
from modalapi.plugin import Plugin
from pistomp.controller import ControlType
from pistomp.encoder_controller import EncoderController
from plugins.window import PluginWindow
from uilib.box import Box
from uilib.glyphs.badge import BadgeGlyph
from uilib.misc import InputEvent
from uilib.panel import PanelStack
from uilib.parameterdialog import Parameterdialog
from uilib.single_value_body import SingleValueBody
from uilib.widget import Widget


ValueKind = Literal["numeric", "enum_graph", "grid", "toggle"]


@dataclass(frozen=True)
class SingleValuePresentation:
    parameter: Parameter
    kind: ValueKind


def _is_numbered_enum(parameter: Parameter) -> bool:
    labels = [point["label"] for point in parameter.enum_values]
    if not labels[0].isdecimal():
        labels = labels[1:]
    if not labels or not all(label.isdecimal() for label in labels):
        return False
    first = int(labels[0])
    return all(int(label) == first + i for i, label in enumerate(labels))


def eligible_parameter(plugin: Plugin) -> SingleValuePresentation | None:
    """Return the sole editable control only when no other capability is hidden."""
    if plugin.panel_cls is not None or plugin.info is None:
        return None
    info = plugin.info
    if any(p.get("writable", False) for p in info.get("parameters", [])):
        return None
    try:
        ports = info["ports"]["control"]["input"]
    except (KeyError, TypeError):
        return None
    visible = [p for p in ports if not is_hidden_port(p)]
    if len(visible) != 1:
        return None
    port = visible[0]
    if Symbol(port["symbol"]) in plugin.customization.hidden_params:
        return None
    properties = port.get("properties") or []
    if any(prop in properties for prop in ("trigger", "tapTempo", "sampleRate")):
        return None
    visible_parameters = {s: p for s, p in plugin.visible_parameters.items() if s != BYPASS_SYMBOL}
    parameter = visible_parameters.get(Symbol(port["symbol"]))
    if parameter is None or len(visible_parameters) != 1:
        return None
    minimum, maximum = parameter.declared_extents
    if (
        not math.isfinite(minimum)
        or not math.isfinite(maximum)
        or minimum >= maximum
        or not math.isfinite(parameter.default)
        or not minimum <= parameter.default <= maximum
    ):
        return None
    if parameter.type == Type.ENUMERATION:
        values = [point["value"] for point in parameter.enum_values]
        if (len(values) < 2 or len(set(values)) != len(values)
                or any(not math.isfinite(v) or v < minimum or v > maximum for v in values)):
            return None
        if len(values) > 6:
            if not _is_numbered_enum(parameter):
                return None
            kind: ValueKind = "enum_graph"
        else:
            kind = "grid"
    elif parameter.type == Type.TOGGLED:
        kind = "toggle"
    elif parameter.type in (Type.DEFAULT, Type.INTEGER, Type.LOGARITHMIC):
        kind = "numeric"
    else:
        return None
    return SingleValuePresentation(parameter, kind)


class _Target(Widget):
    def __init__(self, owner: SingleValueWindow, box: Box, index: int | None) -> None:
        self.owner = owner
        self.index = index
        super().__init__(box=box, parent=owner)

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self.owner.body.set_focus(selected, self.index if selected else None)

    def input_event(self, event: InputEvent) -> bool:
        if event != InputEvent.CLICK:
            return False
        self.owner.activate(self.index)
        return True

    def _draw_erase(self, ctx) -> None:
        pass

    def _draw_selection(self, ctx) -> None:
        pass


class SingleValueWindow(PluginWindow[None]):
    """Plugin chrome and NAV selection for a shared single-value editor body."""

    WIN_W = 256
    WIN_H = 144

    def _window_size(self) -> tuple[int, int]:
        return self.WIN_W, self.WIN_H + (35 if self.kind == "grid" and len(self.parameter.enum_values) > 3 else 0)

    def __init__(self, *, plugin, handler, on_dismiss, presentation: SingleValuePresentation, badge_fn=None) -> None:
        self.parameter = presentation.parameter
        self.context = EditContext(self.parameter, handler.parameter_ui_value_commit)
        self.kind: ValueKind = presentation.kind
        hardware = handler.hardware
        self._has_tweak = hardware is not None and any(
            isinstance(c, EncoderController) and c.type == ControlType.KNOB and c.id == 1
            for c in hardware.controllers.values()
        )
        super().__init__(plugin=plugin, handler=handler, on_dismiss=on_dismiss, badge_fn=badge_fn)

    def build_widgets(self) -> None:
        label = self.plugin.customization.param_labels.get(self.parameter.symbol, self.parameter.name)
        self.body = SingleValueBody(self, self.content_box, self.context, kind=self.kind, subtitle=label.upper())
        if self._has_tweak:
            badge = Widget(box=Box.xywh(0, 0, 18, 18), parent=self.body)
            badge.set_badge(BadgeGlyph("1"))
        boxes = self.body.choice_boxes() if self.kind == "grid" else (self.content_box.norm(),)
        for index, box in enumerate(boxes):
            self.add_sel_widget(_Target(self, box.offset(self.content_box), index if self.kind == "grid" else None))

    def snapshot_state(self) -> None:
        return None

    def apply_state(self, state: None) -> None:
        self.body.sync()

    def declare_bindings(self) -> tuple[BindingDecl, ...]:
        return (BindingDecl(
            control=ControlRef(cls=ControlClass.TWEAK, id=1),
            event_kind=EventKind.ROTATE,
            effects=(ParamEffect(plugin=self.plugin, symbol=self.parameter.symbol),),
            context=ContextRef(kind=ContextKind.PANEL, name="single_value_window"),
        ),)

    def edit_symbol(self, symbol: Symbol, rotations: int, multiplier: float = 1.0) -> bool:
        if symbol != self.parameter.symbol or not rotations:
            return False
        self.body.step(1 if rotations > 0 else -1, abs(rotations), multiplier)
        return True

    def activate(self, index: int | None) -> None:
        if index is not None:
            self.body.apply_choice(index)
        elif self.kind == "toggle":
            minimum, maximum = self.parameter.declared_extents
            self.context.commit(self.parameter, minimum if self.parameter.value >= (minimum + maximum) / 2 else maximum)
        else:
            stack = self.parent
            if not isinstance(stack, PanelStack):
                return
            dialog = Parameterdialog(stack, self.context, width=270, height=130, auto_destroy=True,
                                     enum_graph=self.kind == "enum_graph")
            if self._has_tweak:
                dialog.set_tweak_binding(1)
            stack.push_panel(dialog)

    def destroy(self) -> None:
        self.body.destroy()
        super().destroy()

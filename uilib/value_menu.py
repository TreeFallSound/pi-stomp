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

from collections.abc import Callable

from common.contexts import (
    BindingDecl,
    ContextKind,
    ContextRef,
    ControlClass,
    ControlRef,
    EventKind,
    ParamEffect,
)
from common.parameter import Parameter, Symbol
from common.parameter_editing import EditContext
from pistomp.input.dispatch import fire, resolve_local
from pistomp.input.event import ControllerEvent, EncoderEvent
from uilib.menu import Menu, MenuItem
from uilib.misc import TextHAlign


class ValueMenu(Menu):
    """Every value of a parameter that names its values. The highlighted row is
    the value: moving the highlight is the edit, whichever control moves it."""

    def __init__(self, edit_context: EditContext, **kwargs) -> None:
        self.edit_context = edit_context
        self.parameter = edit_context.parameter
        self._tweak_id: int | None = None
        minimum, maximum = edit_context.extents
        self._values = range(round(minimum), round(maximum) + 1)
        items: list[MenuItem] = [(self._row_text(v), None, v) for v in self._values]
        super().__init__(
            items=items,
            title=self.parameter.name,
            text_halign=TextHAlign.LEFT,
            default_item=self._row_text(self.parameter.value),
            **kwargs,
        )
        self._unsub: Callable[[], None] = self.parameter.subscribe(self._on_param_changed)

    def _row_text(self, value: float) -> str:
        name = self.parameter.name_of(value)
        number = self.parameter.format(value)
        return number if name is None else f"{number} {name}"

    def _on_param_changed(self, param: Parameter) -> None:
        self.sel_widget(self.sel_list[round(param.value) - self._values.start])

    def _step_sel(self, delta: int) -> None:
        super()._step_sel(delta)
        value = self._row_items[self.sel_ref][2]
        if value == self.parameter.value:
            return
        self.parameter.preview(value)
        self.edit_context.commit(self.parameter, value)

    # The knob bound to this parameter steps the menu, as NAV does.

    def set_tweak_id(self, tweak_id: int | None) -> None:
        self._tweak_id = tweak_id

    def declare_bindings(self) -> tuple[BindingDecl, ...]:
        if self._tweak_id is None:
            return ()
        return (
            BindingDecl(
                control=ControlRef(cls=ControlClass.TWEAK, id=self._tweak_id),
                event_kind=EventKind.ROTATE,
                effects=(ParamEffect(plugin=None, symbol=self.parameter.symbol, commit=False),),
                context=ContextRef(kind=ContextKind.PANEL, name="value_menu"),
            ),
        )

    def on_event(self, event: ControllerEvent) -> bool:
        if not isinstance(event, EncoderEvent):
            return False
        control = ControlRef(cls=ControlClass.TWEAK, id=event.controller.id)
        decl = resolve_local(self.declare_bindings(), control, EventKind.ROTATE)
        return decl is not None and fire(decl, self, event)

    def edit_symbol(self, symbol: Symbol, rotations: int, multiplier: float = 1.0) -> bool:
        if symbol != self.parameter.symbol:
            return False
        self._step_sel(rotations)
        return True

    def update_value(self, value: float) -> None:
        self.parameter.preview(value)

    def destroy(self) -> None:
        self._unsub()
        super().destroy()

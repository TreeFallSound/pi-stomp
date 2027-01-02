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

from typing_extensions import override

from common.parameter import Parameter
from common.parameter_editing import EditContext
from pistomp.input.event import ControllerEvent, EncoderEvent
from uilib.config import Config
from uilib.menu import DEFAULT_WIDTH, Menu, MenuItem
from uilib.misc import InputEvent, get_text_size, truncate_middle
from uilib.text import TextWidget

_CHECK = "\u2714 "
_MARGIN = 5


class ValueMenu(Menu):
    """The choices of one parameter; the check marks its value. NAV browses and a
    click commits. A knob bound to the parameter commits as it turns, and the menu
    follows the value."""

    def __init__(self, edit_context: EditContext, width: int = DEFAULT_WIDTH, **kwargs) -> None:
        self.edit_context = edit_context
        self.parameter = edit_context.parameter
        font = Config().get_font("default")
        room = width - 2 * _MARGIN - get_text_size(_CHECK, font)[0]
        choices = self.parameter.choices()
        self._values = [value for _, value in choices]
        self._checked = self._nearest(self.parameter.value)
        items: list[MenuItem] = [
            (truncate_middle(label, font, room), None, value, value == self._checked) for label, value in choices
        ]
        super().__init__(items=items, font=font, width=width, action=self._on_chosen, **kwargs)
        self._rows = {item[2]: (w, item[0]) for w, item in self._row_items.items()}
        self._select_value(self._checked)
        self._unsub = self.parameter.subscribe(self._on_param_changed)

    def _nearest(self, value: float) -> float:
        """The choice in effect: a value can lie between them, or come back rounded."""
        return min(self._values, key=lambda choice: abs(choice - value), default=value)

    def _select_value(self, value: float) -> None:
        if value in self._rows:
            self.sel_widget(self._rows[value][0])

    def _on_param_changed(self, param: Parameter) -> None:
        checked = self._nearest(param.value)
        for value, prefix in ((self._checked, ""), (checked, _CHECK)):
            if value in self._rows:
                widget, label = self._rows[value]
                assert isinstance(widget, TextWidget) and isinstance(label, str)
                widget.set_text(prefix + label)
        self._checked = checked
        self._select_value(checked)

    def _on_chosen(self, _event: InputEvent, item: MenuItem) -> None:
        if item[2] != self.parameter.value:
            self.edit_context.commit(self.parameter, item[2])

    @override
    def on_event(self, event: ControllerEvent) -> bool:
        return isinstance(event, EncoderEvent) and self.pass_to_panel_below(event)

    @override
    def destroy(self) -> None:
        self._unsub()
        super().destroy()

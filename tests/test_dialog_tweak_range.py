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

import pytest

from common.parameter import Parameter, Symbol, Type
from common.parameter_editing import EditContext, ParameterSteps, effective_multiplier
from uilib.parameterdialog import Parameterdialog


@pytest.mark.parametrize(
    "mapping, inverted, grid_range, rotations",
    [
        (None, False, None, 1),
        ((0.1, 0.2), False, None, 1),
        ((0.1, 0.2), False, None, 200),
        ((0.1, 0.2), False, None, -200),
        ((0.1, 0.2), True, None, 200),
        (None, True, (0.12, 0.18), -200),
        ((0.1, 0.2), False, (0.12, 0.18), -200),
    ],
)
def test_dialog_tweak_range(mapping, inverted, grid_range, rotations):
    param = Parameter(
        {"shortName": "gain", "symbol": "gain", "ranges": {"minimum": 0.0, "maximum": 1.0}},
        0.15,
        binding="0:70",
        binding_range=mapping,
    )
    commits: list[float] = []
    context = EditContext(param, lambda p, value: commits.append(value), grid_range=grid_range, inverted=inverted)
    dialog = _dialog(context)
    expected = ParameterSteps.for_parameter(param, grid_range).move(-rotations if inverted else rotations)

    assert dialog.edit_symbol(param.symbol, rotations)
    assert param.value == pytest.approx(expected)
    assert commits == pytest.approx([expected])

    if abs(rotations) == 200:
        assert dialog.edit_symbol(param.symbol, rotations)
        assert len(commits) == 1


def _dialog(context: EditContext) -> Parameterdialog:
    dialog = Parameterdialog.__new__(Parameterdialog)
    dialog.edit_context = context
    dialog.parameter = context.parameter
    dialog.minimum, dialog.maximum = context.extents
    dialog.steps = ParameterSteps.for_parameter(context.parameter, context.extents)
    dialog.timeout = None
    return dialog


def test_dialog_tweak_scales_speed_to_integer_mapping_and_leaves_nav_full_range():
    param = Parameter(
        {"shortName": "test", "symbol": "test", "ranges": {"minimum": 0, "maximum": 10000}},
        150,
        binding="0:70",
        binding_range=(100, 200),
    )
    param.type = Type.INTEGER
    dialog = _dialog(EditContext(param, lambda p, value: None))
    expected = ParameterSteps.for_parameter(param).move(round(effective_multiplier(4.0, param)))

    assert dialog.edit_symbol(param.symbol, 1, 4.0)
    assert param.value == expected
    assert dialog.input_step(1, 20000)
    assert param.value == 10000


def test_tweak_and_nav_resync_after_each_turn(monkeypatch: pytest.MonkeyPatch):
    param = Parameter(
        {"shortName": "gain", "symbol": "gain", "ranges": {"minimum": 0.0, "maximum": 1.0}},
        0.15,
        binding="0:70",
        binding_range=(0.1, 0.2),
    )
    commits: list[float] = []
    dialog = _dialog(EditContext(param, lambda p, value: commits.append(value)))
    monkeypatch.setattr(Parameterdialog, "_draw_graph", lambda self: None)
    unsubscribe = param.subscribe(dialog._on_param_changed)
    try:
        assert dialog.edit_symbol(param.symbol, 0)
        assert not dialog.edit_symbol(Symbol("other"), 3)
        assert param.value == 0.15
        assert commits == []

        for tweak, turns in [(True, 5), (True, 7), (True, -3), (False, 2), (True, -4), (False, -1), (True, 3)]:
            if tweak:
                expected = ParameterSteps.for_parameter(param).move(turns)
                assert dialog.edit_symbol(param.symbol, turns)
            else:
                expected = ParameterSteps.for_parameter(param, param.declared_extents).move(turns)
                assert dialog.input_step(1 if turns > 0 else -1, abs(turns))
            assert param.value == pytest.approx(expected)
            assert dialog.steps.index == ParameterSteps.for_parameter(param, param.declared_extents).index
        assert len(commits) == 7
    finally:
        unsubscribe()


def test_dialog_turn_resets_timeout_and_previews_before_commit(monkeypatch: pytest.MonkeyPatch):
    param = Parameter(
        {"shortName": "gain", "symbol": "gain", "ranges": {"minimum": 0.0, "maximum": 1.0}},
        0.153,
        binding="0:70",
        binding_range=(0.1, 0.2),
    )
    events: list[tuple[str, float]] = []
    dialog = _dialog(EditContext(param, lambda p, value: events.append(("commit", p.value)), inverted=True))
    dialog.timeout = 5
    monkeypatch.setattr("time.time", lambda: 100.0)
    unsubscribe = param.subscribe(lambda p: events.append(("preview", p.value)))
    try:
        assert dialog.edit_symbol(param.symbol, 0)
        assert dialog.input_step(1, 0)
        assert dialog.edit_symbol(param.symbol, 1, 0.1)
        assert param.value == 0.153
        assert not events
        dialog.expiry_time = 0
        expected = ParameterSteps.for_parameter(param).move(-3)
        assert dialog.edit_symbol(param.symbol, 3)
        assert dialog.expiry_time == 105
        assert events == [("preview", expected), ("commit", expected)]
    finally:
        unsubscribe()

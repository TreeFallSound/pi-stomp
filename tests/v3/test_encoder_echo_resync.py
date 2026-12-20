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

"""Fast MIDI-bound encoder turns must not be rewound by older param_set echoes.

The encoder emits an absolute CC and commits locally; mod-host answers with a
param_set echo, which may arrive one tick or tens of milliseconds later. An
echo of an older send is an acknowledgement of work already superseded, not a
new value. An echo that is not ours is another writer and must still land.
"""

from __future__ import annotations

from typing import cast

import pytest

from common.parameter import Parameter, PortInfo
from common.parameter_editing import EditContext
from pistomp.input.event import EncoderEvent
from tests.types import SystemFixture
from uilib.parameterdialog import Parameterdialog


def _bind_encoder_to_gain(v3_system: SystemFixture, make_plugin, make_parameter):
    handler, hw = v3_system.handler, v3_system.hw
    enc = next(e for e in hw.encoders if getattr(e, "id", None) == 1)
    assert enc.midi_CC is not None
    binding = f"{enc.midi_channel}:{enc.midi_CC}"

    gain = make_parameter("Gain", "fuzz", value=32.0, minimum=0.0, maximum=127.0)
    gain.binding = binding
    plugin = make_plugin("fuzz", bypassed=False, parameters={gain.symbol: gain})

    assert handler.current
    handler.current.pedalboard.plugins = [plugin]
    handler.lcd.link_data(handler.pedalboard_list, handler.current, hw.footswitches)
    handler.lcd.draw_main_panel()
    handler.bind_current_pedalboard()
    assert enc.parameter is gain
    return handler, hw, enc, gain


def _last_sent_cc(hw) -> int:
    return int(hw.midiout.send_message.call_args[0][0][2])


def _turn(handler, enc, rotations: int, multiplier: float) -> None:
    assert handler.handle(EncoderEvent(controller=enc, rotations=rotations, multiplier=multiplier))


def _run_with_echo_delay(
    v3_system: SystemFixture,
    handler,
    hw,
    enc,
    gain: Parameter,
    turns: list[tuple[int, float]],
    *,
    delay_ticks: int,
) -> tuple[list[float], list[int], float]:
    """Drive one control turn per tick and deliver each CC as a param_set echo
    ``delay_ticks`` later, matching the poll-controls-then-drain-WS loop."""
    due: list[tuple[int, int]] = []
    sent: list[int] = []
    seen: list[float] = []
    host_value = gain.value

    for tick in range(len(turns) + delay_ticks):
        if tick < len(turns):
            rotations, multiplier = turns[tick]
            hw.midiout.send_message.reset_mock()
            _turn(handler, enc, rotations, multiplier)
            cc = _last_sent_cc(hw)
            sent.append(cc)
            seen.append(gain.value)
            due.append((tick + delay_ticks, cc))

        for due_tick, cc in list(due):
            if due_tick == tick:
                due.remove((due_tick, cc))
                v3_system.ws_bridge.inject(f"param_set /graph/fuzz gain {cc}")
                host_value = float(cc)

        handler.poll_ws_messages()

    return seen, sent, host_value


@pytest.mark.parametrize("open_dialog_first", [False, True], ids=["encoder", "dialog"])
@pytest.mark.parametrize("delay_ticks", [1, 5], ids=["prompt_echo", "delayed_echo"])
def test_fast_midi_bound_turns_survive_prompt_and_delayed_echoes(
    v3_system: SystemFixture,
    make_plugin,
    make_parameter,
    open_dialog_first: bool,
    delay_ticks: int,
):
    handler, hw, enc, gain = _bind_encoder_to_gain(v3_system, make_plugin, make_parameter)
    if open_dialog_first:
        dialog = handler.lcd.open_parameter_editor(EditContext(gain, handler.parameter_value_commit))
        assert isinstance(dialog, Parameterdialog)

    turns = [(1, 1.0), *[(1, 4.0) for _ in range(14)]]
    seen, sent, host_value = _run_with_echo_delay(
        v3_system, handler, hw, enc, gain, turns, delay_ticks=delay_ticks
    )

    expected = [33.0, 37.0, 41.0, 45.0, 49.0, 53.0, 57.0, 61.0, 65.0, 69.0, 73.0, 77.0, 81.0, 85.0, 89.0]
    assert [int(v) for v in sent] == [int(v) for v in expected]
    assert seen == expected
    assert host_value == 89.0
    assert gain.value == 89.0

    dialog = cast(Parameterdialog, handler.lcd.pstack.current)
    assert isinstance(dialog, Parameterdialog)
    assert dialog.parameter is gain
    assert dialog.last_param_value == pytest.approx(89.0)
    assert dialog.steps.value == pytest.approx(89.0)


@pytest.mark.parametrize("delay_ticks", [1, 3], ids=["prompt_echo", "delayed_echo"])
def test_reversing_midi_bound_encoder_keeps_each_turns_movement(
    v3_system: SystemFixture, make_plugin, make_parameter, delay_ticks: int
):
    handler, hw, enc, gain = _bind_encoder_to_gain(v3_system, make_plugin, make_parameter)
    turns = [(1, 4.0), (1, 4.0), (-1, 1.0), (-1, 1.0), (-1, 1.0)]
    seen, sent, host_value = _run_with_echo_delay(
        v3_system, handler, hw, enc, gain, turns, delay_ticks=delay_ticks
    )

    assert seen == [36.0, 40.0, 39.0, 38.0, 37.0]
    assert sent == [36, 40, 39, 38, 37]
    assert host_value == 37.0
    assert gain.value == 37.0


def test_external_edit_survives_its_own_turn_and_stale_midi_echo(
    v3_system: SystemFixture, make_plugin, make_parameter
):
    handler, hw, enc, gain = _bind_encoder_to_gain(v3_system, make_plugin, make_parameter)

    hw.midiout.send_message.reset_mock()
    _turn(handler, enc, 1, 1.0)
    assert _last_sent_cc(hw) == 33
    assert gain.value == 33.0

    # Another writer changes the same parameter before the next local turn.
    v3_system.ws_bridge.inject("param_set /graph/fuzz gain 60")
    handler.poll_ws_messages()
    assert gain.value == 60.0

    # The delayed echo of our earlier 33 is stale; it must not rewind the
    # external edit.
    v3_system.ws_bridge.inject("param_set /graph/fuzz gain 33")
    handler.poll_ws_messages()
    assert gain.value == 60.0

    dialog = cast(Parameterdialog, handler.lcd.pstack.current)
    assert isinstance(dialog, Parameterdialog)
    assert dialog.last_param_value == pytest.approx(60.0)
    assert dialog.steps.value == pytest.approx(60.0)

    # The next turn integrates from the external value, not from the old 33.
    hw.midiout.send_message.reset_mock()
    _turn(handler, enc, 1, 4.0)
    assert _last_sent_cc(hw) == 64
    assert gain.value == 64.0

    v3_system.ws_bridge.inject("param_set /graph/fuzz gain 64")
    handler.poll_ws_messages()
    assert gain.value == 64.0


def _sink_echoing(param: Parameter) -> bool:
    param.expect_echo(param.value)
    return True


def test_stale_own_echo_matches_host_six_decimal_formatting():
    """mod-ui echoes param_set with %f (six decimals), but the expected value is
    a Python double. Exact equality would mistake our own stale echo for an
    external edit and rewind the newer turn."""
    info: PortInfo = {"shortName": "x", "symbol": "x", "ranges": {"minimum": 0, "maximum": 1}}
    p = Parameter(info, 0.5, None, "inst")
    assert p.commit(64 / 127, _sink_echoing)
    assert p.commit(80 / 127, _sink_echoing)

    p.reconcile(0.503937)  # "%f" % (64 / 127)
    assert p.value == 80 / 127


def test_own_echo_ledger_ignores_stale_and_reconciles_latest():
    info: PortInfo = {"shortName": "x", "symbol": "x", "ranges": {"minimum": 0, "maximum": 200}}
    p = Parameter(info, 32.0, None, "inst")
    seen: list[float] = []
    committed: list[float] = []
    p.subscribe(lambda param: seen.append(param.value))
    p.on_commit(lambda param: committed.append(param.value))

    assert p.commit(36.0, _sink_echoing)
    assert p.commit(40.0, _sink_echoing)
    seen.clear()
    committed.clear()

    p.reconcile(36.0)  # older acknowledgement — superseded by 40
    assert p.value == 40.0
    assert seen == []
    assert committed == []

    p.reconcile(40.0)  # latest acknowledgement still confirms and notifies
    assert p.value == 40.0
    assert seen == []
    assert committed == [40.0]


def test_external_reconcile_invalidates_delayed_own_echo():
    info: PortInfo = {"shortName": "x", "symbol": "x", "ranges": {"minimum": 0, "maximum": 200}}
    p = Parameter(info, 32.0, None, "inst")
    committed: list[float] = []
    p.on_commit(lambda param: committed.append(param.value))

    assert p.commit(36.0, _sink_echoing)
    p.reconcile(60.0)  # external writer wins
    assert p.value == 60.0

    p.reconcile(36.0)  # delayed echo of our earlier send is stale
    assert p.value == 60.0
    assert committed == [36.0, 60.0]

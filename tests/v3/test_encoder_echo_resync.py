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

import time

import pytest

from common.parameter import Parameter, PortInfo
from pistomp.input.event import EncoderEvent
from tests.types import SystemFixture
from uilib.parameterdialog import Parameterdialog


def _bind_encoder_to_gain(v3_system: SystemFixture, make_plugin, make_parameter):
    handler, hw = v3_system.handler, v3_system.hw
    enc = next(e for e in hw.encoders if e.id == 1)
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


@pytest.mark.parametrize("delay_ticks", [1, 5], ids=["prompt_echo", "delayed_echo"])
def test_fast_midi_bound_turns_and_reversal(v3_system: SystemFixture, make_plugin, make_parameter, delay_ticks: int):
    handler, hw, enc, gain = _bind_encoder_to_gain(v3_system, make_plugin, make_parameter)
    turns = [(1, 1.0), *[(1, 4.0)] * 6, *[(-1, 1.0)] * 3]
    expected = [33, 37, 41, 45, 49, 53, 57, 56, 55, 54]
    sent: list[int] = []

    for tick in range(len(turns) + delay_ticks):
        if tick < len(turns):
            _turn(handler, enc, *turns[tick])
            sent.append(_last_sent_cc(hw))
        if tick >= delay_ticks:
            v3_system.ws_bridge.inject(f"param_set /graph/fuzz gain {sent[tick - delay_ticks]}")
        handler.poll_ws_messages()

    assert sent == expected
    assert gain.value == expected[-1]
    dialog = handler.lcd.pstack.current
    assert isinstance(dialog, Parameterdialog)
    assert dialog.steps.value == expected[-1]


@pytest.mark.parametrize("split_drain", [False, True], ids=["same_drain", "separate_drains"])
def test_external_edit_survives_stale_midi_echo(
    v3_system: SystemFixture, make_plugin, make_parameter, split_drain: bool
):
    handler, hw, enc, gain = _bind_encoder_to_gain(v3_system, make_plugin, make_parameter)
    _turn(handler, enc, 1, 1.0)
    stale_cc = _last_sent_cc(hw)

    v3_system.ws_bridge.inject("param_set /graph/fuzz gain 60")
    if split_drain:
        handler.poll_ws_messages()
    v3_system.ws_bridge.inject(f"param_set /graph/fuzz gain {stale_cc}")
    handler.poll_ws_messages()

    assert gain.value == 60
    dialog = handler.lcd.pstack.current
    assert isinstance(dialog, Parameterdialog)
    assert dialog.steps.value == 60
    _turn(handler, enc, 1, 4.0)
    assert _last_sent_cc(hw) == 64


def test_external_edit_can_reuse_an_unacknowledged_value_after_idle(
    v3_system: SystemFixture, make_plugin, make_parameter, monkeypatch: pytest.MonkeyPatch
):
    now = 1000.0
    monkeypatch.setattr(time, "monotonic", lambda: now)
    handler, hw, enc, gain = _bind_encoder_to_gain(v3_system, make_plugin, make_parameter)
    _turn(handler, enc, 1, 1.0)
    unacknowledged = _last_sent_cc(hw)
    now += 1.0
    _turn(handler, enc, 1, 4.0)

    v3_system.ws_bridge.inject(f"param_set /graph/fuzz gain {unacknowledged}")
    handler.poll_ws_messages()
    assert gain.value == unacknowledged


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



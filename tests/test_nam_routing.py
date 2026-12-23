"""pistomp/nam/routing.py: taking the board off the outputs, and putting it back."""

from __future__ import annotations

from unittest.mock import patch

import pistomp.nam.routing as routing

_LSP = {
    routing.OUT1: "system:playback_1\n   mod-monitor:out_1\n   pistomp-metronome:out_L\n",
    routing.OUT2: "system:playback_2\n   mod-monitor:out_2\n",
    routing.IN2: "system:capture_2\n   effect_3:in\n   pistomp-inputmeter:in_2\n",
}


def _commands(call) -> list[tuple[str, ...]]:
    return [tuple(c.args[0]) for c in call.call_args_list]


def test_isolate_clears_the_outputs_and_restore_puts_them_back():
    with (
        patch("subprocess.check_output", side_effect=lambda cmd, **_: _LSP[cmd[-1]]),
        patch("subprocess.call") as call,
    ):
        saved = routing.to_isolate()
        routing.isolate(saved)
        removed = _commands(call)
        call.reset_mock()
        routing.restore(saved)
        added = _commands(call)

    assert removed == [
        ("jack_disconnect", "mod-monitor:out_1", routing.OUT1),
        ("jack_disconnect", "pistomp-metronome:out_L", routing.OUT1),
        ("jack_disconnect", "mod-monitor:out_2", routing.OUT2),
        ("jack_disconnect", routing.IN2, routing.INPUT_METER),
    ]
    assert added == [("jack_connect", *pair[1:]) for pair in removed]


def test_no_jack_leaves_nothing_to_restore():
    with (
        patch("subprocess.check_output", side_effect=FileNotFoundError("jack_lsp")),
        patch("subprocess.call") as call,
    ):
        assert routing.to_isolate() == []
    call.assert_not_called()

import json
import subprocess
from unittest.mock import MagicMock, patch

import pytest

from emulator.stubs import StubAudioSelect
from pistomp.audio_select import (
    AudioSelect,
    AudioSelectError,
    DeviceList,
    ExternalCard,
    HatInfo,
    SudoAudioSelect,
    parse_device_list,
)

LISTING = {
    "current": "hw:CARD=UR22C",
    "hat": {"overlay": "iqaudio-codec", "detected": False},
    "cards": [
        {"id": "UR22C", "name": "Steinberg UR22C", "supported": True},
        {"id": "Mini", "name": "Mini Mic", "supported": False},
    ],
}


def test_parse_device_list():
    assert parse_device_list(json.dumps(LISTING)) == DeviceList(
        "hw:CARD=UR22C",
        HatInfo("iqaudio-codec", False),
        (ExternalCard("UR22C", "Steinberg UR22C", True), ExternalCard("Mini", "Mini Mic", False)),
    )


@pytest.mark.parametrize(
    "text",
    ["", "not json", "[]", "{}", json.dumps({**LISTING, "hat": {"overlay": "x"}}), json.dumps({**LISTING, "cards": 3})],
)
def test_parse_rejects_unreadable_lists(text: str):
    with pytest.raises(AudioSelectError):
        parse_device_list(text)


def _done(code: int = 0, out: str = "", err: str = "") -> MagicMock:
    return MagicMock(returncode=code, stdout=out, stderr=err)


def test_each_call_runs_the_helper_through_sudo():
    with patch("pistomp.audio_select.subprocess.run", return_value=_done(out=json.dumps(LISTING))) as run:
        client = SudoAudioSelect()
        client.devices()
        client.select_device("hw:CARD=UR22C")
        client.select_hat("hifiberry-dacplusadc")
        client.reset()

    assert [c.args[0] for c in run.call_args_list] == [
        ["sudo", "-n", "pistomp-audio-select", "list"],
        ["sudo", "-n", "pistomp-audio-select", "device", "hw:CARD=UR22C"],
        ["sudo", "-n", "pistomp-audio-select", "hat", "hifiberry-dacplusadc"],
        ["sudo", "-n", "pistomp-audio-select", "reset"],
    ]


def test_nonzero_exit_raises_with_stderr():
    with patch("pistomp.audio_select.subprocess.run", return_value=_done(2, err="no such card\n")):
        with pytest.raises(AudioSelectError, match="exited 2: no such card"):
            SudoAudioSelect().select_device("hw:CARD=Gone")


@pytest.mark.parametrize("error", [subprocess.TimeoutExpired("x", 5), FileNotFoundError("sudo")])
def test_a_failed_launch_raises(error: Exception):
    with patch("pistomp.audio_select.subprocess.run", side_effect=error):
        with pytest.raises(AudioSelectError):
            SudoAudioSelect().reset()


def test_stub_records_calls_and_satisfies_the_protocol():
    stub: AudioSelect = StubAudioSelect()
    stub.select_device("hw:0")
    stub.reset()

    assert isinstance(stub, StubAudioSelect)
    assert stub.calls == [("device", "hw:0"), ("reset",)]
    assert stub.devices().hat.detected

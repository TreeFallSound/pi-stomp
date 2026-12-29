import os
import shutil
import signal
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import common.token as Token
from modalapi.jack_mute import JackMute
from pistomp.equalizer.client import EqualizerClient
from pistomp.equalizer.service import Equalizer
from pistomp.metronome.service import Metronome
from pistomp.native import program

_BUNDLE = os.environ.get("FIL4_BUNDLE", "/usr/lib/lv2/fil4.lv2")
_MISSING = [need for need in (shutil.which("jackd") or "jackd", program("eq"), _BUNDLE) if not Path(need).exists()]
# CI must fail rather than skip these.
pytestmark = pytest.mark.skipif(bool(_MISSING) and "CI" not in os.environ, reason=f"needs {', '.join(_MISSING)}")

DIRECT = [["mod-monitor:out_1"], ["mod-monitor:out_2"]]
EQUALIZED = [["pistomp-eq:out_1"], ["pistomp-eq:out_2"]]
SILENT: list[list[str]] = [[], []]


def _speakers() -> list[list[str]]:
    listing = subprocess.run(["jack_lsp", "-c"], capture_output=True, text=True, check=True).stdout
    feeds: dict[str, list[str]] = {}
    port = ""
    for line in listing.splitlines():
        if line.startswith(" "):
            feeds[port].append(line.strip())
        else:
            port = line
            feeds[port] = []
    return [sorted(feeds["system:playback_1"]), sorted(feeds["system:playback_2"])]


def _settles_to(expected: list[list[str]]) -> bool:
    """True if the speakers reach this state, and stay in it."""
    deadline = time.monotonic() + 5.0
    while _speakers() != expected:
        if time.monotonic() > deadline:
            return False
        time.sleep(0.02)
    time.sleep(0.15)
    return _speakers() == expected


@pytest.fixture(scope="module")
def jack_server() -> Iterator[None]:
    with pytest.MonkeyPatch.context() as env:
        env.setenv("JACK_DEFAULT_SERVER", f"pistomp-test-{os.getpid()}")
        server = subprocess.Popen(
            ["jackd", "--no-realtime", "-n", os.environ["JACK_DEFAULT_SERVER"], "-d", "dummy", "-r", "48000", "-p", "128"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            subprocess.run(["jack_wait", "--wait", "--timeout", "10"], check=True, stdout=subprocess.DEVNULL)
            yield
        finally:
            server.terminate()
            server.wait()


@pytest.fixture
def pedalboard(jack_server: None) -> Iterator[None]:
    """mod-monitor, connected as it connects itself."""
    import jack

    client = jack.Client("mod-monitor", no_start_server=True)
    outputs = [client.outports.register(f"out_{channel}") for channel in (1, 2)]
    # Without one, JACK waits a second for this client on every change.
    client.set_process_callback(lambda frames: None)
    with client:
        for channel, output in enumerate(outputs, start=1):
            client.connect(output, f"system:playback_{channel}")
        yield


def _settings(**values: object) -> MagicMock:
    settings = MagicMock()
    settings.get_setting.side_effect = values.get
    return settings


@pytest.fixture
def equalizer(pedalboard: None) -> Iterator[Equalizer]:
    equalizer = Equalizer(_settings(), _BUNDLE)
    equalizer.start()
    yield equalizer
    equalizer.stop()


def _toggle(equalizer: Equalizer) -> None:
    equalizer.set_enabled(not equalizer.enabled)


def _kill() -> None:
    subprocess.run(["pkill", "-KILL", "-f", program("eq")], check=True)


def test_sound_passes_through_the_eq_only_while_it_is_on(equalizer: Equalizer) -> None:
    assert _settles_to(DIRECT)
    _toggle(equalizer)
    assert _settles_to(EQUALIZED)
    _toggle(equalizer)
    assert _settles_to(DIRECT)


@pytest.mark.parametrize("toggles, expected", [(4, DIRECT), (5, EQUALIZED)])
def test_hurried_toggles_end_in_the_last_state(
    equalizer: Equalizer, toggles: int, expected: list[list[str]]
) -> None:
    for _ in range(toggles):
        _toggle(equalizer)
        time.sleep(0.03)
    assert _settles_to(expected)


def _stop(client: EqualizerClient) -> None:
    client.request_stop()


def _abandon(client: EqualizerClient) -> None:
    assert client._proc is not None and client._proc.stdin is not None
    client._proc.stdin.close()


def _terminate(client: EqualizerClient) -> None:
    assert client._proc is not None
    client._proc.send_signal(signal.SIGTERM)


@pytest.mark.parametrize("end", [_stop, _abandon, _terminate])
@pytest.mark.parametrize("muted", [False, True])
def test_the_program_hands_the_connection_back_by_itself(
    pedalboard: None, end: Callable[[EqualizerClient], None], muted: bool
) -> None:
    client = EqualizerClient()
    client.start(_BUNDLE, {}, muted=muted)
    assert _settles_to(SILENT if muted else EQUALIZED)
    end(client)
    assert client.wait(timeout=2.0)
    assert client.poll() == 0
    assert _speakers() == (SILENT if muted else DIRECT)


def test_a_killed_eq_does_not_silence_the_pedal(equalizer: Equalizer) -> None:
    _toggle(equalizer)
    assert _settles_to(EQUALIZED)
    _kill()
    assert _settles_to(DIRECT)
    assert not equalizer.enabled
    _toggle(equalizer)
    assert _settles_to(EQUALIZED)


def test_an_unusable_plugin_leaves_the_direct_sound(pedalboard: None, tmp_path: Path) -> None:
    (tmp_path / "manifest.ttl").touch()
    equalizer = Equalizer(_settings(**{Token.EQUALIZER_ENABLED: True}), str(tmp_path))
    equalizer.start()
    assert _settles_to(DIRECT)
    assert not equalizer.enabled
    equalizer.stop()


@pytest.fixture
def metronome(jack_server: None) -> Iterator[Metronome]:
    metronome = Metronome(_settings(), on_change=lambda: None)
    yield metronome
    metronome.stop()


def test_nothing_plays_while_muted(equalizer: Equalizer, metronome: Metronome) -> None:
    mute = JackMute(equalizer, metronome)
    mute.mute()
    assert _settles_to(SILENT)
    metronome.toggle()
    _toggle(equalizer)
    assert _settles_to(SILENT)
    mute.unmute()
    assert _settles_to(
        [["pistomp-eq:out_1", "pistomp-metronome:out_L"], ["pistomp-eq:out_2", "pistomp-metronome:out_R"]]
    )
    mute.mute()
    assert _settles_to(SILENT)
    _kill()
    metronome.toggle()
    assert _settles_to(SILENT)
    mute.unmute()
    assert _settles_to(DIRECT)


def test_starting_restores_sound_that_was_left_muted(pedalboard: None) -> None:
    for channel in (1, 2):
        subprocess.run(["jack_disconnect", f"mod-monitor:out_{channel}", f"system:playback_{channel}"], check=True)
    equalizer = Equalizer(_settings(), _BUNDLE)
    equalizer.start()
    assert _settles_to(DIRECT)
    equalizer.stop()

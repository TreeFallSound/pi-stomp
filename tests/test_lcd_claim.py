"""Taking the LCD from the boot splash, which claims the same pins while it draws."""

import fcntl
import logging
from unittest.mock import MagicMock

import pytest

from pistomp import lcd320x240


class LgpioError(Exception):
    """Like lgpio.error: str() is the repr of the message."""

    def __init__(self, value: str):
        self.value = value

    def __str__(self) -> str:
        return repr(self.value)


@pytest.fixture
def claim(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    import digitalio

    mock = MagicMock()
    monkeypatch.setattr(digitalio, "DigitalInOut", mock)
    return mock


def test_a_busy_pin_is_retried(claim: MagicMock):
    pin = object()
    claim.side_effect = [LgpioError("GPIO busy"), LgpioError("GPIO busy"), pin]
    assert lcd320x240._claim_panel_pin("CE0") is pin


def test_another_error_is_not_retried(claim: MagicMock):
    claim.side_effect = LgpioError("bad GPIO number")
    with pytest.raises(LgpioError):
        lcd320x240._claim_panel_pin("CE0")
    assert claim.call_count == 1


def test_waits_until_the_splash_leaves(tmp_path, monkeypatch: pytest.MonkeyPatch):
    path = tmp_path / "daemon.lock"
    with open(path, "w") as splash:
        fcntl.flock(splash, fcntl.LOCK_EX)
        waits: list[float] = []

        def sleep(seconds: float) -> None:
            waits.append(seconds)
            if len(waits) == 3:
                fcntl.flock(splash, fcntl.LOCK_UN)

        monkeypatch.setattr(lcd320x240.time, "sleep", sleep)
        lcd320x240._wait_for_splash_exit(path)
    assert len(waits) == 3


def test_a_splash_that_stays_does_not_block_startup(tmp_path, caplog: pytest.LogCaptureFixture):
    path = tmp_path / "daemon.lock"
    with open(path, "w") as splash, caplog.at_level(logging.WARNING):
        fcntl.flock(splash, fcntl.LOCK_EX)
        lcd320x240._wait_for_splash_exit(path, timeout=0.05)
    assert "did not leave" in caplog.text


def test_no_splash_installed(tmp_path):
    lcd320x240._wait_for_splash_exit(tmp_path / "missing")

"""Taking the LCD from the boot splash, which claims the same pins while it draws."""

from unittest.mock import MagicMock

import board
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
    pin = MagicMock()
    claim.side_effect = [LgpioError("GPIO busy"), LgpioError("GPIO busy"), pin]
    assert lcd320x240._claim_panel_pin(board.CE0, True) is pin


def test_a_pin_lost_while_becoming_an_output_is_claimed_again(claim: MagicMock):
    lost, kept = MagicMock(), MagicMock()
    lost.switch_to_output.side_effect = LgpioError("GPIO busy")
    claim.side_effect = [lost, kept]
    assert lcd320x240._claim_panel_pin(board.CE0, True) is kept
    kept.switch_to_output.assert_called_once_with(True)


def test_a_pin_that_stays_busy_raises(claim: MagicMock, monkeypatch: pytest.MonkeyPatch):
    clock = iter(range(100))
    monkeypatch.setattr(lcd320x240.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(lcd320x240.time, "sleep", lambda _: None)
    claim.side_effect = LgpioError("GPIO busy")
    with pytest.raises(LgpioError):
        lcd320x240._claim_panel_pin(board.CE0, True)
    assert claim.call_count > 1


def test_another_error_is_not_retried(claim: MagicMock):
    claim.side_effect = LgpioError("bad GPIO number")
    with pytest.raises(LgpioError):
        lcd320x240._claim_panel_pin(board.CE0, True)
    assert claim.call_count == 1

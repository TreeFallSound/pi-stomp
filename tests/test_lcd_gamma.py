"""The gamma each board loads into its LCD panel."""

from unittest.mock import MagicMock, call

import pytest

from pistomp import pistompcore, pistomptre
from uilib.lcd_ili9341 import LcdIli9341, PanelGamma

BOARDS = pytest.mark.parametrize("gamma", [pistompcore.LCD_GAMMA, pistomptre.LCD_GAMMA], ids=["v2", "v3"])


@BOARDS
@pytest.mark.parametrize("reset_pin", [None, MagicMock()], ids=["adopted", "reset"])
def test_the_boards_gamma_is_loaded(gamma: PanelGamma, reset_pin: MagicMock | None, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(LcdIli9341, "_set_stamp", MagicMock())
    driver = MagicMock()
    monkeypatch.setattr("adafruit_rgb_display.ili9341.ILI9341", MagicMock(return_value=driver))
    LcdIli9341(MagicMock(), MagicMock(), MagicMock(), reset_pin, 50_000_000, gamma=gamma)
    writes = driver.write.call_args_list[-3:]
    assert writes[:2] == [call(0xE0, gamma.positive), call(0xE1, gamma.negative)]


@BOARDS
def test_grey_levels_stay_in_order(gamma: PanelGamma):
    """Ladder taps from the ILI9341 datasheet, section 14.3; two levels out of order would swap their brightness."""

    def tap(code: int) -> int:
        return 130 - (code if code < 64 else code + 1)

    p, n = gamma.positive, gamma.negative
    assert len(p) == len(n) == 15
    falling = [tap(p[14]), tap(p[13]), tap(p[12]), tap(p[8]), tap(p[6]), 65 - p[2], 65 - p[1], 23 - p[0]]
    rising = [23 - n[14], 65 - n[13], 65 - n[12], tap(n[8]), tap(n[6]), tap(n[2]), tap(n[1]), tap(n[0])]
    assert falling == sorted(set(falling), reverse=True)
    assert rising == sorted(set(rising))

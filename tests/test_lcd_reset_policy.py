"""Reset policy at the LCD call sites."""

from types import SimpleNamespace
from typing import Any, Mapping
from unittest.mock import MagicMock, patch

import pytest

from pistomp.pistompcore import Pistompcore
from pistomp.pistomptre import Pistomptre


@pytest.fixture
def stamp_present(monkeypatch):
    """The stamp lcd-splash leaves once it has painted the panel."""
    monkeypatch.setattr("pistomp.pistomptre.has_system_splash", lambda: True)


def _run_init_lcd(hw_class, attr: str) -> Mapping[str, Any]:
    owner = MagicMock()
    owner.homedir = "/home/pistomp"
    with patch("pistomp.pistompcore.Lcd.Lcd") as lcd_cls:
        hw_class.init_lcd(SimpleNamespace(**{attr: owner}))
    return lcd_cls.call_args.kwargs


def test_v2_resets_the_panel_even_when_lcd_splash_painted(stamp_present):
    kwargs = _run_init_lcd(Pistompcore, "mod")

    assert kwargs["reset"] is True


def test_v3_adopts_the_panel_lcd_splash_painted(stamp_present):
    kwargs = _run_init_lcd(Pistomptre, "handler")

    assert kwargs["reset"] is False

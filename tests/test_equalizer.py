import math
from unittest.mock import MagicMock, patch

import pytest

import common.token as Token
from pistomp.equalizer.service import Equalizer


def _equalizer(enabled: object = False, values: object = None) -> tuple[Equalizer, MagicMock]:
    settings = MagicMock()
    settings.get_setting.side_effect = {Token.EQUALIZER_ENABLED: enabled, Token.EQUALIZER_VALUES: values}.get
    return Equalizer(settings), settings


def test_edits_are_saved_when_stored_not_per_detent() -> None:
    equalizer, settings = _equalizer(values={"gain1": 3.0})
    equalizer.set_value("gain1", 4.0)
    equalizer.set_value("gain2", -5.0)
    settings.set_setting.assert_not_called()
    equalizer.store_values()
    settings.set_setting.assert_called_once_with(Token.EQUALIZER_VALUES, {"gain1": 4.0, "gain2": -5.0})


@pytest.mark.parametrize("stored", [None, "junk", [1.0], {"gain1": "loud", "gain2": None, "gain3": math.nan}])
def test_unusable_settings_leave_the_eq_flat(stored: object) -> None:
    equalizer, settings = _equalizer(values=stored)
    equalizer.store_values()
    settings.set_setting.assert_called_once_with(Token.EQUALIZER_VALUES, {})


def test_on_and_off_are_saved_at_once() -> None:
    equalizer, settings = _equalizer()
    with patch("pistomp.equalizer.service.EqualizerClient"):
        equalizer.toggle()
    settings.set_setting.assert_called_once_with(Token.EQUALIZER_ENABLED, True)

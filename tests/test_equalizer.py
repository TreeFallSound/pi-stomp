import math
import os
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import common.token as Token
from modalapi.equalizer_plugin import PORTS
from pistomp.equalizer.service import Equalizer

_TTL = Path(os.environ.get("FIL4_BUNDLE", "/usr/lib/lv2/fil4.lv2"), "fil4.ttl")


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
    equalizer, _ = _equalizer(values=stored)
    assert equalizer.values == {}


def test_a_missing_plugin_stops_the_app_even_with_the_eq_off(tmp_path: Path) -> None:
    settings = MagicMock()
    settings.get_setting.return_value = None
    with pytest.raises(SystemExit, match="x42-eq is missing.*Recovery"):
        Equalizer(settings, str(tmp_path)).start()


def test_on_and_off_are_saved_at_once() -> None:
    equalizer, settings = _equalizer()
    with patch("pistomp.equalizer.service.EqualizerClient"):
        equalizer.set_enabled(True)
    settings.set_setting.assert_called_once_with(Token.EQUALIZER_ENABLED, True)


@pytest.mark.skipif(not _TTL.exists() and "CI" not in os.environ, reason="needs x42-eq")
def test_ports_match_the_plugin() -> None:
    declared = {}
    for port in _TTL.read_text().split("lv2:index")[1:]:
        symbol = re.search(r'lv2:symbol "(\w+)"', port)
        limits = [re.search(rf"lv2:{key} ([-\d.]+)", port) for key in ("minimum", "maximum", "default")]
        if symbol is not None and all(limits):
            declared[symbol.group(1)] = tuple(float(limit.group(1).rstrip(".")) for limit in limits if limit is not None)
    for port in PORTS:
        ranges = port.get("ranges") or {}
        ours = tuple(ranges.get(key) for key in ("minimum", "maximum", "default"))
        assert ours == declared[port["symbol"]], port["symbol"]

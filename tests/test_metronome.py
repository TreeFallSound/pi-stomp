from unittest.mock import MagicMock, patch

import pytest

import common.token as Token
from pistomp.metronome.service import Metronome


@pytest.fixture
def client():
    with patch("pistomp.metronome.service.MetronomeClient") as client_class:
        yield client_class.return_value


def _metronome(enabled: bool) -> Metronome:
    settings = MagicMock()
    settings.get_setting.side_effect = {Token.METRONOME_ENABLED: enabled, Token.METRONOME_LEVEL: -6.0}.get
    return Metronome(settings, on_change=MagicMock())


@pytest.mark.parametrize("enabled", [True, False])
def test_starts_with_the_app_only_if_left_on(client: MagicMock, enabled: bool) -> None:
    _metronome(enabled).start()
    assert client.start.call_count == enabled


def test_toggling_starts_and_stops_the_client(client: MagicMock) -> None:
    metronome = _metronome(False)
    metronome.toggle()
    client.start.assert_called_once_with(-6.0, muted=False)
    client.stop.assert_not_called()
    metronome.toggle()
    client.stop.assert_called_once_with()


def test_level_changed_while_off_applies_at_the_next_start(client: MagicMock) -> None:
    metronome = _metronome(False)
    metronome.set_level(-12.0)
    client.set_level.assert_not_called()
    metronome.toggle()
    client.start.assert_called_once_with(-12.0, muted=False)

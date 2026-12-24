"""Tuner panel — snapshot and integration tests with a stand-in for the JACK tuner."""

import time

import pytest

from pistomp.tuner import TunerReading


class FakeTuner:
    def __init__(self, hz: float | None) -> None:
        self._hz = hz

    def get_reading(self) -> TunerReading | None:
        return TunerReading.of(self._hz, time.monotonic()) if self._hz else None

    def stop(self) -> None:
        pass


@pytest.fixture
def v3_tuner(v3_system):
    v3_system.handler.set_tuner_backend_factory(lambda port: FakeTuner(440.33))
    return v3_system


@pytest.fixture
def v3_tuner_silence(v3_system):
    v3_system.handler.set_tuner_backend_factory(lambda port: FakeTuner(None))
    return v3_system


class TestTunerPanelSnapshot:
    def test_tuner_panel_with_signal(self, v3_tuner, snapshot):
        handler = v3_tuner.handler
        handler.toggle_tuner_enable()
        for _ in range(5):
            handler._tuner_panel.tick()
            handler.poll_lcd_updates()
        snapshot("signal")

    def test_tuner_panel_no_signal(self, v3_tuner_silence, snapshot):
        handler = v3_tuner_silence.handler
        handler.toggle_tuner_enable()
        for _ in range(3):
            handler._tuner_panel.tick()
            handler.poll_lcd_updates()
        snapshot("no_signal")


class TestTunerDismiss:
    def test_tuner_dismiss_via_close_button(self, v3_tuner, get_urls):
        handler = v3_tuner.handler
        handler.toggle_tuner_enable()
        assert handler._tuner_engine is not None
        handler._tuner_panel._btn_close.action()
        assert handler._tuner_engine is None
        assert handler._tuner_panel is None

    def test_tuner_dismiss_restores_mute(self, v3_tuner):
        handler = v3_tuner.handler
        handler._tuner_muted = True
        handler.toggle_tuner_enable()
        handler.toggle_tuner_enable()
        handler.audiocard.set_output_muted.assert_called_with(False)
        assert handler._tuner_muted is False

    def test_preset_change_leaves_tuner_up(self, v3_tuner, get_urls):
        handler = v3_tuner.handler
        handler.toggle_tuner_enable()
        assert handler._tuner_engine is not None
        engine = handler._tuner_engine
        handler.preset_change(1)
        assert handler._tuner_engine is engine  # tuner stays up; user dismisses via footswitch longpress
        assert any("snapshot/load" in u for u in get_urls(v3_tuner.mock_get))

    def test_mute_toggle_persists(self, v3_tuner):
        handler = v3_tuner.handler
        handler.toggle_tuner_enable()
        handler._toggle_tuner_mute()
        handler.settings.set_setting.assert_called()
        handler.toggle_tuner_enable()

    def test_input_toggle_listens_to_the_other_port(self, v3_system):
        handler = v3_system.handler
        ports: list[int] = []

        def factory(port: int) -> FakeTuner:
            ports.append(port)
            return FakeTuner(None)

        handler.set_tuner_backend_factory(factory)
        handler.toggle_tuner_enable()
        old_engine = handler._tuner_engine
        handler._toggle_tuner_input()
        assert handler._tuner_engine is not old_engine
        assert len(set(ports)) == 2

    def test_cleanup_stops_tuner(self, v3_tuner_silence):
        handler = v3_tuner_silence.handler
        handler._tuner_muted = True
        handler.toggle_tuner_enable()
        engine = handler._tuner_engine
        assert engine is not None
        handler.cleanup()
        assert handler._tuner_engine is None
        assert handler._tuner_panel is None
        handler.audiocard.set_output_muted.assert_any_call(False)

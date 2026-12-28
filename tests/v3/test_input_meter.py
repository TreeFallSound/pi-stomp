"""Input LEDs: JACK peaks through shared memory to a colour."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from common.color import ColorRGB
from pistomp.inputled import COLORS, HOLD_S, InputLed, InputState
from pistomp.inputmeter.client import RETRY_S, InputMeterClient
from pistomp.inputmeter.ring import INDEX_MASK, SLOTS, PeakFrame, PeakReader


class _Pixel:
    color: ColorRGB | None = None
    enabled = False

    def set_color(self, color: ColorRGB) -> None:
        self.color = color

    def set_enable(self, enabled: bool) -> None:
        self.enabled = enabled


class _Ledstrip:
    def __init__(self) -> None:
        self.pixel = _Pixel()

    def add_pixel(self, _id: object, _position: int) -> _Pixel:
        return self.pixel


def _led(clip_dbfs: float = -0.2) -> tuple[InputLed, _Pixel]:
    strip = _Ledstrip()
    return InputLed(strip, 5, clip_dbfs), strip.pixel


def _amp(db: float) -> float:
    return 10 ** (db / 20)


@pytest.mark.parametrize(
    "clips_at, db, state",
    [
        (-0.2, -41, InputState.OFF),
        (-0.2, -39, InputState.SIGNAL),
        (-0.2, -7, InputState.SIGNAL),
        (-0.2, -6, InputState.HOT),
        (-0.2, -0.5, InputState.HOT),
        (-0.2, 0, InputState.CLIPPED),
        (-4.0, -11, InputState.SIGNAL),
        (-4.0, -9.5, InputState.HOT),
        (-4.0, -3.5, InputState.CLIPPED),
    ],
)
def test_state_by_level(clips_at: float, db: float, state: InputState) -> None:
    led, _ = _led(clips_at)
    led.update(_amp(db), 0.0)
    assert led.state is state


def test_gain_change_moves_the_clip_point(v3_system) -> None:
    hardware = v3_system.handler.hardware
    assert hardware.input_leds is not None
    v3_system.handler.audiocard.clip_dbfs.side_effect = {-9.0: -4.0}.get
    hardware.recalibrateVU_gain(-9.0)
    hardware.show_input_peaks((_amp(-3.5), _amp(-11)), 0.0)
    assert [led.state for led in hardware.input_leds] == [InputState.CLIPPED, InputState.SIGNAL]


def test_one_clipped_period_stays_red_then_falls_to_the_current_level() -> None:
    led, pixel = _led()
    led.update(1.0, 0.0)
    led.update(_amp(-20), HOLD_S * 0.9)
    assert (pixel.enabled, pixel.color) == (True, COLORS[InputState.CLIPPED])
    led.update(_amp(-20), HOLD_S * 1.1)
    assert (pixel.enabled, pixel.color) == (True, COLORS[InputState.SIGNAL])


def test_led_goes_dark_when_audio_stops() -> None:
    led, pixel = _led()
    led.update(1.0, 0.0)
    led.update(None, HOLD_S * 1.1)
    assert led.state is InputState.OFF
    assert not pixel.enabled


def _write(frame: PeakFrame, first: float, second: float) -> None:
    slot = frame.write_index % SLOTS * 2
    frame.peaks[slot], frame.peaks[slot + 1] = first, second
    frame.write_index = (frame.write_index + 1) & INDEX_MASK


def test_reader_reports_the_highest_peak_since_the_last_read() -> None:
    frame = PeakFrame()
    reader = PeakReader(frame)
    assert reader.read() is None
    for pair in ((0.25, 0.0), (1.0, 0.5), (0.125, 0.25)):
        _write(frame, *pair)
    assert reader.read() == (1.0, 0.5)
    assert reader.read() is None


def test_reader_survives_index_wrap_and_overrun() -> None:
    frame = PeakFrame()
    frame.write_index = INDEX_MASK - 2
    reader = PeakReader(frame)
    for _ in range(SLOTS * 2):
        _write(frame, 0.5, 0.25)
    assert reader.read() == (0.5, 0.25)


def test_dead_client_is_restarted_after_a_pause() -> None:
    client = InputMeterClient()
    with (
        patch("pistomp.process_client.subprocess.Popen") as popen,
        patch("pistomp.inputmeter.client.time.monotonic", return_value=100.0) as now,
    ):
        popen.return_value.poll.return_value = None
        popen.return_value.returncode = 1
        client.start()
        popen.return_value.poll.return_value = 1
        assert client.read() is None
        assert client.read() is None
        assert popen.call_count == 1
        now.return_value = 100.0 + RETRY_S
        client.read()
        assert popen.call_count == 2
        client.stop()


def test_missing_binary_leaves_nothing_behind() -> None:
    client = InputMeterClient()
    with patch("pistomp.process_client.subprocess.Popen", side_effect=FileNotFoundError("inputmeter")):
        client.start()
    assert client.read() is None
    assert client._shm is None

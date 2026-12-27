"""The input LEDs' colors, as they reach the strip."""

from typing import Any

import pytest

from common.color import ColorRGB
from pistomp.inputled import InputLed, InputState
from pistomp.ledstrip import LED_COUNT, Pixel


class FakeLedstrip:
    def __init__(self) -> None:
        self.strip: list[ColorRGB] = [(0, 0, 0)] * LED_COUNT

    def add_pixel(self, id: Any, position: int) -> Pixel:
        return Pixel(self.strip, id, position)


@pytest.mark.parametrize(
    "peak, state, rgb",
    [
        (0.0, InputState.OFF, (0, 0, 0)),
        (0.1, InputState.SIGNAL, (34, 139, 34)),
        (0.7, InputState.HOT, (255, 165, 0)),
        (1.0, InputState.CLIPPED, (255, 0, 0)),
    ],
)
def test_input_state_lights_its_led(peak: float, state: InputState, rgb: ColorRGB) -> None:
    ledstrip = FakeLedstrip()
    led = InputLed(ledstrip, 5, clip_dbfs=-0.2)
    led.update(peak, 0.0)
    assert led.state is state
    assert ledstrip.strip[5] == rgb

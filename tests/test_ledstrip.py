"""The clip LEDs' colors, as they reach the strip."""

from typing import Any

import pytest

from common.color import ColorRGB
from pistomp.analogVU import AnalogVU, VuState
from pistomp.ledstrip import LED_COUNT, Pixel


class FakeLedstrip:
    def __init__(self) -> None:
        self.strip: list[ColorRGB] = [(0, 0, 0)] * LED_COUNT

    def add_pixel(self, id: Any, position: int) -> Pixel:
        return Pixel(self.strip, id, position)


@pytest.mark.parametrize(
    "state, rgb",
    [
        (VuState.OFF, (0, 0, 0)),
        (VuState.SIG, (34, 139, 34)),
        (VuState.WARN, (255, 165, 0)),
        (VuState.CLIP, (255, 0, 0)),
    ],
)
def test_vu_state_lights_its_led(state: VuState, rgb: ColorRGB) -> None:
    ledstrip = FakeLedstrip()
    vu = AnalogVU(None, 0, 4, ledstrip, 5, input_gain=0, adc_baseline=512)
    vu.state = state
    vu.change_color(state)
    assert ledstrip.strip[5] == rgb

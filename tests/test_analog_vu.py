"""AnalogVU thresholds and calibration, driven through refresh() like the main loop."""

from __future__ import annotations

from itertools import cycle, islice

import pytest

from pistomp.analogVU import AVERAGE_PERIOD_OFF, AnalogVU, VuState


class _Pixel:
    def __init__(self) -> None:
        self.color: str | None = None
        self.enabled = False

    def set_color(self, color: str | None) -> None:
        self.color = color

    def set_enable(self, enabled: bool) -> None:
        self.enabled = enabled


class _Ledstrip:
    def __init__(self) -> None:
        self.pixel = _Pixel()

    def add_pixel(self, id: object, position: int) -> _Pixel:
        return self.pixel


class _Spi:
    """An MCP3008 returning whatever `value` is set to."""

    value = 512

    def xfer2(self, _request: list[int]) -> list[int]:
        return [0, self.value >> 8, self.value & 0xFF]


class _Rig:
    def __init__(self, input_gain: float = 0.0, baseline: int = 512) -> None:
        self.spi = _Spi()
        self.strip = _Ledstrip()
        self.vu = AnalogVU(self.spi, 6, 4, self.strip, 5, input_gain, baseline)

    def feed(self, swing: int, centre: int = 512) -> VuState:
        """A signal alternating `swing` counts either side of `centre`, for longer than any window."""
        for sign in islice(cycle((1, -1)), AVERAGE_PERIOD_OFF + 10):
            self.spi.value = centre + sign * swing
            self.vu.refresh()
        return self.vu.state


@pytest.mark.parametrize(
    "swing, state", [(0, VuState.OFF), (10, VuState.SIG), (40, VuState.WARN), (60, VuState.CLIP)]
)
def test_levels_at_unity_gain(swing: int, state: VuState) -> None:
    assert _Rig().feed(swing) is state


def test_led_follows_state() -> None:
    rig = _Rig()
    rig.feed(60)
    assert (rig.strip.pixel.enabled, rig.strip.pixel.color) == (True, "red")
    rig.feed(0)
    assert not rig.strip.pixel.enabled


def test_input_gain_lowers_the_clip_point() -> None:
    rig = _Rig()
    assert rig.feed(30) is VuState.SIG
    rig.vu.recalibrate_gain(6.0)
    assert rig.feed(30) is VuState.CLIP


@pytest.mark.parametrize("gain", [0.0, 6.0, 12.0])
def test_idle_noise_goes_dark_at_any_gain(gain: float) -> None:
    rig = _Rig(input_gain=gain)
    rig.feed(60)
    assert rig.feed(1) is VuState.OFF


@pytest.mark.parametrize("gain", [-9.0, -19.75])
def test_red_stays_reachable_at_low_gain(gain: float) -> None:
    assert _Rig(input_gain=gain).feed(110) is VuState.CLIP


def test_baseline_applies_without_a_restart() -> None:
    rig = _Rig()
    assert rig.feed(0, centre=500) is VuState.SIG
    rig.vu.recalibrate_baseline(500)
    assert rig.feed(0, centre=500) is VuState.OFF


def test_low_baseline_can_go_dark() -> None:
    rig = _Rig(baseline=480)
    rig.feed(60, centre=480)
    assert rig.feed(0, centre=480) is VuState.OFF


def test_gain_and_baseline_changes_keep_each_other() -> None:
    rig = _Rig()
    rig.vu.recalibrate_baseline(500)
    rig.vu.recalibrate_gain(6.0)
    assert rig.feed(0, centre=500) is VuState.OFF
    rig.vu.recalibrate_baseline(505)
    assert rig.feed(30, centre=505) is VuState.CLIP


@pytest.mark.parametrize(
    "gain, clean, distorting", [(12.0, 50, 75), (0.0, 220, 260), (-3.0, 310, 360), (-9.0, 400, 460)]
)
def test_overload_is_where_the_input_was_measured_to_distort(gain: float, clean: int, distorting: int) -> None:
    rig = _Rig(input_gain=gain)
    rig.feed(clean)
    assert not rig.vu.overloaded
    rig.feed(distorting)
    assert rig.vu.overloaded

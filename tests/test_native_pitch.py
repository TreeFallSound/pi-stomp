"""The tuner's pitch detection, in C, on synthetic strings."""

import numpy as np
import pytest

from pistomp.native.offline import PITCH_FRAME, PitchTracker, Samples

_SR = 48000


def _sine(freq: float, amp: float = 0.8, offset: int = 0) -> Samples:
    return (amp * np.sin(2.0 * np.pi * freq * (np.arange(PITCH_FRAME) + offset) / _SR)).astype(np.float32)


def _string(freq: float) -> Samples:
    return sum((_sine(freq * h, 0.4 / h) for h in range(2, 7)), start=_sine(freq, 0.4))


def _cents(hz: float | None, true: float) -> float:
    assert hz is not None
    return abs(1200.0 * np.log2(hz / true))


@pytest.fixture
def tracker() -> PitchTracker:
    return PitchTracker(_SR)


@pytest.mark.parametrize("freq", [30.87, 41.2, 82.41, 110.0, 146.83, 196.0, 246.94, 329.63, 443.0, 880.0])
def test_finds_the_pitch(tracker: PitchTracker, freq: float) -> None:
    assert _cents(tracker.detect(_string(freq)), freq) < 3.0


def test_period_between_two_samples_does_not_waver(tracker: PitchTracker) -> None:
    freq = _SR / 145.5  # its trough has a flat bottom
    found = [tracker.detect(_sine(freq, offset=offset)) for offset in range(0, _SR // 5, 257)]
    assert max(_cents(hz, freq) for hz in found) < 2.0


def test_sharp_trough(tracker: PitchTracker) -> None:
    freq = 1108.73  # with strong harmonics, too few samples in the trough for a centroid
    assert _cents(tracker.detect(sum((_sine(freq * h, 0.1) for h in range(2, 7)), start=_sine(freq, 0.1))), freq) < 3.0


def test_no_pitch(tracker: PitchTracker) -> None:
    noise = np.random.default_rng(0).normal(0.0, 0.1, PITCH_FRAME).astype(np.float32)
    assert tracker.detect(noise) is None
    assert tracker.detect(np.zeros(PITCH_FRAME, np.float32)) is None
    assert tracker.detect(_sine(20.0)) is None


@pytest.mark.parametrize("sample_rate", [44100, 96000, 192000])
def test_other_sample_rates(sample_rate: int) -> None:
    frame = (0.5 * np.sin(2.0 * np.pi * 440.0 * np.arange(PITCH_FRAME) / sample_rate)).astype(np.float32)
    assert _cents(PitchTracker(sample_rate).detect(frame), 440.0) < 5.0


def test_skips_the_attack_then_clears_on_silence(tracker: PitchTracker) -> None:
    assert tracker.update(_string(110.0)) is None
    assert _cents(tracker.update(_string(110.0)), 110.0) < 3.0
    assert tracker.update(np.zeros(PITCH_FRAME, np.float32)) is None


def test_two_bad_frames_do_not_show(tracker: PitchTracker) -> None:
    for _ in range(6):
        tracker.update(_string(110.0))
    for _ in range(2):
        assert _cents(tracker.update(_string(55.0)), 110.0) < 3.0


def test_keeps_the_last_pitch_through_an_unsure_frame(tracker: PitchTracker) -> None:
    for _ in range(3):
        tracker.update(_string(110.0))
    noise = np.random.default_rng(0).normal(0.0, 0.1, PITCH_FRAME).astype(np.float32)
    assert _cents(tracker.update(noise), 110.0) < 3.0

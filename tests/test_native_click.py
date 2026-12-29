"""The metronome's click, in C, against a simulated JACK transport."""

import numpy as np
import pytest

from pistomp.metronome.render import RenderSpec, render
from pistomp.native.offline import ClickRenderer, Transport

_SR = 48000


def _spec(bpm: float, frames: int = 128, *, beats_per_bar: int = 4, **changes: list) -> RenderSpec:
    return RenderSpec(bpm, frames, beats_per_bar, 6.0, _SR, 1920.0, "int", **changes)


def _onsets(audio: np.ndarray) -> np.ndarray:
    loud = np.flatnonzero(np.abs(audio) > 1e-3)
    return loud[np.diff(loud, prepend=-_SR) > _SR // 20]


@pytest.mark.parametrize("frames", [64, 128, 256, 2048])
@pytest.mark.parametrize("bpm", [60.0, 97.3, 240.0])
def test_clicks_land_on_the_beat(bpm: float, frames: int) -> None:
    onsets = _onsets(render(_spec(bpm, frames)))
    beats = np.arange(len(onsets)) * _SR * 60.0 / bpm
    assert len(onsets) == int(np.ceil(6.0 * bpm / 60.0))
    # The grid settles within a few beats; until then it can be one tick late.
    assert np.all(np.abs(onsets - beats) <= _SR * 60.0 / bpm / 1920.0 + 2)


def test_first_beat_of_the_bar_is_louder() -> None:
    audio = render(_spec(120.0, beats_per_bar=3))
    peaks = [np.abs(audio[at : at + 480]).max() for at in _onsets(audio)]
    accents = [index for index, level in enumerate(peaks) if level > 0.65]
    assert accents == list(range(0, len(peaks), 3))


def test_follows_a_tempo_change_and_a_tapped_restart() -> None:
    tap = 204288 / _SR  # the start of a period, the only time JACK moves the transport
    audio = render(_spec(60.0, tempo_changes=[(2.0, 120.0)], grid_restarts=[tap]))
    expected = np.array([0, 1, 2, 2.5, 3, 3.5, 4, tap, tap + 0.5, tap + 1, tap + 1.5]) * _SR
    onsets = _onsets(audio)
    assert len(onsets) == len(expected)
    assert np.all(np.abs(onsets - expected) <= 130)


def test_stopped_transport_is_silent_at_once() -> None:
    click = ClickRenderer(_SR)
    out = np.zeros(128, np.float32)
    click.render(_spec(120.0).transport_at(0), 1.0, out)
    assert np.any(out)
    click.render(Transport(rolling=0), 1.0, out)
    assert not np.any(out)


def test_level_scales_the_next_click() -> None:
    peaks = []
    for gain in (1.0, 0.5):
        out = np.zeros(1024, np.float32)
        ClickRenderer(_SR).render(_spec(120.0, 1024).transport_at(0), gain, out)
        peaks.append(np.abs(out).max())
    assert peaks[1] == pytest.approx(peaks[0] / 2)

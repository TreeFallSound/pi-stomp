import pytest

from pistomp.tuner.reading import TunerReading


@pytest.mark.parametrize(
    "hz, note, midi_note, ideal_hz",
    [(440.0, "A4", 69, 440.0), (261.63, "C4", 60, 261.626), (82.41, "E2", 40, 82.407), (466.16, "A♯4", 70, 466.164)],
)
def test_nearest_note(hz: float, note: str, midi_note: int, ideal_hz: float) -> None:
    reading = TunerReading.of(hz, 0.0)
    assert (reading.note, reading.midi_note) == (note, midi_note)
    assert reading.ideal_hz == pytest.approx(ideal_hz, abs=0.01)
    assert abs(reading.cents) < 0.5


@pytest.mark.parametrize("hz, cents", [(445.0, 19.56), (435.0, -19.79)])
def test_cents(hz: float, cents: float) -> None:
    assert TunerReading.of(hz, 0.0).cents == pytest.approx(cents, abs=0.01)

"""Where the IQaudIO codec's inputs clip."""

import pytest

from pistomp.audiocard import Audiocard
from pistomp.iqaudiocodec import IQaudioCodec


@pytest.fixture
def codec(monkeypatch):
    monkeypatch.setattr(Audiocard, "get_switch_parameter", lambda *_: True)
    return IQaudioCodec("/tmp")


@pytest.mark.parametrize("gain, clips_at", [(12.0, -0.2), (0.0, -0.2), (-5.0, -0.2), (-6.0, -1.0), (-10.5, -5.5)])
def test_low_input_gain_clips_below_full_scale(codec, clips_at, gain):
    assert codec.clip_dbfs(gain) == pytest.approx(clips_at)

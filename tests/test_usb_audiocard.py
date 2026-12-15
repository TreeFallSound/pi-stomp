import os
from pathlib import Path
from unittest.mock import patch

import pytest

from pistomp import audiocardfactory
from pistomp.alsa_pcm import card_index_for_id
from pistomp.audio_backend import AudioBackend
from pistomp.audiocard import HAT_MASTER_RANGE, Range
from pistomp.iqaudiocodec import IQaudioCodec
from pistomp.loopbackaudiocard import LoopbackAudiocard
from pistomp.usbaudiocard import UsbAudiocard, parse_playback_volume

CONTENTS_MINMAX = """numid=2,iface=MIXER,name='Mic Capture Volume'
  ; type=INTEGER,access=rw---R--,values=2,min=0,max=10,step=0
  | dBminmax-min=0.00dB,max=30.00dB
numid=3,iface=MIXER,name='PCM Playback Volume'
  ; type=INTEGER,access=rw---R--,values=2,min=0,max=255,step=0
  : values=200,200
  | dBminmax-min=-127.00dB,max=0.00dB
"""

CONTENTS_SCALE = """numid=3,iface=MIXER,name='Speaker Playback Volume'
  ; type=INTEGER,access=rw---R--,values=2,min=0,max=64,step=0
  | dBscale-min=-48.00dB,step=0.75dB,mute=0
"""

CONTENTS_NO_DB = """numid=3,iface=MIXER,name='PCM Playback Volume'
  ; type=INTEGER,access=rw---R--,values=2,min=0,max=100,step=0
"""


def test_parse_dbminmax_skips_capture_control():
    assert parse_playback_volume(CONTENTS_MINMAX) == ("PCM", Range(-127.0, 0.0))


def test_parse_dbscale_derives_the_maximum():
    assert parse_playback_volume(CONTENTS_SCALE) == ("Speaker", Range(-48.0, 0.0))


def test_parse_without_db_is_none():
    assert parse_playback_volume(CONTENTS_NO_DB) is None


def test_card_index_for_id(tmp_path: Path):
    os.symlink("card2", tmp_path / "UR22C")

    assert card_index_for_id("UR22C", str(tmp_path)) == 2
    assert card_index_for_id("Gone", str(tmp_path)) is None


def _usb(contents: str, sget: str = "Capabilities: pvolume pswitch") -> UsbAudiocard:
    def amixer(self: UsbAudiocard, *args: str) -> str:
        return contents if args[0] == "contents" else sget

    with (
        patch("pistomp.usbaudiocard.card_index_for_id", return_value=2),
        patch.object(UsbAudiocard, "_amixer", amixer),
    ):
        return UsbAudiocard("/x", "UR22C")


def test_usb_card_with_playback_volume():
    card = _usb(CONTENTS_MINMAX)

    assert (card.card_index, card.MASTER, card.MASTER_RANGE) == (2, "PCM", Range(-127.0, 0.0))
    assert card.CAPTURE_VOLUME is None
    assert card.CAPTURE_RANGE is None
    assert card.DAC_EQ is None
    assert not card.HAS_INPUT_METER


def test_usb_card_without_playback_volume_has_no_master():
    card = _usb(CONTENTS_NO_DB)

    assert card.MASTER is None
    assert card.MASTER_RANGE is None


def test_usb_mute_needs_a_switch():
    card = _usb(CONTENTS_MINMAX, sget="Capabilities: pvolume")
    with patch.object(UsbAudiocard, "_amixer_sset") as sset:
        card.set_output_muted(True)

    sset.assert_not_called()


def test_usb_mute_uses_the_switch():
    card = _usb(CONTENTS_MINMAX)
    with patch.object(UsbAudiocard, "_amixer_sset") as sset:
        card.set_output_muted(True)

    sset.assert_called_once_with("PCM", "mute", store=False)


def test_absent_usb_card_has_no_controls():
    with patch("pistomp.usbaudiocard.card_index_for_id", return_value=None):
        card = UsbAudiocard("/x", "UR22C")

    assert card.MASTER is None
    assert card.card_index == -1


@pytest.fixture
def factory(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(audiocardfactory.Audiocardfactory, "_Audiocardfactory__single", None)
    return audiocardfactory.Audiocardfactory("/x")


def test_factory_loopback(factory):
    card = factory.create(AudioBackend("loopback", reason="absent"))

    assert isinstance(card, LoopbackAudiocard)
    assert card.MASTER is None
    assert not card.HAS_INPUT_METER


def test_factory_external(factory):
    with patch("pistomp.usbaudiocard.card_index_for_id", return_value=None):
        card = factory.create(AudioBackend("alsa", True, "UR22C", "Steinberg UR22C"))

    assert isinstance(card, UsbAudiocard)
    assert card.SHORT_NAME == "UR22C"
    assert card.NAME == "Steinberg UR22C"


def test_usb_card_without_a_name_uses_its_id():
    with patch("pistomp.usbaudiocard.card_index_for_id", return_value=None):
        card = UsbAudiocard("/x", "UR22C")

    assert card.NAME == "UR22C"


def test_factory_hat_reads_card_zero(factory, tmp_path: Path):
    cards = tmp_path / "cards"
    cards.write_text(" 0 [IQaudIOCODEC  ]: IQaudIOCODEC - IQaudIOCODEC\n")
    factory.system_card_file = str(cards)

    card = factory.create(AudioBackend())

    assert isinstance(card, IQaudioCodec)
    assert card.MASTER_RANGE == HAT_MASTER_RANGE

from pathlib import Path

import pytest

from pistomp.audio_backend import AudioBackend


def _write(tmp_path: Path, text: str) -> str:
    p = tmp_path / "jack-backend"
    p.write_text(text)
    return str(p)


def test_missing_file_is_the_hat(tmp_path: Path):
    assert AudioBackend.read(str(tmp_path / "absent")) == AudioBackend()


@pytest.mark.parametrize("text", ["", "garbage", "BACKEND=pulse\n", "EXTERNAL=1\nCARD_ID=X\n"])
def test_unusable_file_is_the_hat(tmp_path: Path, text: str):
    assert AudioBackend.read(_write(tmp_path, text)) == AudioBackend()


def test_external_card(tmp_path: Path):
    b = AudioBackend.read(
        _write(tmp_path, "BACKEND=alsa\nEXTERNAL=1\nCARD_ID=UR22C\nCARD_NAME=Steinberg UR22C\nCAPTURE=4\nPLAYBACK=2\n")
    )

    assert b == AudioBackend("alsa", True, "UR22C", "Steinberg UR22C", 4, 2, None)


def test_loopback_with_reason(tmp_path: Path):
    b = AudioBackend.read(_write(tmp_path, "BACKEND=loopback\nEXTERNAL=0\nREASON=hat-missing\nCAPTURE=2\nPLAYBACK=2\n"))

    assert b.backend == "loopback"
    assert not b.external
    assert b.reason == "hat-missing"


def test_empty_reason_and_bad_counts_are_none(tmp_path: Path):
    b = AudioBackend.read(_write(tmp_path, "BACKEND=alsa\nREASON=\nCAPTURE=x\n"))

    assert b.reason is None
    assert b.capture is None


def test_runs_configured_card(tmp_path: Path):
    assert AudioBackend().runs_configured_card
    assert AudioBackend.read(_write(tmp_path, "BACKEND=alsa\nEXTERNAL=1\nCARD_ID=UR22C\nREASON=\n")).runs_configured_card
    for text in ("BACKEND=loopback\nREASON=absent\n", "BACKEND=loopback\nREASON=hat-missing\n"):
        assert not AudioBackend.read(_write(tmp_path, text)).runs_configured_card

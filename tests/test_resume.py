from pathlib import Path

import common.token as Token
from modalapi import resume
from pistomp.settings import Settings

PRESETS = {0: "Clean", 1: "Lead", 4: "Solo"}


def test_take_returns_stored_snapshot_once(tmp_path: Path):
    settings = Settings(str(tmp_path))
    resume.store(settings, "/b/rig.pedalboard", "Solo")

    assert resume.take(settings, "/b/rig.pedalboard", PRESETS) == 4
    assert resume.take(settings, "/b/rig.pedalboard", PRESETS) is None


def test_take_survives_a_reload_from_disk(tmp_path: Path):
    resume.store(Settings(str(tmp_path)), "/b/rig.pedalboard", "Lead")

    assert resume.take(Settings(str(tmp_path)), "/b/rig.pedalboard", PRESETS) == 1


def test_other_bundle_is_ignored_and_cleared(tmp_path: Path):
    settings = Settings(str(tmp_path))
    resume.store(settings, "/b/rig.pedalboard", "Solo")

    assert resume.take(settings, "/b/other.pedalboard", PRESETS) is None
    assert settings.get_setting(Token.RESUME) is None


def test_missing_snapshot_is_ignored_and_cleared(tmp_path: Path):
    settings = Settings(str(tmp_path))
    resume.store(settings, "/b/rig.pedalboard", "Gone")

    assert resume.take(settings, "/b/rig.pedalboard", PRESETS) is None
    assert settings.get_setting(Token.RESUME) is None


def test_flush_reaches_disk_before_return(tmp_path: Path):
    settings = Settings(str(tmp_path))
    resume.store(settings, "/b/rig.pedalboard", "Solo")

    assert "Solo" in (tmp_path / "settings.yml").read_text()

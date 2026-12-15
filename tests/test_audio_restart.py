import threading
from pathlib import Path
from unittest.mock import MagicMock

import common.token as Token
from emulator.stubs import StubAudioSelect
from modalapi.audio_restart import AudioRestart, Where
from pistomp.audio_select import AudioSelectError
from pistomp.settings import Settings

WHERE = Where("/b/rig.pedalboard", "Rig", "Solo")


class Rig:
    def __init__(self, tmp_path: Path, where: Where | None = WHERE) -> None:
        self.settings = Settings(str(tmp_path))
        self.select = StubAudioSelect()
        self.guard = MagicMock()
        self.guard.backend_restart.side_effect = lambda title, go: go()
        self.errors: list[str] = []
        self.restart = AudioRestart(
            self.select, lambda: self.settings, self.guard, lambda: where, on_error=self.errors.append
        )
        self.restart._spawn = lambda target, w: self.restart._run(target, w)  # type: ignore[method-assign]


def test_resume_is_on_disk_before_the_helper_runs(tmp_path: Path):
    rig = Rig(tmp_path)
    seen: list[object] = []
    rig.select.select_device = lambda target: seen.append(Settings(str(tmp_path)).get_setting(Token.RESUME))  # type: ignore[method-assign]

    rig.restart.request("hw:CARD=UR22C")

    assert seen == [{"bundle": "/b/rig.pedalboard", "snapshot": "Solo"}]


def test_the_helper_gets_the_target(tmp_path: Path):
    rig = Rig(tmp_path)

    rig.restart.request("hw:CARD=UR22C")

    assert rig.select.calls == [("device", "hw:CARD=UR22C")]
    rig.guard.backend_restart.assert_called_once()
    assert rig.guard.backend_restart.call_args.args[0] == "Rig"


def test_no_board_means_no_resume_and_no_prompt(tmp_path: Path):
    rig = Rig(tmp_path, where=None)

    rig.restart.request("hw:0")

    assert rig.select.calls == [("device", "hw:0")]
    assert rig.settings.get_setting(Token.RESUME) is None
    rig.guard.backend_restart.assert_not_called()


def test_nothing_runs_until_the_guard_lets_it_go(tmp_path: Path):
    rig = Rig(tmp_path)
    rig.guard.backend_restart.side_effect = None

    rig.restart.request("hw:0")

    assert rig.select.calls == []
    assert rig.settings.get_setting(Token.RESUME) is None


def test_a_failed_change_clears_the_resume_and_reports_once(tmp_path: Path):
    rig = Rig(tmp_path)

    def fail(target: str) -> None:
        raise AudioSelectError("exited 1")

    rig.select.select_device = fail  # type: ignore[method-assign]

    rig.restart.request("hw:CARD=Gone")
    rig.restart.poll()
    rig.restart.poll()

    assert rig.settings.get_setting(Token.RESUME) is None
    assert rig.errors == ["Audio device change failed"]


def test_the_helper_runs_off_the_calling_thread(tmp_path: Path):
    rig = Rig(tmp_path)
    del rig.restart._spawn
    ran = threading.Event()
    threads: list[str] = []

    def record(target: str) -> None:
        threads.append(threading.current_thread().name)
        ran.set()

    rig.select.select_device = record  # type: ignore[method-assign]

    rig.restart.request("hw:0")

    assert ran.wait(2)
    assert threads == ["audio-restart"]

import subprocess
import zipfile
from pathlib import Path

import pytest

from modalapi.archive import ArchiveJob

SCRIPT = Path(__file__).parent.parent / "util" / "data-restore.sh"
OURS = "hardware:\n  version: 2.0\n"


@pytest.mark.parametrize(
    "theirs, restored",
    [
        ("hardware:\n  version: 2.1\n", True),
        ("hardware:\n  version: 3.0\n", False),
        ("hardware: [\n", False),
    ],
)
def test_restore_takes_only_a_config_for_this_hardware(tmp_path, monkeypatch, theirs, restored):
    archive = tmp_path / "backup.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("config/default_config.yml", theirs)
        zf.writestr("banks.json", "{}")
    config = tmp_path / "data" / "config" / "default_config.yml"
    config.parent.mkdir(parents=True)
    config.write_text(OURS)

    argv: list[str] = []
    monkeypatch.setattr(ArchiveJob, "__init__", lambda self, args, *_: argv.extend(args))
    ArchiveJob.restore(str(SCRIPT), "pistomp", str(archive), str(tmp_path / "data"), 2.0)
    assert argv[:3] == ["sudo", "-u", "pistomp"]
    subprocess.run(argv[3:], check=True)

    assert config.read_text() == (theirs if restored else OURS)
    assert (tmp_path / "data" / "banks.json").exists()

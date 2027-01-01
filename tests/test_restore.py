import subprocess
import zipfile
from pathlib import Path

import pytest

from modalapi.archive import ArchiveJob

SCRIPT = Path(__file__).parent.parent / "util" / "data-restore.sh"
CONFIG = "config/default_config.yml"
OURS = "hardware:\n  version: 2.0\n"


@pytest.fixture
def restore(tmp_path, monkeypatch):
    """Restore an archive over a v2 pedal's data with the real script. Returns the data directory."""
    data = tmp_path / "data"
    (data / CONFIG).parent.mkdir(parents=True)
    (data / CONFIG).write_text(OURS)

    def run(archive: Path) -> Path:
        argv: list[str] = []
        monkeypatch.setattr(ArchiveJob, "__init__", lambda self, args, *_: argv.extend(args))
        ArchiveJob.restore(str(SCRIPT), "pistomp", str(archive), str(data), 2.0)
        assert argv[:3] == ["sudo", "-u", "pistomp"]
        subprocess.run(argv[3:], check=True)
        return data

    return run


@pytest.mark.parametrize(
    "theirs, restored",
    [
        ("hardware:\n  version: 2.1\n", True),
        ("hardware:\n  version: 3.0\n", False),
        ("hardware: [\n", False),
        ("hardware: 2.0\n", False),
        (None, False),
    ],
)
def test_restore_takes_only_a_config_for_this_hardware(tmp_path, restore, theirs, restored):
    archive = tmp_path / "backup.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        if theirs is not None:
            zf.writestr(CONFIG, theirs)
        zf.writestr("banks.json", "{}")

    data = restore(archive)

    assert (data / CONFIG).read_text() == (theirs if restored else OURS)
    assert (data / "banks.json").exists()


@pytest.mark.parametrize("compression", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
def test_a_config_damaged_in_the_zip_is_left_out(tmp_path, restore, compression):
    archive = tmp_path / "backup.zip"
    with zipfile.ZipFile(archive, "w", compression) as zf:
        zf.writestr(CONFIG, OURS + "# padding\n" * 40)
        zf.writestr("banks.json", "{}")
    damaged = bytearray(archive.read_bytes())
    start = damaged.index(CONFIG.encode()) + len(CONFIG)
    for i in range(start + 5, start + 11):
        damaged[i] ^= 0xFF
    archive.write_bytes(damaged)

    data = restore(archive)

    assert (data / CONFIG).read_text() == OURS
    assert (data / "banks.json").exists()

import threading
import time
from pathlib import Path

import pytest
import yaml

import pistomp.settings
from pistomp.settings import Settings


def test_a_write_in_progress_is_not_interleaved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    real_dump = yaml.dump

    def dump_in_two_writes(data, stream):
        text = real_dump(data)
        half = len(text) // 2
        stream.write(text[:half])
        stream.flush()
        time.sleep(0.05)
        stream.write(text[half:])

    monkeypatch.setattr(pistomp.settings.yaml, "dump", dump_in_two_writes)
    settings = Settings(data_dir=str(tmp_path))

    def write(i: int) -> None:
        time.sleep(0.02 * i)
        settings.set_setting(f"key{9 - i}", f"value-{i}")

    writers = [threading.Thread(target=write, args=(i,)) for i in range(3)]
    for t in writers:
        t.start()
    for t in writers:
        t.join()

    on_disk = yaml.safe_load((tmp_path / "settings.yml").read_text())
    assert on_disk == {f"key{9 - i}": f"value-{i}" for i in range(3)}

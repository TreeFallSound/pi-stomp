"""Structs that C and Python share have the same layout in both."""

import ctypes
import subprocess
from pathlib import Path

import pytest

from pistomp.native import SOURCE_DIR, offline
from pistomp.native.pair_ring import PairFrame
from pistomp.tuner.client import TunerFrame


@pytest.mark.parametrize(
    "header, struct, mirror",
    [
        ("pair_ring.h", "pair_frame", PairFrame),
        ("tuner_frame.h", "tuner_frame", TunerFrame),
        ("pitch.h", "pitch", offline.Pitch),
        ("click.h", "click", offline.Click),
        ("click.h", "transport", offline.Transport),
    ],
)
def test_same_layout(header: str, struct: str, mirror: type[ctypes.Structure], tmp_path: Path) -> None:
    names = [field[0] for field in mirror._fields_]
    prints = "".join(
        f'printf("{name} %zu %zu\\n", offsetof(struct {struct}, {name}), sizeof(((struct {struct} *)0)->{name}));'
        for name in names
    )
    source, binary = tmp_path / "layout.c", tmp_path / "layout"
    source.write_text(
        f'#include <stddef.h>\n#include <stdio.h>\n#include "{header}"\n'
        f'int main(void) {{ {prints} printf("total %zu\\n", sizeof(struct {struct})); }}\n'
    )
    subprocess.run(["cc", "-I", str(SOURCE_DIR), "-o", str(binary), str(source)], check=True)
    in_c = subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout.splitlines()

    fields = [(name, vars(mirror)[name]) for name in names]
    assert in_c == [f"{name} {f.offset} {f.size}" for name, f in fields] + [f"total {ctypes.sizeof(mirror)}"]


def test_pitch_frame_length() -> None:
    assert f"#define PITCH_FRAME {offline.PITCH_FRAME} " in (SOURCE_DIR / "pitch.h").read_text()
    assert f"#define PITCH_RATE_HZ {offline.PITCH_RATE_HZ}\n" in (SOURCE_DIR / "pitch.h").read_text()

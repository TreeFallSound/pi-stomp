"""The input meter's shared memory has the same layout in C and in Python."""

import ctypes
import subprocess
from pathlib import Path

import pistomp.inputmeter
from pistomp.inputmeter.ring import INPUTS, SLOTS, PeakFrame

_HEADER_DIR = Path(pistomp.inputmeter.__file__).parent

_PROGRAM = """
#include <stddef.h>
#include <stdio.h>
#include "peak_frame.h"
#define FIELD(f) printf(#f " %zu %zu\\n", offsetof(struct peak_frame, f), sizeof(((struct peak_frame *)0)->f))
int main(void)
{
    printf("INPUTS %d\\nSLOTS %d\\ntotal %zu\\n", INPUTS, SLOTS, sizeof(struct peak_frame));
    FIELD(write_index);
    FIELD(peaks);
}
"""


def test_c_and_python_agree_on_the_layout(tmp_path: Path) -> None:
    source, binary = tmp_path / "layout.c", tmp_path / "layout"
    source.write_text(_PROGRAM)
    subprocess.run(["cc", "-I", str(_HEADER_DIR), "-o", str(binary), str(source)], check=True)
    in_c = subprocess.run([str(binary)], check=True, capture_output=True, text=True).stdout.splitlines()

    fields = [
        f"{name} {offset.offset} {offset.size}"
        for name, offset in (("write_index", PeakFrame.write_index), ("peaks", PeakFrame.peaks))
    ]
    assert in_c == [f"INPUTS {INPUTS}", f"SLOTS {SLOTS}", f"total {ctypes.sizeof(PeakFrame)}", *fields]

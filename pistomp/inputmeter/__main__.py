# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of pi-stomp.
#
# pi-stomp is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# pi-stomp is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with pi-stomp.  If not, see <https://www.gnu.org/licenses/>.

"""Input peak meter: subprocess entry point.

Usage: python -m pistomp.inputmeter <shm_name>

Publishes the peak of every period on both capture ports. Exits 0 on a "stop"
line on stdin, EOF or SIGTERM, 1 if JACK is absent or goes away, 3 on bad arguments.
"""

from __future__ import annotations

import gc
import os
import signal
import sys

import numpy as np
import numpy.typing as npt

from pistomp.inputmeter.ring import PeakFrame, PeakWriter
from pistomp.process_client import attach_shm

CAPTURE_PORTS = ("system:capture_1", "system:capture_2")


def _on_sigterm(sig, frame) -> None:
    raise SystemExit(0)


def peak(samples: npt.NDArray[np.float32]) -> float:
    return max(float(samples.max()), -float(samples.min()))


def main() -> None:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <shm_name>", file=sys.stderr)
        sys.exit(3)
    signal.signal(signal.SIGTERM, _on_sigterm)

    import jack  # type: ignore[import-untyped]

    shm = attach_shm(sys.argv[1])
    assert shm.buf is not None
    frame = PeakFrame.from_buffer(shm.buf)
    writer = PeakWriter(frame)
    try:
        client = jack.Client("pistomp-inputmeter", no_start_server=True)
    except jack.JackError as e:
        print(f"inputmeter: JACK open failed: {e}", file=sys.stderr)
        sys.exit(1)
    first, second = (client.inports.register(f"in_{i}") for i in (1, 2))

    @client.set_process_callback
    def process(_frames: int) -> None:
        writer.write(peak(first.get_array()), peak(second.get_array()))  # pyright: ignore[reportAttributeAccessIssue]

    @client.set_shutdown_callback
    def shutdown(_status: jack.Status, _reason: str) -> None:
        os._exit(1)  # the main thread is blocked on stdin; the parent respawns us

    # A collection inside the callback would hold up the audio graph.
    gc.disable()
    client.activate()
    try:
        for source, port in zip(CAPTURE_PORTS, (first, second)):
            client.connect(source, port)
        for line in sys.stdin:
            if line.strip() == "stop":
                break
    finally:
        client.deactivate()
        client.close()


if __name__ == "__main__":
    main()

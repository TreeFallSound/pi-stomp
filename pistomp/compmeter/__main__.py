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

from __future__ import annotations

import signal
import sys

from pistomp.compmeter.ring import TapFrame, TapWriter
from pistomp.compmeter.source import build_source
from pistomp.process_client import attach_shm


def _on_sigterm(sig, frame) -> None:
    raise SystemExit(0)


def main() -> None:
    if len(sys.argv) != 5:
        print(f"Usage: {sys.argv[0]} <shm_name> <in_port> <out_port> <jack|tone[:gain_db]>", file=sys.stderr)
        sys.exit(3)
    shm_name, in_port, out_port, source_spec = sys.argv[1:]
    signal.signal(signal.SIGTERM, _on_sigterm)

    shm = attach_shm(shm_name)
    assert shm.buf is not None
    frame = TapFrame.from_buffer(shm.buf)
    writer = TapWriter(frame)
    source = build_source(source_spec, in_port, out_port, name="pistomp-compmeter")
    try:
        source.start(writer.write)
        # Block on stdin: an idle main thread never contends with the JACK callback for the GIL.
        for line in sys.stdin:
            if line.strip() == "stop":
                break
    finally:
        source.stop()
        writer.close()
        # close() raises BufferError while anything still references the mapping.
        del source, writer, frame
        shm.close()


if __name__ == "__main__":
    main()

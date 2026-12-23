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


"""NAM audio subprocess: the JACK client lives here, away from the UI's GIL.

Usage: python -m pistomp.nam <shm_name> [--wav=FILE --clip-dbfs=DB --silence-db=DB [--span=A,B]... [--out=FILE]]

With --wav, plays it to Out2 while recording In2. Without, only measures the inputs.
Send "stop" on stdin (or SIGTERM) to cancel; a cancelled recording writes nothing.
"""

from __future__ import annotations

import argparse
import select
import signal
import sys
import threading
from pathlib import Path

from pistomp.nam.capture_session import SAMPLE_RATE, CaptureSession
from pistomp.nam.client import Exit, NamFrame
from pistomp.nam.wavio import excerpt, load_wav_float32
from pistomp.process_client import attach_shm

_cancel = threading.Event()


def _on_sigterm(_sig: int, _frame: object) -> None:
    _cancel.set()


def _publish(session: CaptureSession, frame: NamFrame, noise: float = 0.0) -> None:
    peaks = session.take_peaks()
    if peaks is None and noise == 0.0:
        return
    frame.seq += 1
    if peaks is not None:
        frame.in1, frame.in2 = peaks
    frame.in2_max = session.in2_max
    frame.noise = noise
    frame.seconds = session.seconds
    frame.valid = 1
    frame.seq += 1


def _stop_requested() -> bool:
    if select.select([sys.stdin], [], [], 0.0)[0]:
        line = sys.stdin.readline()
        if not line or line.strip() == "stop":
            return True
    return _cancel.is_set()


def _run(session: CaptureSession, frame: NamFrame, out: str) -> Exit:
    session.start()
    try:
        while True:
            finished = session.wait(timeout=0.05)
            _publish(session, frame)
            if session.lost_server:
                return Exit.ERROR
            if session.clip_detected:
                return Exit.CLIPPED
            if out and session.dropped_out:
                return Exit.DROPPED_OUT
            if session.silence_detected:
                return Exit.SILENCE
            if finished:
                break
            if _stop_requested():
                return Exit.CANCELLED
    finally:
        session.stop()
    if out:
        session.write_wav(Path(out))
        _publish(session, frame, session.noise_rms())
    return Exit.DONE


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("shm_name")
    parser.add_argument("--wav")
    parser.add_argument("--clip-dbfs", type=float, default=0.0)
    parser.add_argument("--silence-db", type=float, default=0.0)
    parser.add_argument("--span", action="append", default=[])
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, _on_sigterm)

    shm = attach_shm(args.shm_name)
    assert shm.buf is not None
    frame = NamFrame.from_buffer(shm.buf)
    code = Exit.ERROR
    try:
        if args.wav is None:
            session = CaptureSession(None)
        else:
            samples = load_wav_float32(args.wav)
            if args.span:
                samples = excerpt(samples, [[int(float(s) * SAMPLE_RATE) for s in span.split(",")] for span in args.span])
            session = CaptureSession(samples, clip_dbfs=args.clip_dbfs, silence_db=args.silence_db)
        code = _run(session, frame, args.out)
    except Exception as exc:
        print(f"NAM capture error: {exc}", file=sys.stderr)
    finally:
        del frame
        shm.close()
    sys.exit(code)


if __name__ == "__main__":
    main()

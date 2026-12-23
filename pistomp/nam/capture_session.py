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


"""JACK client that measures both inputs and, given samples, plays them to Out2 while recording In2."""

from __future__ import annotations

import threading
import wave
from pathlib import Path

import numpy as np
import numpy.typing as npt

from pistomp.nam import routing

SAMPLE_RATE = 48000
_SETTLE_FRAMES = SAMPLE_RATE  # joining the graph makes other clients late
_SILENCE_ABORT_FRAMES = SAMPLE_RATE * 2  # accumulated silent frames; any other frame takes one back off
_MIN_OUT_MS = 10 ** (-50 / 10)  # judge silence only while the sweep is above -50 dBFS RMS

# T3K-sweep-v3 is silent from 7.7 s to 10.5 s. Skip the start, where the pedal is still ringing out.
_NOISE_SPAN_S = (8.5, 10.3)


def _peak(buf: npt.NDArray[np.float32]) -> float:
    # Not abs().max(), which would allocate in the audio thread.
    return max(float(np.max(buf)), float(-np.min(buf)))


class CaptureSession:
    def __init__(
        self,
        samples: npt.NDArray[np.float32] | None,
        *,
        clip_dbfs: float = 0.0,
        silence_db: float = 0.0,
        name: str = "pistomp-nam",
    ) -> None:
        """silence_db is how far In2's RMS must sit below the sweep's to count as no signal."""
        self._samples = samples
        self._client_name = name
        self._clip_level = 10 ** (clip_dbfs / 20)
        self._silence_ratio_sq = 10 ** (silence_db / 10)

        self._capture: npt.NDArray[np.float32] | None = None
        self._pos = 0
        self._settling = _SETTLE_FRAMES if samples is not None else 0
        self._offset = 0.0  # the codec's, which is louder than some pedals at the lowest gain
        self._silent_frames = 0
        self._next_cycle: int | None = None

        self._client = None
        self._done = threading.Event()
        self._silent = threading.Event()
        self._clipped = threading.Event()
        self._shutdown = threading.Event()
        self._dropped = threading.Event()

        # Written by the audio thread, read and reset by take_peaks().
        self._peak_in1 = 0.0
        self._peak_in2 = 0.0
        self._ran = False
        self._max_in2 = 0.0

    # ── lifecycle ─────────────────────────────────────────────────────────────

    def start(self) -> None:
        import jack  # type: ignore[import-untyped]

        client = jack.Client(self._client_name, no_start_server=True)
        self._client = client
        if client.samplerate != SAMPLE_RATE:
            raise RuntimeError(f"JACK sample rate is {client.samplerate}, expected {SAMPLE_RATE}")

        in1 = client.inports.register("in_1")
        in2 = client.inports.register("in_2")
        out = client.outports.register("out") if self._samples is not None else None

        if self._samples is not None:
            # Not trimmed by the round trip: the NAM trainer finds the delay from the clicks in the sweep.
            self._capture = np.zeros(len(self._samples), dtype=np.float32)

        @client.set_process_callback
        def process(frames: int) -> None:
            pedal = in2.get_array()  # type: ignore[attr-defined]
            if self._settle(pedal):
                if out is not None:
                    out.get_array()[:] = 0.0  # type: ignore[attr-defined]
                return
            guitar = in1.get_array()  # type: ignore[attr-defined]
            self._measure(guitar, pedal)
            if out is not None:
                self._play(out.get_array(), pedal)  # type: ignore[attr-defined]
            self._check_cycle(client.last_frame_time, client.frames_since_cycle_start, frames)

        @client.set_shutdown_callback
        def shutdown(_status: object, _reason: str) -> None:
            self._shutdown.set()
            self._done.set()

        client.activate()
        client.connect(routing.IN1, in1)
        client.connect(routing.IN2, in2)
        if out is not None:
            client.connect(out, routing.OUT2)

    def wait(self, timeout: float | None = None) -> bool:
        """Block until the end of the samples or `timeout` seconds. True at the end."""
        return self._done.wait(timeout=timeout)

    def stop(self) -> None:
        if self._client is None:
            return
        try:
            self._client.deactivate()
            self._client.close()
        except Exception:
            pass
        self._client = None

    # ── audio thread ──────────────────────────────────────────────────────────

    def _settle(self, in2: npt.NDArray[np.float32]) -> bool:
        if self._settling <= 0:
            return False
        self._settling -= len(in2)
        self._offset += float(np.sum(in2)) / _SETTLE_FRAMES
        return True

    def _check_cycle(self, start: int, elapsed: int, frames: int) -> None:
        """Notice a cycle we missed or finished late. JACK's xrun callback also reports other
        clients being late, which does the recording no harm."""
        missed = self._next_cycle is not None and start != self._next_cycle
        if missed or elapsed >= frames:
            self._dropped.set()
        self._next_cycle = (start + frames) % 2**32

    def _measure(self, in1: npt.NDArray[np.float32], in2: npt.NDArray[np.float32]) -> None:
        peak = _peak(in2)
        self._peak_in1 = max(self._peak_in1, _peak(in1))
        self._peak_in2 = max(self._peak_in2, peak)
        self._max_in2 = max(self._max_in2, peak)
        self._ran = True
        if self._samples is not None and peak >= self._clip_level:
            self._clipped.set()

    def _play(self, out: npt.NDArray[np.float32], in2: npt.NDArray[np.float32]) -> None:
        samples, capture = self._samples, self._capture
        assert samples is not None and capture is not None
        pos, frames = self._pos, len(out)

        take = max(0, min(frames, len(samples) - pos))
        sent = samples[pos : pos + take]
        out[:take] = sent
        out[take:] = 0.0
        capture[pos : pos + take] = in2[:take]
        self._check_silence(sent, in2)

        self._pos = pos + frames
        if self._pos >= len(samples):
            self._done.set()

    def _check_silence(self, sent: npt.NDArray[np.float32], in2: npt.NDArray[np.float32]) -> None:
        frames = len(in2)
        sent_ss = float(np.dot(sent, sent))
        if sent_ss < frames * _MIN_OUT_MS:
            return
        in2_ss = float(np.dot(in2, in2)) - 2 * self._offset * float(np.sum(in2)) + frames * self._offset**2
        if in2_ss >= sent_ss * self._silence_ratio_sq:
            self._silent_frames = max(0, self._silent_frames - frames)
            return
        self._silent_frames += frames
        if self._silent_frames >= _SILENCE_ABORT_FRAMES:
            self._silent.set()

    # ── results ───────────────────────────────────────────────────────────────

    @property
    def silence_detected(self) -> bool:
        return self._silent.is_set()

    @property
    def clip_detected(self) -> bool:
        return self._clipped.is_set()

    @property
    def dropped_out(self) -> bool:
        return self._dropped.is_set()

    @property
    def lost_server(self) -> bool:
        return self._shutdown.is_set()

    @property
    def in2_max(self) -> float:
        return self._max_in2

    @property
    def seconds(self) -> float:
        return self._pos / SAMPLE_RATE

    def take_peaks(self) -> tuple[float, float] | None:
        """(in1, in2) since the last call, or None if no audio ran."""
        if not self._ran:
            return None
        peaks = self._peak_in1, self._peak_in2
        self._peak_in1 = self._peak_in2 = 0.0
        self._ran = False
        return peaks

    def noise_rms(self) -> float:
        assert self._capture is not None, "nothing was recorded"
        start, end = (int(s * SAMPLE_RATE) for s in _NOISE_SPAN_S)
        quiet = self._capture[start:end]
        # std, not RMS: the codec's constant offset is louder than the noise, and silent.
        return float(np.std(quiet)) if len(quiet) else 0.0

    def write_wav(self, path: Path) -> None:
        """Write the recording as 24-bit / 48 kHz / mono."""
        assert self._capture is not None, "nothing was recorded"
        # float32 → int32 left-shifted by 8, then extract bytes [1,2,3] for 24-bit
        int32 = np.clip(self._capture * (2**31), -(2**31), 2**31 - 1).astype(np.int32)
        raw = int32.view(np.uint8).reshape(-1, 4)[:, 1:].tobytes()
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(3)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(raw)

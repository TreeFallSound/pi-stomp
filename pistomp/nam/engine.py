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


"""Runs the NAM Capture page's audio on a worker thread: isolating the ports, setting
levels, listening and recording. The panel asks, then polls status()."""

from __future__ import annotations

import atexit
import logging
import math
import queue
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path

from pistomp.audiocard import Audiocard
from pistomp.nam import recovery, routing
from pistomp.nam.client import Exit, NamClient, Reading
from pistomp.nam.levels import IN2_MAX_DB, IN2_MIN_DB, IN2_STEP_DB, CodecLevels, in2_gain_for

REAMP_WAV = Path(__file__).resolve().parents[2] / "setup" / "nam" / "T3K-sweep-v3.wav"

# The loudest seconds of T3K-sweep-v3. Which of them a pedal peaks in depends on how hard it's driven.
_LOUD_SPANS_S = ((16.0, 19.0), (44.0, 46.0))
_SILENCE_DB = -15.0
_POLL_S = 0.05


class State(Enum):
    READY = auto()
    SETTING_LEVELS = auto()
    LISTENING = auto()
    RECORDING = auto()
    SAVED = auto()
    TOO_LOUD = auto()
    NO_SIGNAL = auto()
    CLIPPED = auto()
    DROPPED_OUT = auto()
    FAILED = auto()


@dataclass(frozen=True)
class Status:
    state: State = State.READY
    levels_set: bool = False
    in2_db: float | None = None  # dB below clipping: live, or the peak once levels are set
    in1_clipped: bool = False
    in2_clipped: bool = False
    path: Path | None = None
    peak_dbfs: float = 0.0
    noise_dbfs: float = 0.0
    clipped_at: float = 0.0


@dataclass
class _Run:
    """One press of a button. Its results are dropped once it is cancelled."""

    cancelled: threading.Event = field(default_factory=threading.Event)


def _db(level: float) -> float:
    return 20.0 * math.log10(max(level, 1e-6))


# Held while a page owns the ports, so one reopened at once waits for the last to put them back.
_ports = threading.Lock()


class NamCaptureEngine:
    def __init__(self, output_dir: Path | str, audiocard: Audiocard, out2_db: float) -> None:
        self._output_dir = Path(output_dir)
        self._card = audiocard
        self._codec = CodecLevels(audiocard)
        self._out2_db = out2_db
        self._applied_out2_db: float | None = None
        self._in2_gain = IN2_MIN_DB

        self._lock = threading.Lock()
        self._levels_db: float | None = None  # the peak Set levels ended on, while it still holds
        self._status = Status()
        self._run = _Run()
        self._jobs: queue.Queue[Callable[[], None] | None] = queue.Queue()
        self._worker = threading.Thread(target=self._work, daemon=True, name="nam-capture")

    # ── called by the panel ───────────────────────────────────────────────────

    def open(self) -> None:
        # The board stays silent if the app exits with the ports still isolated.
        atexit.register(self._close_and_wait)
        self._worker.start()

    def close(self) -> None:
        """Cancel, then put the routing and levels back. Doesn't wait for either."""
        self._run.cancelled.set()
        self._jobs.put(None)

    def status(self) -> Status:
        with self._lock:
            return self._status

    def set_out2(self, db: float) -> None:
        """Change the drive level. The levels set for the old one no longer apply."""
        self._out2_db = db
        with self._lock:
            self._levels_db = None
            if self._status.state is State.READY:
                self._status = self._ready()
        self._jobs.put(self._apply_out2)

    def set_levels(self) -> None:
        self._begin(State.SETTING_LEVELS, self._set_levels)

    def listen(self) -> None:
        self._begin(State.LISTENING, self._listen)

    def record(self, name: str) -> None:
        self._begin(State.RECORDING, lambda run: self._record(run, name))

    def cancel(self) -> None:
        """Stop at once, keeping nothing. Also leaves a result screen."""
        with self._lock:
            self._run.cancelled.set()
            self._status = self._ready()

    # ── worker ────────────────────────────────────────────────────────────────

    def _ready(self) -> Status:
        return Status(levels_set=self._levels_db is not None, in2_db=self._levels_db)

    def _begin(self, state: State, job: Callable[[_Run], None]) -> None:
        with self._lock:
            self._run.cancelled.set()
            run = self._run = _Run()
            if state is State.SETTING_LEVELS:
                self._levels_db = None
            self._status = Status(state)
        self._jobs.put(lambda: self._guard(run, job))

    def _publish(self, run: _Run, status: Status) -> None:
        with self._lock:
            if run.cancelled.is_set():
                return
            if status.in2_clipped or status.state in (State.CLIPPED, State.NO_SIGNAL):
                self._levels_db = None
            self._status = status

    def _publish_levels(self, run: _Run, peak_db: float) -> None:
        with self._lock:
            if not run.cancelled.is_set():
                self._levels_db = peak_db
                self._status = self._ready()

    def _guard(self, run: _Run, job: Callable[[_Run], None]) -> None:
        if run.cancelled.is_set():
            return
        try:
            job(run)
        except Exception:
            logging.exception("NAM capture failed")
            self._publish(run, Status(State.FAILED))

    def _work(self) -> None:
        with _ports:
            saved: routing.Saved = []
            try:
                saved = routing.to_isolate()
                recovery.remember(saved, self._codec.open())
                routing.isolate(saved)
                self._codec.set_in2(self._in2_gain)
                self._apply_out2()
                while (job := self._jobs.get()) is not None:
                    job()
            except Exception:
                logging.exception("NAM capture stopped")
            finally:
                self._codec.close()
                routing.restore(saved)
                recovery.forget()
                atexit.unregister(self._close_and_wait)

    def _close_and_wait(self) -> None:
        self.close()
        self._worker.join(timeout=8.0)

    def _apply_out2(self) -> None:
        db = self._out2_db
        if db != self._applied_out2_db:
            self._codec.set_out2(db)
            self._applied_out2_db = db

    def _supervise(
        self, run: _Run, client: NamClient, on_reading: Callable[[Reading], None]
    ) -> tuple[Exit, Reading | None]:
        """Follow a started client until it exits or the run is cancelled."""
        try:
            while (code := client.poll()) is None:
                if run.cancelled.is_set():
                    return Exit.CANCELLED, None
                reading = client.reading()
                if reading is not None:
                    on_reading(reading)
                time.sleep(_POLL_S)
            return Exit.of(code), client.reading()
        finally:
            client.stop()

    def _play(
        self,
        run: _Run,
        silence_db: float,
        on_reading: Callable[[Reading], None],
        *,
        spans: Sequence[tuple[float, float]] = (),
        out: str = "",
    ) -> tuple[Exit, Reading | None]:
        routing.connect(routing.IN2, routing.OUT1)
        try:
            client = NamClient()
            client.play(
                str(REAMP_WAV), clip_dbfs=self._card.clip_dbfs(self._in2_gain), silence_db=silence_db, spans=spans, out=out
            )
            return self._supervise(run, client, on_reading)
        finally:
            routing.disconnect(routing.IN2, routing.OUT1)

    def _below_clip(self, level: float) -> float:
        return _db(level) - self._card.clip_dbfs(self._in2_gain)

    def _use_in2_gain(self, gain: float) -> None:
        self._codec.set_in2(gain)
        self._in2_gain = gain

    def _set_levels(self, run: _Run) -> None:
        """Measure at the lowest gain, then check the gain that calls for."""

        def show(reading: Reading) -> None:
            self._publish(run, Status(State.SETTING_LEVELS, in2_db=self._below_clip(reading.in2)))

        self._use_in2_gain(IN2_MIN_DB)
        # A quiet pedal isn't silent if the gain still to come would bring it up.
        silence_db = _SILENCE_DB - (IN2_MAX_DB - IN2_MIN_DB)
        code, reading = self._play(run, silence_db, show, spans=_LOUD_SPANS_S)
        if code is Exit.CLIPPED:
            self._publish(run, Status(State.TOO_LOUD))
            return
        at_lowest = reading
        if code is Exit.DONE and reading is not None:
            gain = in2_gain_for(_db(reading.in2_max))
            while gain > IN2_MIN_DB:
                self._use_in2_gain(gain)
                code, reading = self._play(run, _SILENCE_DB, show, spans=_LOUD_SPANS_S)
                if code is not Exit.CLIPPED:
                    break
                gain -= 2 * IN2_STEP_DB
            else:
                self._use_in2_gain(IN2_MIN_DB)
                code, reading = Exit.DONE, at_lowest

        if code is Exit.DONE and reading is not None:
            self._publish_levels(run, self._below_clip(reading.in2_max))
        elif code is Exit.SILENCE:
            self._publish(run, Status(State.NO_SIGNAL))
        else:
            self._publish(run, Status(State.FAILED))

    def _listen(self, run: _Run) -> None:
        in1_clip = self._card.clip_dbfs(self._codec.in1_gain)

        def show(reading: Reading) -> None:
            self._apply_out2()
            below = self._below_clip(reading.in2)
            self._publish(
                run,
                Status(
                    State.LISTENING, in2_db=below, in1_clipped=_db(reading.in1) >= in1_clip, in2_clipped=below >= 0.0
                ),
            )

        path = ((routing.IN1, routing.OUT2), (routing.IN2, routing.OUT1))
        for src, dst in path:
            routing.connect(src, dst)
        try:
            client = NamClient()
            client.listen()
            self._supervise(run, client, show)
        finally:
            for src, dst in path:
                routing.disconnect(src, dst)
        self._publish(run, Status(State.FAILED))

    def _record(self, run: _Run, name: str) -> None:
        out = self._new_path(name)
        code, reading = self._play(run, _SILENCE_DB, lambda _: None, out=str(out))
        if run.cancelled.is_set():
            out.unlink(missing_ok=True)
        elif code is Exit.DONE and reading is not None:
            self._publish(
                run,
                Status(
                    State.SAVED,
                    path=out,
                    peak_dbfs=_db(reading.in2_max),
                    noise_dbfs=_db(reading.noise),
                ),
            )
        elif code is Exit.CLIPPED:
            self._publish(run, Status(State.CLIPPED, clipped_at=reading.seconds if reading is not None else 0.0))
        elif code is Exit.SILENCE:
            self._publish(run, Status(State.NO_SIGNAL))
        elif code is Exit.DROPPED_OUT:
            self._publish(run, Status(State.DROPPED_OUT))
        else:
            self._publish(run, Status(State.FAILED))

    def _new_path(self, name: str) -> Path:
        safe = (name.strip() or "capture").replace("/", "_").replace("\\", "_")
        self._output_dir.mkdir(parents=True, exist_ok=True)
        path = self._output_dir / f"{safe}.wav"
        n = 2
        while path.exists():
            path = self._output_dir / f"{safe}-{n}.wav"
            n += 1
        return path

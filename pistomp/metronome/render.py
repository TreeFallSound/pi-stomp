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

import argparse
import wave
from pathlib import Path

import numpy as np

from pistomp.native.offline import ClickRenderer, Transport


class RenderSpec:
    def __init__(
        self,
        bpm: float,
        frames: int,
        beats_per_bar: int,
        duration_s: float,
        samplerate: int,
        ticks_per_beat: float,
        tick_mode: str,
        tempo_changes: list[tuple[float, float]] | None = None,
        grid_restarts: list[float] | None = None,
    ) -> None:
        self.bpm = bpm
        self.frames = frames
        self.beats_per_bar = beats_per_bar
        self.duration_s = duration_s
        self.samplerate = samplerate
        self.ticks_per_beat = ticks_per_beat
        self.tick_mode = tick_mode
        self._segments = self._build_segments(tempo_changes or [], grid_restarts or [])

    @property
    def samples_per_beat(self) -> float:
        return self.samplerate * 60.0 / self.bpm

    def _build_segments(
        self, tempo_changes: list[tuple[float, float]], grid_restarts: list[float]
    ) -> list[tuple[int, float, float]]:
        """Make the list of (start frame, beats at that frame, bpm).

        A tempo change keeps the beat phase. A grid restart sets the beat
        position back to zero. A real timebase master does the same.
        """
        events: list[tuple[int, str, float]] = []
        for at_s, new_bpm in tempo_changes:
            events.append((int(at_s * self.samplerate), "tempo", new_bpm))
        for at_s in grid_restarts:
            events.append((int(at_s * self.samplerate), "restart", 0.0))
        events.sort(key=lambda event: event[0])

        segments = [(0, 0.0, self.bpm)]
        for frame, kind, value in events:
            start, beats_at_start, bpm = segments[-1]
            beats = beats_at_start + (frame - start) * bpm / (self.samplerate * 60.0)
            if kind == "tempo":
                segments.append((frame, beats, value))
            else:
                segments.append((frame, 0.0, bpm))
        return segments

    def beats_at(self, frame: int) -> tuple[float, float]:
        """Give the beat position and the tempo at this frame."""
        start, beats_at_start, bpm = self._segments[0]
        for segment in self._segments:
            if segment[0] <= frame:
                start, beats_at_start, bpm = segment
            else:
                break
        return beats_at_start + (frame - start) * bpm / (self.samplerate * 60.0), bpm

    def transport_at(self, frame: int) -> Transport:
        beats, bpm = self.beats_at(frame)
        whole = int(beats)
        # JACK holds the tick as an int32. "float" models a master that does not
        # round it, which hides the error the rounding causes.
        tick = (beats - whole) * self.ticks_per_beat
        return Transport(
            rolling=1,
            frame=frame,
            bar=whole // self.beats_per_bar + 1,
            beat=whole % self.beats_per_bar + 1,
            tick=int(tick) if self.tick_mode == "int" else tick,
            ticks_per_beat=self.ticks_per_beat,
            beats_per_bar=self.beats_per_bar,
            beats_per_minute=bpm,
        )


def render(spec: RenderSpec) -> np.ndarray:
    renderer = ClickRenderer(spec.samplerate)
    out = np.zeros(int(spec.duration_s * spec.samplerate) // spec.frames * spec.frames, dtype=np.float32)
    for frame in range(0, len(out), spec.frames):
        renderer.render(spec.transport_at(frame), 1.0, out[frame : frame + spec.frames])
    return out


def write_wav(path: Path, audio: np.ndarray, samplerate: int) -> None:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(samplerate)
        handle.writeframes(pcm.tobytes())


def main() -> None:
    """Render a metronome WAV file for testing."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--out", type=Path, default=Path("metronome.wav"))
    parser.add_argument("--bpm", type=float, default=120.0)
    parser.add_argument("--frames", type=int, default=256, help="JACK buffer size")
    parser.add_argument("--beats-per-bar", type=int, default=4)
    parser.add_argument("--duration", type=float, default=8.5, help="seconds")
    parser.add_argument("--samplerate", type=int, default=48000)
    parser.add_argument("--ticks-per-beat", type=float, default=1920.0)
    parser.add_argument("--tick-mode", choices=("int", "float"), default="int")
    parser.add_argument(
        "--tempo-change",
        action="append",
        default=[],
        metavar="SEC:BPM",
        help="change the tempo at this time. The beat phase stays continuous",
    )
    parser.add_argument(
        "--restart-grid",
        action="append",
        default=[],
        type=float,
        metavar="SEC",
        help="set the beat position back to bar 1 beat 1 at this time",
    )
    args = parser.parse_args()

    tempo_changes = []
    for item in args.tempo_change:
        at_s, _, new_bpm = item.partition(":")
        tempo_changes.append((float(at_s), float(new_bpm)))

    spec = RenderSpec(
        args.bpm,
        args.frames,
        args.beats_per_bar,
        args.duration,
        args.samplerate,
        args.ticks_per_beat,
        args.tick_mode,
        tempo_changes,
        args.restart_grid,
    )
    audio = render(spec)
    write_wav(args.out, audio, args.samplerate)

    peak = float(np.abs(audio).max())
    clipped = int(np.count_nonzero(np.abs(audio) >= 1.0))
    print(
        f"{args.out}: {args.bpm} bpm, {args.frames} frames, tick={args.tick_mode} → peak={peak:.4f} clipped={clipped}"
    )


if __name__ == "__main__":
    main()

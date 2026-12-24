#!/usr/bin/env python3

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

"""Offline tuner analysis: run the tuner's own pitch tracker over a recorded WAV and
report what the display would show, frame by frame.

This runs pistomp/native/pitch.c, which the tuner runs on the device. Use it to
regression-check tuner changes against real plucked-string recordings instead
of guessing — e.g. record an open-string-to-12th-fret-harmonic sweep and watch
for octave excursions, attack settle time, and decay-tail flicker.

Requires the `soundfile` dev dependency (`uv sync`).

Examples:
    uv run python util/tuner_analyze.py recording.wav              # run-length timeline
    uv run python util/tuner_analyze.py recording.wav --mode stats # per-pluck stability
    uv run python util/tuner_analyze.py recording.wav --mode both
"""

import argparse
import os
import sys

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

import numpy as np
import soundfile as sf

from pistomp.native.offline import PITCH_FRAME, PITCH_RATE_HZ, PitchTracker
from pistomp.tuner.reading import TunerReading


def _track(path):
    """Feed `path` through the tuner's pitch tracker; return (sr, [(t, note, freq_hz), ...])."""
    data, sr = sf.read(path, dtype="float32", always_2d=True)
    x = data.mean(axis=1)  # downmix to mono
    peak = float(np.max(np.abs(x))) or 1.0
    x = (x / peak * 0.7).astype(np.float32)  # normalise to a sane input level

    tracker = PitchTracker(sr)
    samples = []
    for pos in range(0, len(x) - PITCH_FRAME + 1, sr // PITCH_RATE_HZ):
        hz = tracker.update(x[pos : pos + PITCH_FRAME])
        samples.append((pos / sr, TunerReading.of(hz, 0.0).note if hz else None, hz))
    return sr, samples


def _segments(samples, min_frames=5):
    """Split into runs of consecutive non-silent frames (a pluck ≈ one segment)."""
    segs, cur = [], []
    for s in samples:
        if s[1] is None:
            if cur:
                segs.append(cur)
                cur = []
        else:
            cur.append(s)
    if cur:
        segs.append(cur)
    return [s for s in segs if len(s) >= min_frames]


def timeline(samples):
    """Run-length view: collapse consecutive identical notes into one line.

    A long stable run = a clean lock. Short interruptions (50-100ms) inside a
    note are the attack/transition blips; a sustained wrong-octave run on a
    fading note is decay-tail flicker.
    """
    print(f"\n{'time':>7}  {'note':>4}  {'frames':>6}  {'dur':>6}   range")
    i = 0
    while i < len(samples):
        j = i
        while j < len(samples) and samples[j][1] == samples[i][1]:
            j += 1
        t0, note, dur = samples[i][0], samples[i][1], j - i
        if note is None:
            print(f"{t0:7.2f}  {'—':>4}  {dur:6d}  {dur * 50:5d}ms   (silence/reject)")
        else:
            freqs = [samples[k][2] for k in range(i, j)]
            print(f"{t0:7.2f}  {note:>4}  {dur:6d}  {dur * 50:5d}ms   {min(freqs):.1f}-{max(freqs):.1f}Hz")
        i = j


def stats(samples):
    """Per-pluck stability: settled note, steady-state jitter, peak-to-peak, worst excursion."""
    segs = _segments(samples)
    print(f"\n{'note':>5}  {'settledHz':>10}  {'jitter(c)':>9}  {'pk-pk(c)':>9}  {'maxExc(c)':>9}")
    worst = 0.0
    for s in segs:
        freqs = [d[2] for d in s]
        settled = float(np.median(freqs[len(freqs) // 3 :]))  # last-two-thirds median
        n = TunerReading.of(settled, 0.0)
        cents = [1200.0 * np.log2(f / n.ideal_hz) for f in freqs]
        steady = cents[max(1, len(cents) // 3) :]
        excursion = max(abs(c) for c in cents)
        worst = max(worst, excursion)
        print(
            f"{n.note:>5}  {settled:10.2f}  {np.std(steady):9.2f}  {max(steady) - min(steady):9.2f}  {excursion:9.1f}"
        )
    print(f"\n  worst excursion across all plucks: {worst:.0f} cents")
    print("  (large maxExc on a single segment is usually a decay-tail/transition blip,")
    print("   not steady-state — cross-check with --mode timeline)")


def main():
    ap = argparse.ArgumentParser(description="Analyse a tuner recording through the tuner's own pitch tracker.")
    ap.add_argument("wav", help="path to a mono/stereo WAV recording of plucked notes")
    ap.add_argument("--mode", choices=["timeline", "stats", "both"], default="timeline")
    args = ap.parse_args()

    sr, samples = _track(args.wav)
    print(f"# {args.wav}")
    print(f"# sr={sr}  dsp_rate={PITCH_RATE_HZ}Hz  frame={PITCH_FRAME}")
    if args.mode in ("timeline", "both"):
        timeline(samples)
    if args.mode in ("stats", "both"):
        stats(samples)


if __name__ == "__main__":
    main()

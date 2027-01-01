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

"""Measure the audio path of a pi-Stomp v3 with an IQaudIO (DA7212) codec.

Cable output 1 to input 1 and output 2 to input 2. Unplug headphones and
monitors: tones reach full scale. Copy this file to the pedal, then:

    PY=/opt/pistomp/venvs/pi-stomp/bin/python
    $PY measure_audio.py               # the pedal as it is
    $PY measure_audio.py noise imd     # some tests; --list describes them
    $PY measure_audio.py --volume -3   # with one codec setting changed
    $PY measure_audio.py --datasheet   # with the settings the datasheet used

Each run measures one setup. To compare two, run it twice. Only the settings
you name are changed, and they are put back afterwards. Stops pi-Stomp while it
runs, then restores the JACK connections and starts it again.
"""

from __future__ import annotations

import argparse
import ctypes
import fcntl
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, fields, replace
from functools import partial

import jack  # type: ignore[import-untyped]
import numpy as np
import numpy.typing as npt
import spidev  # type: ignore[import-untyped]

Array = npt.NDArray[np.float64]
Result = dict[str, object]

SERVICE = "mod-ala-pi-stomp"
RATE = 48000
TAIL = 4800
PLAYBACK = ("system:playback_1", "system:playback_2")
CAPTURE = ("system:capture_1", "system:capture_2")
VU_CHANNELS = (6, 7)

I2C_BUS = "/dev/i2c-1"
I2C_RDWR = 0x0707
CODEC_ADDR = 0x1A
CP_CTRL, CP_THRESHOLD, CP_DELAY = 0x47, 0x95, 0x96

TONE = 1000
STEP_S = 0.13  # one level of a sweep: settle, then a 100 ms window
WINDOW = 4800


# ── setup ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Setup:
    """Codec settings to change, gains in dB; None leaves one as it is."""

    input_gain: float | None = None
    mixer: float | None = None
    volume: float | None = None
    dac: float | None = None
    zero_cross: bool | None = None
    threshold: int | None = None
    supply: int | None = None
    delay: int | None = None


DATASHEET = Setup(
    input_gain=-3.0, mixer=-1.5, volume=-3.0, dac=0.0, zero_cross=True, threshold=0x10, supply=0xE1, delay=0x9D
)
GAINS = ("Aux", "Mixin PGA", "Headphone", "DAC")
ZERO_CROSS = "Aux ZC"


class _Msg(ctypes.Structure):
    _fields_ = [
        ("addr", ctypes.c_uint16),
        ("flags", ctypes.c_uint16),
        ("len", ctypes.c_uint16),
        ("buf", ctypes.POINTER(ctypes.c_uint8)),
    ]


class _Transfer(ctypes.Structure):
    _fields_ = [("msgs", ctypes.POINTER(_Msg)), ("count", ctypes.c_uint32)]


class Registers:
    """Codec registers that have no mixer control."""

    def __init__(self) -> None:
        self._loaded = not os.path.exists(I2C_BUS)
        if self._loaded:
            subprocess.check_call(["sudo", "/usr/sbin/modprobe", "i2c-dev"])
            time.sleep(1)
        subprocess.check_call(["sudo", "chmod", "a+rw", I2C_BUS])
        self._fd = os.open(I2C_BUS, os.O_RDWR)

    def _transfer(self, *parts: tuple[int, Sequence[int]]) -> list[list[int]]:
        bufs = [(ctypes.c_uint8 * len(data))(*data) for _, data in parts]
        msgs = (_Msg * len(parts))(
            *[_Msg(CODEC_ADDR, flags, len(b), b) for (flags, _), b in zip(parts, bufs)]
        )
        fcntl.ioctl(self._fd, I2C_RDWR, _Transfer(msgs, len(parts)))
        return [list(b) for b in bufs]

    def read(self, reg: int) -> int:
        return self._transfer((0, [reg]), (1, [0]))[1][0]

    def write(self, reg: int, value: int) -> None:
        self._transfer((0, [reg, value]))
        if self.read(reg) != value:
            raise RuntimeError(f"codec register {reg:#x} did not take {value:#x}")

    def close(self) -> None:
        os.close(self._fd)
        if self._loaded:
            subprocess.call(["sudo", "/usr/sbin/modprobe", "-r", "i2c-dev"])


def sget(control: str) -> str:
    return subprocess.check_output(["amixer", "-c", "0", "sget", control], text=True)


def sset(control: str, value: str) -> None:
    subprocess.check_call(["amixer", "-c", "0", "-q", "--", "sset", control, value])


def show_mixer() -> Result:
    shown: Result = {}
    for control in (*GAINS, ZERO_CROSS):
        found = re.findall(r"\[(-?[\d.]+dB|on|off)\]", sget(control))
        shown[control] = " ".join(dict.fromkeys(found))
        print(f"  {control:10} {shown[control]}")
    return shown


@contextmanager
def codec_settings(setup: Setup) -> Iterator[None]:
    """Change only what `setup` names, and put it back afterwards."""
    gains = zip(GAINS, (setup.input_gain, setup.mixer, setup.volume, setup.dac))
    regs = ((CP_CTRL, setup.supply), (CP_THRESHOLD, setup.threshold), (CP_DELAY, setup.delay))
    undo: list[Callable[[], None]] = []
    try:
        for control, gain in gains:
            if gain is None:
                continue
            raw = re.findall(r"Front (?:Left|Right): (?:Playback |Capture )?(\d+) \[", sget(control))
            if len(raw) != 2:
                raise RuntimeError(f"no stereo mixer control {control!r}; is this an IQaudIO codec?")
            undo.append(partial(sset, control, ",".join(raw)))
            sset(control, f"{gain}dB")
        if setup.zero_cross is not None:
            undo.append(partial(sset, ZERO_CROSS, "on" if "[on]" in sget(ZERO_CROSS) else "off"))
            sset(ZERO_CROSS, "on" if setup.zero_cross else "off")
        if any(value is not None for _, value in regs):
            codec = Registers()
            undo.append(codec.close)
            for reg, value in regs:
                if value is None:
                    continue
                undo.append(partial(codec.write, reg, codec.read(reg)))
                codec.write(reg, value)
        if undo:
            time.sleep(0.25)  # the codec ramps gain changes
        yield
    finally:
        for step in reversed(undo):
            step()


class Loop:
    """Plays a stereo signal while recording both inputs."""

    def __init__(self) -> None:
        self.client = jack.Client("measure-audio", no_start_server=True)
        if self.client.samplerate != RATE:
            raise RuntimeError(f"JACK runs at {self.client.samplerate} Hz, need {RATE}")
        self.xruns = 0
        self._outs = [self.client.outports.register(f"out_{i}") for i in (1, 2)]
        self._ins = [self.client.inports.register(f"in_{i}") for i in (1, 2)]
        self._play: npt.NDArray[np.float32] = np.zeros((2, 0), np.float32)
        self._rec: npt.NDArray[np.float32] = np.zeros((2, 0), np.float32)
        self._pos = 0
        self._done = threading.Event()
        self._saved: list[tuple[str, str]] = []
        self.client.set_process_callback(self._process)
        self.client.set_xrun_callback(self._xrun)

    def _xrun(self, _delay: float) -> None:
        self.xruns += 1

    def _process(self, frames: int) -> None:
        start, total = self._pos, self._rec.shape[1]
        end = min(start + frames, total)
        for k in (0, 1):
            out = self._outs[k].get_array()  # type: ignore[attr-defined]
            out[:] = 0
            if start < total:
                out[: end - start] = self._play[k, start:end]
                self._rec[k, start:end] = self._ins[k].get_array()[: end - start]  # type: ignore[attr-defined]
        if start < total:
            self._pos = end
            if end >= total:
                self._done.set()

    def open(self) -> None:
        self.client.activate()
        # The pedalboard would turn the cables into a feedback loop.
        for dst in PLAYBACK:
            for src in self.client.get_all_connections(self.client.get_port_by_name(dst)):
                self._saved.append((src.name, dst))
                self.client.disconnect(src.name, dst)
        for k in (0, 1):
            self.client.connect(self._outs[k], PLAYBACK[k])
            self.client.connect(CAPTURE[k], self._ins[k])

    def start(self, sig: Array) -> None:
        self._done.clear()
        self._pos = 1 << 60
        play = np.zeros((2, sig.shape[1] + TAIL), np.float32)
        play[:, : sig.shape[1]] = sig
        self._play = play
        self._rec = np.zeros_like(play)
        self._pos = 0

    @property
    def position(self) -> float:
        """Seconds into the current recording."""
        return self._pos / RATE

    @property
    def busy(self) -> bool:
        return not self._done.is_set()

    def finish(self) -> Array:
        if not self._done.wait(self._rec.shape[1] / RATE + 3):
            raise RuntimeError("JACK stopped delivering audio")
        return self._rec.astype(np.float64)

    def close(self) -> None:
        for k in (0, 1):
            try:
                self.client.disconnect(self._outs[k], PLAYBACK[k])
            except jack.JackError:
                pass
        for src, dst in self._saved:
            try:
                self.client.connect(src, dst)
            except jack.JackError as e:
                print(f"could not restore {src} -> {dst}: {e}", file=sys.stderr)
        self.client.deactivate()
        self.client.close()


class ControlAdc:
    def __init__(self) -> None:
        self._spi = spidev.SpiDev()
        self._spi.open(0, 1)
        self._spi.max_speed_hz = 1_000_000

    def read(self, channel: int) -> int:
        adc = self._spi.xfer2([1, (8 + channel) << 4, 0])
        return ((adc[1] & 3) << 8) + adc[2]

    def close(self) -> None:
        self._spi.close()


@dataclass
class Bench:
    loop: Loop
    adc: ControlAdc

    def record(self, sig: Array, during: Callable[[], None] | None = None) -> Array:
        """Play `sig`; `during` is called repeatedly until the recording ends."""
        for _ in range(3):
            before = self.loop.xruns
            self.loop.start(sig)
            while during is not None and self.loop.busy:
                during()
            rec = self.loop.finish()
            if self.loop.xruns == before:
                return rec
        raise RuntimeError("JACK keeps dropping audio; is something else running?")


# ── signals and analysis ─────────────────────────────────────────────────────


def db(ratio: float) -> float:
    return 20 * math.log10(max(ratio, 1e-9))


def amp(level: float) -> float:
    return 10 ** (level / 20)


def percent(level: float) -> str:
    return f"{100 * amp(level):.3g}%"


def fade(x: Array, n: int = 240) -> Array:
    ramp = np.linspace(0, 1, n)
    x = x.copy()
    x[:n] *= ramp
    x[-n:] *= ramp[::-1]
    return x


def tone(freq: float, level: float, seconds: float) -> Array:
    return fade(amp(level) * np.sin(2 * np.pi * freq * np.arange(int(seconds * RATE)) / RATE))


def silence(seconds: float) -> Array:
    return np.zeros(int(seconds * RATE))


def both(x: Array) -> Array:
    return np.stack([x, x])


def thdn(x: Array, freq: float) -> tuple[float, float]:
    """(tone level in dBFS, THD+N in dB re the tone), 20 Hz to 20 kHz. `freq` must fit the window."""
    a = np.abs(np.fft.rfft(x)) * 2 / len(x)
    k = round(freq * len(x) / RATE)
    low, high = 20 * len(x) // RATE, 20000 * len(x) // RATE
    rest = a[max(low, 1) : high + 1].copy()
    rest[k - max(low, 1)] = 0
    return db(float(a[k])), db(float(np.sqrt(np.sum(rest**2)) / max(a[k], 1e-9)))


def a_weight(f: npt.NDArray[np.floating]) -> Array:
    f2 = np.maximum(f, 1e-3) ** 2
    top = 12194**2 * f2**2
    return 10**0.1 * top / ((f2 + 20.6**2) * np.sqrt((f2 + 107.7**2) * (f2 + 737.9**2)) * (f2 + 12194**2))


def noise(x: Array, weighted: bool = True) -> float:
    """dB re a full-scale sine, 20 Hz to 20 kHz."""
    w = np.hanning(len(x))
    p = 4 * np.abs(np.fft.rfft((x - x.mean()) * w)) ** 2 / (np.sum(w**2) * len(x))
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    if weighted:
        p = p * a_weight(f) ** 2
    return 10 * math.log10(float(p[(f >= 20) & (f <= 20000)].sum()))


def steps(levels: Iterable[float], freq: float = TONE) -> Array:
    return both(np.concatenate([tone(freq, v, STEP_S) for v in levels]))


def step_window(rec: Array, k: int) -> Array:
    start = int((k * STEP_S + 0.025) * RATE)
    return rec[:, start : start + WINDOW]


def sweep(bench: Bench, levels: Sequence[float], freq: float = TONE) -> list[list[tuple[float, float]]]:
    """Per level, (tone level, THD+N) for each input."""
    rec = bench.record(steps(levels, freq))
    return [[thdn(x, freq) for x in step_window(rec, k)] for k in range(len(levels))]


def worst(row: list[tuple[float, float]]) -> float:
    return max(d for _, d in row)


def span(start: float, stop: float, step: float) -> list[float]:
    return [round(start + k * step, 3) for k in range(int(round((stop - start) / step)) + 1)]


def r1(values: Iterable[float]) -> list[float]:
    return [round(v, 1) for v in values]


# ── tests ────────────────────────────────────────────────────────────────────


def test_noise(b: Bench) -> Result:
    """Idle noise and dynamic range"""
    idle = r1(noise(x) for x in b.record(both(silence(1.5)))[:, TAIL:])
    rec = b.record(both(tone(TONE, -60, 2.2)))[:, TAIL : TAIL + 2 * RATE]
    ranges = []
    for x in rec:
        spec = np.fft.rfft(x)
        level = db(float(np.abs(spec[2 * TONE])) * 2 / len(x))
        spec[2 * TONE] = 0
        ranges.append(level + 60 - noise(np.fft.irfft(spec, len(x))))
    print(f"  idle {idle} dBFS(A), dynamic range {r1(ranges)} dB(A)")
    return {"idle": idle, "dynamic range": r1(ranges)}


def test_level(b: Bench) -> Result:
    """Level and distortion of a 1 kHz tone, by signal level"""
    levels = [*span(-60, -25, 5), *span(-20, 0, 1)]
    rows = sweep(b, levels)
    for v, row in zip(levels, rows):
        if v >= -12 or v % 20 == 0:
            print(f"  {v:6.1f} dBFS  returns at {r1(x for x, _ in row)} dBFS, distortion {[percent(d) for _, d in row]}")
    return {"levels": levels, "returned, thdn": rows}


def test_frequency(b: Bench) -> Result:
    """Distortion by frequency at -1 dBFS"""
    freqs = [20, 30, 40, 60, 80, 100, 200, 500, 1000, 2000, 3000, 4000, 5000, 6000]
    rec = b.record(both(np.concatenate([tone(f, -1, 0.4) for f in freqs])))
    rows = []
    for k, f in enumerate(freqs):
        start = int((k * 0.4 + 0.1) * RATE)
        rows.append([thdn(x[start : start + RATE // 5], f)[1] for x in rec])
        print(f"  {f:5d} Hz  {[percent(v) for v in rows[-1]]}")
    return {"frequencies": freqs, "thdn": rows}


def test_response(b: Bench) -> Result:
    """Frequency response, crosstalk and round-trip delay"""
    f1, f2, seconds = 10.0, 23800.0, 8.0
    t = np.arange(int(seconds * RATE)) / RATE
    rate = seconds / math.log(f2 / f1)
    chirp = fade(amp(-10) * np.sin(2 * np.pi * f1 * rate * (np.exp(t / rate) - 1)), 480)
    sig = np.concatenate([silence(0.2), chirp, silence(0.4)])
    n = 2**19
    ref = np.fft.rfft(sig, n)
    power = np.abs(ref) ** 2
    freqs = np.fft.rfftfreq(65536, 1 / RATE)
    window = np.ones(8448)  # around the impulse, to keep noise out
    window[:128] = np.hanning(256)[:128]
    window[-2048:] = np.hanning(4096)[2048:]
    out: Result = {"frequencies": [20, 50, 100, 1000, 5000, 10000, 20000]}
    for k, name in enumerate(("left", "right")):
        play = np.zeros((2, len(sig)))
        play[k] = sig
        rec = b.record(play)
        rec -= rec[:, 1500:9000].mean(axis=1, keepdims=True)
        irs = np.fft.irfft(np.fft.rfft(rec, n) * np.conj(ref) / (power + power.max() * 1e-10), n)
        peak = int(np.argmax(np.abs(irs[k])))
        spectra = np.abs(np.fft.rfft(np.roll(irs, 256 - peak, axis=1)[:, :8448] * window, 65536))
        at_1k = float(np.interp(1000, freqs, spectra[k]))
        response = [round(db(float(np.interp(f, freqs, spectra[k])) / at_1k), 2) for f in (20, 50, 100, 1000, 5000, 10000, 20000)]
        near = (freqs > 900) & (freqs < 1100)
        crosstalk = db(float(np.sqrt(np.mean(spectra[1 - k][near] ** 2))) / at_1k)
        out[name] = {"response": response, "crosstalk 1 kHz": round(crosstalk, 1), "delay ms": round(peak / 48, 2)}
        print(f"  {name:5} {out[name]}")
    return out


def test_imd(b: Bench) -> Result:
    """Intermodulation: 60 Hz + 7 kHz, and 19 + 20 kHz"""
    t = np.arange(RATE) / RATE
    smpte = amp(-1) * (0.8 * np.sin(2 * np.pi * 60 * t) + 0.2 * np.sin(2 * np.pi * 7000 * t))
    ccif = amp(-1) * 0.5 * (np.sin(2 * np.pi * 19000 * t) + np.sin(2 * np.pi * 20000 * t))
    rec = b.record(both(np.concatenate([fade(smpte), fade(ccif)])))
    out: dict[str, list[float]] = {"60 Hz + 7 kHz": [], "19 + 20 kHz": []}
    for x in rec:
        a, c = (np.abs(np.fft.rfft(x[s : s + RATE // 2])) for s in (RATE // 5, RATE + RATE // 5))
        side = sum((a[(7000 - 60 * k) // 2] + a[(7000 + 60 * k) // 2]) ** 2 for k in (1, 2, 3))
        out["60 Hz + 7 kHz"].append(round(db(math.sqrt(side) / a[3500]), 1))
        products = c[500] ** 2 + (c[9000] + c[10500]) ** 2
        out["19 + 20 kHz"].append(round(db(math.sqrt(products) / (c[9500] + c[10000])), 1))
    print(f"  {out}")
    return dict(out)


def test_burst(b: Bench) -> Result:
    """Distortion at the start and end of a note"""
    out: Result = {}
    for level in (-12, -6, -3, -1):
        rec = b.record(both(np.concatenate([silence(0.6), tone(TONE, level, 0.5)])))
        starts = [int((0.6 + at) * RATE) for at in (0.02, 0.12, 0.4)]
        row = r1(max(thdn(x[s : s + 2400], TONE)[1] for x in rec) for s in starts)
        out[f"{level}"] = row
        print(f"  {level:4d} dBFS, 20/120/400 ms into the note  {'  '.join(percent(v) for v in row)}")
    return out


def test_vu(b: Bench) -> Result:
    """VU meter: resting point, and its reading where the input distorts"""
    idle: tuple[list[int], list[int]] = ([], [])
    for _ in range(500):
        for k, channel in enumerate(VU_CHANNELS):
            idle[k].append(b.adc.read(channel))
        time.sleep(0.002)
    rest = [float(np.mean(v)) for v in idle]
    out: Result = {"resting point": [round(v, 2) for v in rest], "resting spread": [int(np.ptp(v)) for v in idle]}
    print(f"  {out}")
    for k in (0, 1):
        sig = np.zeros((2, RATE // 2))
        sig[k] = tone(TONE, -6, 0.5)
        swings: list[tuple[int, int]] = []
        b.record(sig, lambda: swings.append((b.adc.read(VU_CHANNELS[0]), b.adc.read(VU_CHANNELS[1]))))
        moved = [int(np.ptp([s[c] for s in swings])) for c in (0, 1)]
        out[f"input {k + 1} drives channel"] = VU_CHANNELS[int(np.argmax(moved))]
        print(f"  input {k + 1} moves channels {VU_CHANNELS} by {moved} counts")
    levels = span(-20, 0, 1)
    reads: list[tuple[float, int, int]] = []

    def watch() -> None:
        reads.append((b.loop.position, b.adc.read(VU_CHANNELS[0]), b.adc.read(VU_CHANNELS[1])))
        time.sleep(0.0005)

    rec = b.record(steps(levels), watch)
    limit = None
    for k in range(len(levels)):
        if worst([thdn(x, TONE) for x in step_window(rec, k)]) > -40:
            window = [r[1:] for r in reads if k * STEP_S + 0.03 < r[0] < (k + 1) * STEP_S - 0.01]
            counts = [float(np.mean([abs(w[c] - rest[c]) for w in window])) for c in (0, 1)]
            limit = {"signal level": levels[k], "counts": r1(counts)}
            break
    out["1% distortion"] = limit
    print(f"  1% distortion at {limit or 'no level tried'}")
    return out


def test_adc_leak(b: Bench) -> Result:
    """Noise added by reading the control ADC every 11 ms"""

    def comb(rec: Array) -> list[float]:
        total = []
        for x in rec[:, 7200:-TAIL]:
            w = np.hanning(len(x))
            p = 4 * np.abs(np.fft.rfft((x - x.mean()) * w)) ** 2 / (np.sum(w**2) * len(x))
            f = np.fft.rfftfreq(len(x), 1 / RATE)
            power = 0.0
            for h in np.arange(1000 / 11, 20000, 1000 / 11):
                if abs(h - round(h / 250) * 250) < 2.5:
                    continue  # shared with JACK's period and the kernel tick
                line, around = np.abs(f - h) <= 0.8, (np.abs(f - h) > 2) & (np.abs(f - h) < 9)
                power += float(p[line].sum() - p[around].mean() * line.sum())
            total.append(10 * math.log10(max(power, 1e-11)))
        return r1(total)

    def poll() -> None:
        nonlocal due
        for channel in range(5):
            b.adc.read(channel)
        due += 0.011
        time.sleep(max(0.0, due - time.monotonic()))

    quiet = comb(b.record(both(silence(3))))
    due = time.monotonic()
    polled = comb(b.record(both(silence(3)), poll))
    print(f"  not reading {quiet} dBFS, reading {polled} dBFS (-110 is nothing found)")
    return {"not reading": quiet, "reading": polled}


TESTS: dict[str, Callable[[Bench], Result]] = {
    "noise": test_noise,
    "level": test_level,
    "frequency": test_frequency,
    "response": test_response,
    "imd": test_imd,
    "burst": test_burst,
    "vu": test_vu,
    "adc-leak": test_adc_leak,
}


# ── main ─────────────────────────────────────────────────────────────────────


def check_cables(bench: Bench) -> None:
    for k in (0, 1):
        sig = np.zeros((2, int(0.3 * RATE)))
        sig[k] = tone(TONE, -30, 0.3)
        heard = [thdn(x, TONE)[0] for x in bench.record(sig)[:, 4800:9600]]
        if heard[k] < -80 or heard[k] < heard[1 - k] + 20:
            raise SystemExit(f"output {k + 1} is not reaching input {k + 1} (heard {r1(heard)} dBFS); check the cables and the volume")


def parse_args() -> tuple[list[str], Setup, str | None]:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tests", nargs="*", metavar="TEST", help="tests to run (default: all)")
    ap.add_argument("--list", action="store_true", help="list the tests")
    ap.add_argument("--json", metavar="FILE", help="write every result here")
    change = ap.add_argument_group("codec settings to change for this run (default: none)")
    change.add_argument("--datasheet", action="store_true", help="all of the datasheet's settings; the rest override them")
    for name, text in (("input-gain", "Input Gain"), ("mixer", "mixer stage"), ("volume", "Output Volume"), ("dac", "DAC")):
        change.add_argument(f"--{name}", type=float, metavar="DB", help=f"{text}, in dB")
    change.add_argument("--zero-cross", action=argparse.BooleanOptionalAction, help="Input Gain zero-crossing")
    for name, reg in (("threshold", CP_THRESHOLD), ("supply", CP_CTRL), ("delay", CP_DELAY)):
        change.add_argument(f"--{name}", type=lambda s: int(s, 0), metavar="BYTE", help=f"amp {name}, register {reg:#x}")
    args = ap.parse_args()
    if args.list:
        for name, test in TESTS.items():
            print(f"{name:12} {test.__doc__}")
        raise SystemExit
    if unknown := [t for t in args.tests if t not in TESTS]:
        ap.error(f"unknown test: {', '.join(unknown)} (see --list)")
    given = vars(args)
    named = {f.name: given[f.name] for f in fields(Setup) if given[f.name] is not None}
    return args.tests, replace(DATASHEET if args.datasheet else Setup(), **named), args.json


def main() -> int:
    tests, setup, path = parse_args()
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: sys.exit(1))
    os.environ.setdefault("JACK_PROMISCUOUS_SERVER", "jack")
    was_running = subprocess.run(["systemctl", "is-active", "--quiet", SERVICE], check=False).returncode == 0
    results: dict[str, Result] = {}
    try:
        if was_running:
            subprocess.check_call(["sudo", "systemctl", "stop", SERVICE])
        bench = Bench(Loop(), ControlAdc())
        try:
            bench.loop.open()
            with codec_settings(setup):
                print("settings: " + ("changed for this run" if setup != Setup() else "as they are on this pedal"))
                results["settings"] = show_mixer()
                check_cables(bench)
                for name in tests or TESTS:
                    print(f"\n{name}: {TESTS[name].__doc__}", flush=True)
                    results[name] = TESTS[name](bench)
        finally:
            bench.loop.close()
            bench.adc.close()
    finally:
        if path and results:
            with open(path, "w") as f:
                json.dump(results, f, indent=1)
        if was_running:
            subprocess.call(["sudo", "systemctl", "start", SERVICE])
    return 0


if __name__ == "__main__":
    sys.exit(main())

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

    /opt/pistomp/venvs/pi-stomp/bin/python measure_audio.py --list
    /opt/pistomp/venvs/pi-stomp/bin/python measure_audio.py            # everything
    /opt/pistomp/venvs/pi-stomp/bin/python measure_audio.py noise imd  # some tests
    /opt/pistomp/venvs/pi-stomp/bin/python measure_audio.py --as-is    # at the pedal's own settings

Stops pi-Stomp while it runs, then restores the mixer, codec registers and
JACK connections and starts it again.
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
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace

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
    """Codec settings; gains in dB. Defaults are the datasheet's recommendation."""

    input_gain: float = -3.0
    mixer: float = -1.5
    volume: float = -3.0
    dac: float = 0.0
    threshold: int = 0x10
    supply: int = 0xE1
    delay: int = 0x9D
    zero_cross: bool = True


AS_SHIPPED = Setup(input_gain=-9.0, dac=1.5, threshold=0x32, delay=0x95, zero_cross=False)
GAINS = {"Aux": "input_gain", "Mixin PGA": "mixer", "Headphone": "volume", "DAC": "dac"}
ZERO_CROSS = ("Aux ZC", "Headphone ZC")


class _Msg(ctypes.Structure):
    _fields_ = [
        ("addr", ctypes.c_uint16),
        ("flags", ctypes.c_uint16),
        ("len", ctypes.c_uint16),
        ("buf", ctypes.POINTER(ctypes.c_uint8)),
    ]


class _Transfer(ctypes.Structure):
    _fields_ = [("msgs", ctypes.POINTER(_Msg)), ("count", ctypes.c_uint32)]


class Codec:
    """The mixer controls and charge-pump registers, restored by close()."""

    def __init__(self) -> None:
        self._fd = os.open(I2C_BUS, os.O_RDWR)
        self._gains = {c: self._raw(c) for c in GAINS}
        self._zc = {c: self._switch(c) for c in ZERO_CROSS}
        self._regs = {r: self.read(r) for r in (CP_CTRL, CP_THRESHOLD, CP_DELAY)}
        self._now: Setup | None = None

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

    @staticmethod
    def _raw(control: str) -> str:
        out = subprocess.check_output(["amixer", "-c", "0", "sget", control], text=True)
        raw = re.findall(r"Front (?:Left|Right): (?:Playback |Capture )?(\d+) \[", out)
        if len(raw) != 2:
            raise RuntimeError(f"no stereo mixer control {control!r}; is this an IQaudIO codec?")
        return ",".join(raw)

    @staticmethod
    def _switch(control: str) -> str:
        out = subprocess.check_output(["amixer", "-c", "0", "sget", control], text=True)
        return "on" if "[on]" in out else "off"

    @staticmethod
    def mixer(control: str, value: str) -> None:
        subprocess.check_call(["amixer", "-c", "0", "-q", "--", "sset", control, value])

    def apply(self, setup: Setup) -> None:
        if setup == self._now:
            return
        for control, gain in zip(GAINS, (setup.input_gain, setup.mixer, setup.volume, setup.dac)):
            self.mixer(control, f"{gain}dB")
        self.mixer("Aux ZC", "on" if setup.zero_cross else "off")
        for reg, value in ((CP_CTRL, setup.supply), (CP_THRESHOLD, setup.threshold), (CP_DELAY, setup.delay)):
            if self.read(reg) != value:
                self.write(reg, value)
        self._now = setup
        time.sleep(0.25)  # the codec ramps gain changes

    def close(self) -> None:
        for reg, value in self._regs.items():
            self.write(reg, value)
        for control, raw in (self._gains | self._zc).items():
            self.mixer(control, raw)
        os.close(self._fd)


class AsFound(Codec):
    """The codec at its current settings; never writes to it."""

    def __init__(self) -> None:
        for control in (*GAINS, *ZERO_CROSS):
            out = subprocess.check_output(["amixer", "-c", "0", "sget", control], text=True)
            found = re.findall(r"\[(-?[\d.]+dB|on|off)\]", out)
            print(f"  {control:12} {' '.join(dict.fromkeys(found))}")

    def apply(self, setup: Setup) -> None:
        pass

    def close(self) -> None:
        pass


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
    codec: Codec
    loop: Loop
    adc: ControlAdc

    @property
    def as_is(self) -> bool:
        return isinstance(self.codec, AsFound)

    def record(self, setup: Setup, sig: Array, during: Callable[[], None] | None = None) -> Array:
        """Play `sig`; `during` is called repeatedly until the recording ends."""
        self.codec.apply(setup)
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


def sweep(bench: Bench, setup: Setup, levels: Sequence[float], freq: float = TONE) -> list[list[tuple[float, float]]]:
    """Per level, (tone level, THD+N) for each input."""
    rec = bench.record(setup, steps(levels, freq))
    return [[thdn(x, freq) for x in step_window(rec, k)] for k in range(len(levels))]


def worst(row: list[tuple[float, float]]) -> float:
    return max(d for _, d in row)


def span(start: float, stop: float, step: float) -> list[float]:
    return [round(start + k * step, 3) for k in range(int(round((stop - start) / step)) + 1)]


def r1(values: Iterable[float]) -> list[float]:
    return [round(v, 1) for v in values]


# ── tests ────────────────────────────────────────────────────────────────────


def test_noise(b: Bench) -> Result:
    """Idle noise by input gain, and with the output turned down"""
    out: Result = {}
    setups = [
        ("recommended", Setup()),
        ("as shipped", AS_SHIPPED),
        ("output down", Setup(volume=-57)),
        *((f"input gain {g:+d}", Setup(input_gain=g)) for g in (-9, 0, 6, 12)),
    ]
    for label, setup in [("as is", Setup())] if b.as_is else setups:
        rec = b.record(setup, both(silence(1.5)))[:, TAIL:]
        out[label] = r1(noise(x) for x in rec)
        print(f"  {label:16} {out[label]} dBFS(A)")
    rec = b.record(Setup(), both(tone(TONE, -60, 2.2)))[:, TAIL : TAIL + 2 * RATE]
    ranges = []
    for x in rec:
        spec = np.fft.rfft(x)
        level = db(float(np.abs(spec[2 * TONE])) * 2 / len(x))
        spec[2 * TONE] = 0
        ranges.append(level + 60 - noise(np.fft.irfft(spec, len(x))))
    out["dynamic range"] = r1(ranges)
    print(f"  {'dynamic range':16} {out['dynamic range']} dB(A)")
    return out


def test_level(b: Bench) -> Result:
    """Distortion by signal level, as shipped and recommended"""
    levels = [*span(-60, -25, 5), *span(-20, 0, 1)]
    if b.as_is:
        rows = sweep(b, Setup(), levels)
        for v, row in zip(levels, rows):
            print(f"  {v:6.1f} dBFS  returns at {r1(x for x, _ in row)} dBFS  {[percent(d) for _, d in row]}")
        return {"levels": levels, "as is": rows}
    now, rec = sweep(b, AS_SHIPPED, levels), sweep(b, Setup(), levels)
    for v, x, y in zip(levels, now, rec):
        if v >= -10:
            print(f"  {v:6.1f} dBFS  as shipped {percent(worst(x)):>8}  recommended {percent(worst(y)):>8}")
    return {"levels": levels, "as shipped": now, "recommended": rec}


def test_frequency(b: Bench) -> Result:
    """Distortion by frequency at -1 dBFS"""
    freqs = [20, 30, 40, 60, 80, 100, 200, 500, 1000, 2000, 3000, 4000, 5000, 6000]
    rec = b.record(Setup(), both(np.concatenate([tone(f, -1, 0.4) for f in freqs])))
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
        rec = b.record(Setup(), play)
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
    rec = b.record(Setup(), both(np.concatenate([fade(smpte), fade(ccif)])))
    out: dict[str, list[float]] = {"60 Hz + 7 kHz": [], "19 + 20 kHz": []}
    for x in rec:
        a, c = (np.abs(np.fft.rfft(x[s : s + RATE // 2])) for s in (RATE // 5, RATE + RATE // 5))
        side = sum((a[(7000 - 60 * k) // 2] + a[(7000 + 60 * k) // 2]) ** 2 for k in (1, 2, 3))
        out["60 Hz + 7 kHz"].append(round(db(math.sqrt(side) / a[3500]), 1))
        products = c[500] ** 2 + (c[9000] + c[10500]) ** 2
        out["19 + 20 kHz"].append(round(db(math.sqrt(products) / (c[9500] + c[10000])), 1))
    print(f"  {out}")
    return dict(out)


def test_volume(b: Bench) -> Result:
    """Distortion by output volume and level, before and after the threshold change"""
    levels = span(-12, 0, 0.5)
    out: Result = {"levels": levels}
    for label, threshold in (("now", 0x32), ("0x10", 0x10)):
        rows = {}
        for volume in range(-6, 7):
            setup = Setup(input_gain=-9, volume=volume, threshold=threshold)
            rows[volume] = r1(worst(v) for v in sweep(b, setup, levels))
            print(f"  {label:4} volume {volume:+d} dB: worst below 0 dBFS {percent(max(rows[volume][:-1]))}")
        out[label] = rows
    return out


def test_threshold(b: Bench) -> Result:
    """Every useful supply-switching threshold and mode, at 0 dB output volume"""
    levels = span(-8, 0, 0.5)
    band = slice(levels.index(-6), levels.index(-3.5) + 1)
    base = Setup(input_gain=-9, volume=0)
    cases = {
        f"{t:#04x}": replace(base, threshold=t)
        for t in (0x3F, 0x32, 0x28, 0x20, 0x1C, 0x18, 0x13, 0x10, 0x0E, 0x07, 0x03, 0x01)
    }
    cases["track volume"] = replace(base, supply=0xD1)
    cases["track output"] = replace(base, supply=0xF1, threshold=0x06)
    cases["always full"] = replace(base, supply=0xCD)
    out: Result = {"levels": levels}
    for label, setup in cases.items():
        row = r1(worst(v) for v in sweep(b, setup, levels))
        out[label] = row
        print(f"  {label:12} worst in the fault band {percent(max(row[band]))}")
    return out


def test_burst(b: Bench) -> Result:
    """Distortion at the start and end of a note, by output volume"""
    out: Result = {}
    for volume in range(-3, 7):
        row = {}
        for label, threshold in (("now", 0x32), ("0x10", 0x10)):
            note = both(np.concatenate([silence(0.6), tone(TONE, -3 - volume, 0.5)]))
            rec = b.record(Setup(input_gain=-6, volume=volume, threshold=threshold), note)
            starts = [int((0.6 + at) * RATE) for at in (0.02, 0.12, 0.4)]
            row[label] = r1(max(thdn(x[s : s + 2400], TONE)[1] for x in rec) for s in starts)
        out[f"{volume:+d}"] = row
        text = "  ".join(f"{k}: {'/'.join(percent(v) for v in vs)}" for k, vs in row.items())
        print(f"  volume {volume:+d} dB, 20/120/400 ms into the note  {text}")
    return out


def test_output_gain(b: Bench) -> Result:
    """DAC level against output volume at matched loudness: clipping and output noise"""
    levels = [-12, -6, -3, -2, -1, -0.5, 0]
    pairs = [(1.5, -3), (0.75, -2), (0, -2), (0, -1), (-0.75, -1), (-1.5, 0), (-3, 1), (-4.5, 3), (-6, 4), (-7.5, 6)]
    loud = Setup(input_gain=15, mixer=18)
    floor = [amp(noise(x)) ** 2 for x in b.record(replace(loud, volume=-57), both(silence(1)))[:, TAIL:-TAIL]]
    out: Result = {"levels": levels}
    for dac, volume in pairs:
        row = sweep(b, Setup(input_gain=-6, volume=volume, dac=dac), levels)
        hot = replace(loud, volume=volume, dac=dac)
        rec = b.record(hot, both(np.concatenate([silence(1.1), tone(TONE, -70, 0.3)])))
        hiss = []
        for x, own in zip(rec, floor):
            gain = thdn(x[int(1.18 * RATE) : int(1.18 * RATE) + 9600], TONE)[0] + 70
            hiss.append(10 * math.log10(max(amp(noise(x[TAIL:RATE])) ** 2 - own, 1e-15)) - gain)
        result = {"thdn": [r1(d for _, d in v) for v in row], "noise re full scale": r1(hiss)}
        out[f"DAC {dac:+g}, volume {volume:+d}"] = result
        text = " ".join(f"{percent(worst(v)):>7}" for v in row)
        print(f"  DAC {dac:+5.2f} volume {volume:+d}  THD+N at {levels}: {text}  noise {r1(hiss)}")
    return out


def test_input_gain(b: Bench) -> Result:
    """Input gain against the mixer stage: clean ceiling and noise"""
    pairs = [(-9, -1.5), (-6, -4.5), (-12, 1.5), (-15, 4.5), (-3, -1.5), (0, -4.5), (-6, 1.5), (-9, 4.5), (0, -1.5), (3, -4.5)]
    volume, levels = 4, span(-18, 0, 1)
    out: Result = {}
    for gain, mixer in pairs:
        setup = Setup(input_gain=gain, mixer=mixer, volume=volume)
        hiss = r1(noise(x) for x in b.record(setup, both(silence(0.8)))[:, TAIL:-TAIL])
        rows = sweep(b, setup, levels)
        clean = [k for k, v in enumerate(rows) if worst(v) < -60]
        top = max(clean, default=0)
        # The highest level a clean signal reaches in JACK, over the noise there.
        usable = min(rows[top][c][0] - hiss[c] for c in (0, 1))
        result = {
            "ceiling": levels[top] + volume,
            "jack at ceiling": round(rows[top][0][0], 1),
            "noise": hiss,
            "usable range": round(usable, 1),
            "best thdn": r1(min(v[c][1] for v in rows) for c in (0, 1)),
        }
        out[f"input {gain:+g}, mixer {mixer:+g}"] = result
        print(f"  input {gain:+4g} mixer {mixer:+5g}  {result}")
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
        b.record(Setup(volume=0), sig, lambda: swings.append((b.adc.read(VU_CHANNELS[0]), b.adc.read(VU_CHANNELS[1]))))
        moved = [int(np.ptp([s[c] for s in swings])) for c in (0, 1)]
        out[f"input {k + 1} drives channel"] = VU_CHANNELS[int(np.argmax(moved))]
        print(f"  input {k + 1} moves channels {VU_CHANNELS} by {moved} counts")
    levels = span(-26, 0, 1)
    for gain in (-19.5, -15, -12, -9, -6, -3, 0, 6, 12):
        reads: list[tuple[float, int, int]] = []

        def watch() -> None:
            reads.append((b.loop.position, b.adc.read(VU_CHANNELS[0]), b.adc.read(VU_CHANNELS[1])))
            time.sleep(0.0005)

        setup = Setup(input_gain=gain, volume=6)
        b.codec.apply(setup)
        rec = b.record(setup, steps(levels), watch)
        limit = None
        for k in range(len(levels)):
            window = [r[1:] for r in reads if k * STEP_S + 0.03 < r[0] < (k + 1) * STEP_S - 0.01]
            if worst([thdn(x, TONE) for x in step_window(rec, k)]) > -40:
                counts = [float(np.mean([abs(w[c] - rest[c]) for w in window])) for c in (0, 1)]
                limit = {"output level": levels[k] + 6, "counts": r1(counts)}
                break
        out[f"{gain:+g}"] = limit
        print(f"  input gain {gain:+5g} dB: 1% distortion at {limit}")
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

    quiet = comb(b.record(Setup(), both(silence(3))))
    due = time.monotonic()
    polled = comb(b.record(Setup(), both(silence(3)), poll))
    print(f"  not reading {quiet} dBFS, reading {polled} dBFS (-110 is nothing found)")
    return {"not reading": quiet, "reading": polled}


def test_clicks(b: Bench) -> Result:
    """Clicks when volume or input gain changes, with zero-crossing off and on"""
    out: Result = {}
    for control, levels in (("Headphone", ("-4dB", "-3dB")), ("Aux", ("-4.5dB", "-3dB"))):
        for zc in ("off", "on"):
            b.codec.apply(Setup())
            b.codec.mixer(f"{control} ZC", zc)
            turns = iter([levels[k % 2] for k in range(8)])

            def turn() -> None:
                time.sleep(0.12)
                level = next(turns, None)
                if level is not None:
                    b.codec.mixer(control, level)

            rec = b.record(Setup(), both(tone(200, -12, 1.4)), turn)[:, TAIL : -2 * TAIL]
            spec = np.fft.rfft(rec, axis=1)
            spec[:, : int(2000 * rec.shape[1] / RATE)] = 0
            peaks = r1(db(float(v)) for v in np.abs(np.fft.irfft(spec, rec.shape[1], axis=1)[:, 2400:-2400]).max(axis=1))
            out[f"{control}, zero-crossing {zc}"] = peaks
            print(f"  {control:9} zero-crossing {zc:3}: loudest click above 2 kHz {peaks} dBFS")
    return out


TESTS: dict[str, Callable[[Bench], Result]] = {
    "noise": test_noise,
    "level": test_level,
    "frequency": test_frequency,
    "response": test_response,
    "imd": test_imd,
    "volume": test_volume,
    "threshold": test_threshold,
    "burst": test_burst,
    "output-gain": test_output_gain,
    "input-gain": test_input_gain,
    "vu": test_vu,
    "adc-leak": test_adc_leak,
    "clicks": test_clicks,
}

# The tests that measure one setup instead of comparing several.
AS_IS_TESTS = ("noise", "level", "frequency", "response", "imd")


# ── main ─────────────────────────────────────────────────────────────────────


def check_cables(bench: Bench) -> None:
    for k in (0, 1):
        sig = np.zeros((2, int(0.3 * RATE)))
        sig[k] = tone(TONE, -40, 0.3)
        rec = bench.record(Setup(), sig)[:, 4800:9600]
        heard = [thdn(x, TONE)[0] for x in rec]
        if heard[k] < (-80 if bench.as_is else -50):  # the pedal's own volume may be low
            raise SystemExit(f"output {k + 1} is not reaching input {k + 1} (heard {r1(heard)} dBFS); check the cables")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tests", nargs="*", metavar="TEST", help="tests to run (default: all)")
    ap.add_argument("--list", action="store_true", help="list the tests")
    ap.add_argument("--as-is", action="store_true", help=f"change no codec settings; runs only {', '.join(AS_IS_TESTS)}")
    ap.add_argument("--json", metavar="FILE", help="write every result here")
    args = ap.parse_args()
    if args.list:
        for name, test in TESTS.items():
            print(f"{name:12} {test.__doc__}")
        return 0
    if unknown := [t for t in args.tests if t not in TESTS]:
        ap.error(f"unknown test: {', '.join(unknown)} (see --list)")
    if args.as_is and (extra := [t for t in args.tests if t not in AS_IS_TESTS]):
        ap.error(f"these tests change codec settings: {', '.join(extra)}")

    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda *_: sys.exit(1))
    os.environ.setdefault("JACK_PROMISCUOUS_SERVER", "jack")
    was_running = subprocess.run(["systemctl", "is-active", "--quiet", SERVICE]).returncode == 0
    had_i2c = os.path.exists(I2C_BUS)
    results: dict[str, Result] = {}
    try:
        if was_running:
            subprocess.check_call(["sudo", "systemctl", "stop", SERVICE])
        if not args.as_is:
            if not had_i2c:
                subprocess.check_call(["sudo", "/usr/sbin/modprobe", "i2c-dev"])
                time.sleep(1)
            subprocess.check_call(["sudo", "chmod", "a+rw", I2C_BUS])
        codec = AsFound() if args.as_is else Codec()
        try:
            bench = Bench(codec, Loop(), ControlAdc())
            try:
                bench.loop.open()
                check_cables(bench)
                for name in args.tests or (AS_IS_TESTS if args.as_is else TESTS):
                    print(f"\n{name}: {TESTS[name].__doc__}", flush=True)
                    results[name] = TESTS[name](bench)
            finally:
                bench.loop.close()
                bench.adc.close()
        finally:
            codec.close()
    finally:
        if args.json and results:
            with open(args.json, "w") as f:
                json.dump(results, f, indent=1)
        if not had_i2c and not args.as_is:
            subprocess.call(["sudo", "/usr/sbin/modprobe", "-r", "i2c-dev"])
        if was_running:
            subprocess.call(["sudo", "systemctl", "start", SERVICE])
    return 0


if __name__ == "__main__":
    sys.exit(main())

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

"""Per-plugin compressor transfer laws. Pure config-domain math: no widgets."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol, overload

import numpy as np
import numpy.typing as npt

from common.parameter import Symbol

Array = npt.NDArray[np.floating]


def _db_amp(db: Array) -> Array:
    return np.power(10.0, db / 20.0)


def _amp_db(amp: Array) -> Array:
    return 20.0 * np.log10(np.maximum(amp, 1e-12))


def _db_scalar(amp: float) -> float:
    return 20.0 * math.log10(max(amp, 1e-12))


class TransferCurve:
    """Vectorized transfer law at one settings snapshot."""

    __slots__ = (
        "_out_fn",
        "threshold_db",
        "knee_span",
        "makeup_db",
        "inverted",
        "_in_db_floor",
    )

    def __init__(
        self,
        out_fn: Callable[[Array], Array],
        *,
        threshold_db: float,
        knee_span: tuple[float, float] | None,
        makeup_db: float,
        inverted: frozenset[Symbol],
        in_db_floor: float = -120.0,
    ) -> None:
        self._out_fn = out_fn
        self.threshold_db = threshold_db
        self.knee_span = knee_span
        self.makeup_db = makeup_db
        self.inverted = inverted
        self._in_db_floor = in_db_floor

    @overload
    def out_db(self, in_db: float) -> float: ...
    @overload
    def out_db(self, in_db: Array) -> Array: ...

    def out_db(self, in_db: float | Array) -> float | Array:
        arr = np.asarray(in_db, dtype=float)
        result = self._out_fn(arr)
        return float(result) if np.ndim(in_db) == 0 else result

    @overload
    def gr_db(self, in_db: float) -> float: ...
    @overload
    def gr_db(self, in_db: Array) -> Array: ...

    def gr_db(self, in_db: float | Array) -> float | Array:
        arr = np.asarray(in_db, dtype=float)
        out = self._out_fn(arr)
        result = arr + self.makeup_db - out
        if np.ndim(in_db) == 0:
            return float(result)
        return result

    def inverse_gr(self, gr_db: float, in_db: float | None = None) -> float:
        """Bisect [knee_lo or threshold, 0] for the input giving *gr_db*."""
        start = self.knee_span[0] if self.knee_span is not None else self.threshold_db
        if gr_db < 0.1:
            base = start if in_db is None else min(in_db, start)
            return max(self._in_db_floor, base)
        lo = max(self._in_db_floor, start)
        hi = 0.0
        if float(self.gr_db(lo)) >= gr_db:
            return lo
        if float(self.gr_db(hi)) <= gr_db:
            return hi
        for _ in range(40):
            mid = 0.5 * (lo + hi)
            if float(self.gr_db(mid)) < gr_db:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)


class GainLaw(Protocol):
    @property
    def inverted(self) -> frozenset[Symbol]: ...

    def curve(self, values: Mapping[Symbol, float]) -> TransferCurve: ...


def comp_output_db(
    x_db: Array,
    thr: float,
    ratio: float,
    knee: float,
    makeup: float,
    *,
    knee_above: bool = False,
) -> Array:
    """Vectorized dB soft-knee compressor curve (no mix)."""
    x = np.asarray(x_db, dtype=float)
    ratio = max(ratio, 1e-6)
    if knee > 0.0:
        if knee_above:
            lo = thr
            hi = thr + knee
        else:
            lo = thr - knee * 0.5
            hi = thr + knee * 0.5
        width = hi - lo
        y = np.where(
            x < lo,
            x,
            np.where(
                x < hi,
                x + (1.0 / ratio - 1.0) * (x - lo) ** 2 / (2.0 * width),
                np.nan,
            ),
        )
        slope = 1.0 / ratio
        y_hi = hi + (1.0 / ratio - 1.0) * width * 0.5
        y = np.where(x >= hi, y_hi + slope * (x - hi), y)
        return y + makeup
    over = x - thr
    y = np.where(over <= 0.0, x, thr + over / ratio)
    return y + makeup


@dataclass(frozen=True)
class DecibelKneeLaw:
    thr_sym: Symbol
    rat_sym: Symbol
    mak_sym: Symbol
    kn_sym: Symbol | None
    knee_above: bool = False
    inverted: frozenset[Symbol] = frozenset()

    def curve(self, values: Mapping[Symbol, float]) -> TransferCurve:
        thr = values.get(self.thr_sym, -24.0)
        ratio = values.get(self.rat_sym, 4.0)
        kne = values.get(self.kn_sym, 0.0) if self.kn_sym is not None else 0.0
        mak = values.get(self.mak_sym, 0.0)
        if kne > 0.0:
            if self.knee_above:
                span = (thr, thr + kne)
            else:
                span = (thr - kne * 0.5, thr + kne * 0.5)
        else:
            span = None

        def out(arr: Array) -> Array:
            return comp_output_db(arr, thr, ratio, kne, mak, knee_above=self.knee_above)

        return TransferCurve(
            out,
            threshold_db=thr,
            knee_span=span,
            makeup_db=mak,
            inverted=self.inverted,
        )


@dataclass(frozen=True)
class CalfCompressorLaw:
    """Calf Compressor (stereo): Hermite knee in log space + linear mix."""

    thr_sym: Symbol
    rat_sym: Symbol
    mak_sym: Symbol
    kn_sym: Symbol
    mix_sym: Symbol | None = None
    inverted: frozenset[Symbol] = frozenset()

    def curve(self, values: Mapping[Symbol, float]) -> TransferCurve:
        thr_lin = max(values.get(self.thr_sym, 0.125), 1e-6)
        ratio = max(values.get(self.rat_sym, 4.0), 1e-6)
        knee = max(values.get(self.kn_sym, 2.828427125), 1e-6)
        makeup_lin = max(values.get(self.mak_sym, 1.0), 1e-6)
        mix = values.get(self.mix_sym, 1.0) if self.mix_sym is not None else 1.0
        mix = max(0.0, min(1.0, mix))

        thr_db = 20.0 * math.log10(thr_lin)
        lo_db = thr_db - 10.0 * math.log10(knee)
        hi_db = thr_db + 10.0 * math.log10(knee)
        knee_stop_comp = (hi_db - thr_db) / ratio + thr_db
        effective_makeup = _db_scalar(mix * makeup_lin + (1.0 - mix))

        def out(arr: Array) -> Array:
            x = arr
            x_db = np.clip(x, -160.0, 160.0)
            t = np.clip((x_db - lo_db) / max(hi_db - lo_db, 1e-9), 0.0, 1.0)
            h00 = 2 * t**3 - 3 * t**2 + 1
            h10 = t**3 - 2 * t**2 + t
            h01 = -2 * t**3 + 3 * t**2
            h11 = t**3 - t**2
            width = max(hi_db - lo_db, 1e-9)
            slope_hi = 1.0 / ratio
            y_knee = (
                h00 * lo_db
                + h10 * width * 1.0
                + h01 * knee_stop_comp
                + h11 * width * slope_hi
            )
            y_above = knee_stop_comp + slope_hi * (x_db - hi_db)
            y_db = np.where(x_db <= lo_db, x_db, np.where(x_db < hi_db, y_knee, y_above))
            comp_lin = _db_amp(y_db) * makeup_lin
            dry_lin = _db_amp(x_db)
            out_lin = mix * comp_lin + (1.0 - mix) * dry_lin
            return _amp_db(out_lin)

        return TransferCurve(
            out,
            threshold_db=thr_db,
            knee_span=(lo_db, hi_db),
            makeup_db=effective_makeup,
            inverted=self.inverted,
        )


@dataclass(frozen=True)
class CalfMonoCompressorLaw:
    """Calf MonoCompressor: quadratic dB knee, width 8*(knee-0.99), + mix."""

    thr_sym: Symbol
    rat_sym: Symbol
    mak_sym: Symbol
    kn_sym: Symbol
    mix_sym: Symbol | None = None
    inverted: frozenset[Symbol] = frozenset()

    def curve(self, values: Mapping[Symbol, float]) -> TransferCurve:
        thr_lin = max(values.get(self.thr_sym, 0.125), 1e-6)
        ratio = max(values.get(self.rat_sym, 4.0), 1e-6)
        knee = max(values.get(self.kn_sym, 2.828427125), 1e-6)
        makeup_lin = max(values.get(self.mak_sym, 1.0), 1e-6)
        mix = values.get(self.mix_sym, 1.0) if self.mix_sym is not None else 1.0
        mix = max(0.0, min(1.0, mix))
        thr_db = 20.0 * math.log10(thr_lin)
        width = max(8.0 * (knee - 0.99), 1e-6)
        effective_makeup = _db_scalar(mix * makeup_lin + (1.0 - mix))
        lo_db = thr_db - width * 0.5
        hi_db = thr_db + width * 0.5

        def out(arr: Array) -> Array:
            x_db = np.clip(arr, -160.0, 160.0)
            y_knee = x_db + (1.0 / ratio - 1.0) * (x_db - thr_db + width / 2.0) ** 2 / (2.0 * width)
            y_above = thr_db + (x_db - thr_db) / ratio
            y_db = np.where(x_db < lo_db, x_db, np.where(x_db <= hi_db, y_knee, y_above))
            comp_lin = _db_amp(y_db) * makeup_lin
            dry_lin = _db_amp(x_db)
            out_lin = mix * comp_lin + (1.0 - mix) * dry_lin
            return _amp_db(out_lin)

        return TransferCurve(
            out,
            threshold_db=thr_db,
            knee_span=(lo_db, hi_db),
            makeup_db=effective_makeup,
            inverted=self.inverted,
        )


@dataclass(frozen=True)
class CapsCompressLaw:
    thr_sym: Symbol
    rat_sym: Symbol
    mak_sym: Symbol
    inverted: frozenset[Symbol] = frozenset()

    def curve(self, values: Mapping[Symbol, float]) -> TransferCurve:
        t = max(0.0, min(1.0, values.get(self.thr_sym, 0.25)))
        strength = max(0.0, min(1.0, values.get(self.rat_sym, 0.0)))
        gain = values.get(self.mak_sym, 0.0)
        theta = t**3.2
        s = strength**1.4
        thr_db = 64.0 * math.log10(t) if t > 0.0 else -120.0

        def out(arr: Array) -> Array:
            p = _db_amp(arr)
            over = np.maximum(p - theta, 0.0)
            base = np.maximum(1.0 - over, 1e-5)
            gr = 24.082 * s * (1.0 - np.power(base, 5.0))
            gr = np.where(p < theta, 0.0, gr)
            return arr - gr + gain

        return TransferCurve(
            out,
            threshold_db=thr_db,
            knee_span=None,
            makeup_db=gain,
            inverted=self.inverted,
        )


@dataclass(frozen=True)
class MdaDynamicsLaw:
    thr_sym: Symbol
    rat_sym: Symbol
    mak_sym: Symbol
    limiter_sym: Symbol | None
    mix_sym: Symbol | None
    inverted: frozenset[Symbol] = frozenset()

    def _internal_ratio(self, port_ratio: float, thr_lin: float) -> tuple[float, float]:
        f = 1.0 - (port_ratio + 17.0) / 17.5
        f = max(0.0, min(1.0, f))
        ra = 2.5 * f - 0.5
        if ra > 1.0:
            ra = 1.0 + 16.0 * (ra - 1.0) ** 2
        if ra < 0.0:
            ra = 0.6 * ra
            if thr_lin < 0.1:
                ra *= 15.0 * thr_lin
        return f, ra

    def curve(self, values: Mapping[Symbol, float]) -> TransferCurve:
        thr_db = values.get(self.thr_sym, -16.0)
        thr_lin = 10.0 ** (thr_db / 20.0)
        port_ratio = values.get(self.rat_sym, -10.0)
        _f, ra = self._internal_ratio(port_ratio, thr_lin)
        output_db = values.get(self.mak_sym, 4.0)
        mix_pct = (values.get(self.mix_sym, 100.0) if self.mix_sym is not None else 100.0) / 100.0
        mix = max(0.0, min(1.0, mix_pct))
        trim = 10.0 ** (output_db / 20.0) * mix
        dry = 1.0 - mix
        limiter = values.get(self.limiter_sym, 10.0) if self.limiter_sym is not None else 10.0
        if limiter > 9.4:
            lthr = 0.0
        else:
            lthr = 0.99 * 10.0 ** (int(limiter) / 20.0)
        effective_makeup = _db_scalar(trim + dry)

        def out(arr: Array) -> Array:
            e = _db_amp(arr)
            below = (e > thr_lin)
            denom = 1.0 + ra * (e / max(thr_lin, 1e-12) - 1.0)
            g = np.where(below, trim / np.where(denom > 1e-12, denom, 1e-12), trim)
            g = np.where(denom <= 0.0, 0.0, g)
            g = np.maximum(g, 0.0)
            if lthr > 0.0:
                g = np.where(g * e > lthr, lthr / np.maximum(e, 1e-12), g)
            return _amp_db(e * (g + dry))

        return TransferCurve(
            out,
            threshold_db=thr_db,
            knee_span=None,
            makeup_db=effective_makeup,
            inverted=self.inverted,
        )


def mda_ratio_label(port_ratio: float) -> str:
    """MDA's own ratio display table, with negative values shown positively."""
    f = 1.0 - (port_ratio + 17.0) / 17.5
    f = max(0.0, min(1.0, f))
    if f > 0.58:
        if f < 0.62:
            return "Limit"
        ra = 2.5 * f - 0.5
        if ra > 1.0:
            ra = 1.0 + 16.0 * (ra - 1.0) ** 2
        return f"{abs(ra):.1f}:1"
    ra = 2.5 * f - 0.5
    if f < 0.2:
        return f"{0.5 + 2.5 * f:.1f}:1"
    if ra >= 1.0:
        return "Limit"
    return f"{1.0 / (1.0 - ra):.1f}:1"

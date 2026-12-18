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

"""Compressor panel specs: core symbols, gain law, and per-field formatting."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from common.parameter import Parameter, Symbol, Type
from plugins.layouts.compressor_laws import (
    CapsCompressLaw,
    CalfCompressorLaw,
    CalfMonoCompressorLaw,
    DecibelKneeLaw,
    GainLaw,
    MdaDynamicsLaw,
    TransferCurve,
    mda_ratio_label,
)

FormatFn = Callable[[float, bool], str]

THRESH_COLOR = (255, 180, 80)
RATIO_COLOR = (130, 220, 110)
MAKEUP_COLOR = (210, 130, 230)
KNEE_COLOR = (110, 200, 230)


def _trim(value: float, places: int) -> str:
    if not math.isfinite(value):
        return "-∞" if value < 0 else "∞"
    s = f"{value:.{places}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    if s in ("", "-0"):
        s = "0"
    return s


def _db_text(value: float, strip: bool, places: int = 1, plus_strip: bool = False, plus_row: bool = False) -> str:
    num = _trim(value, places)
    if ((strip and plus_strip) or (not strip and plus_row)) and not num.startswith("-"):
        num = "+" + num
    return num + (" dB" if strip else "dB")


def db_format(*, places: int = 1, plus_strip: bool = False, plus_row: bool = False) -> FormatFn:
    def fmt(value: float, strip: bool) -> str:
        return _db_text(value, strip, places, plus_strip, plus_row)
    return fmt


def linear_db_format(*, places: int = 1, plus_strip: bool = False, plus_row: bool = False) -> FormatFn:
    def fmt(value: float, strip: bool) -> str:
        db = 20.0 * math.log10(max(value, 1e-12))
        return _db_text(db, strip, places, plus_strip, plus_row)
    return fmt


def calf_mono_knee_format() -> FormatFn:
    def fmt(value: float, strip: bool) -> str:
        width = 8.0 * (value - 0.99)
        return _db_text(width, strip, 1)
    return fmt


def caps_threshold_format() -> FormatFn:
    def fmt(value: float, strip: bool) -> str:
        if value <= 0.0:
            return "-∞ dB" if strip else "-∞dB"
        db = 64.0 * math.log10(value)
        return _db_text(db, strip, 1)
    return fmt


def ratio_format() -> FormatFn:
    def fmt(value: float, _strip: bool) -> str:
        return f"{value:.1f}:1"
    return fmt


def unitless_format(places: int = 2) -> FormatFn:
    def fmt(value: float, _strip: bool) -> str:
        return _trim(value, places)
    return fmt


def ms_format(places: int = 1) -> FormatFn:
    def fmt(ms: float, strip: bool) -> str:
        return _trim(ms, places) + (" ms" if strip else "ms")
    return fmt


def adaptive_ms_format() -> FormatFn:
    def fmt(ms: float, strip: bool) -> str:
        places = 1 if abs(ms) < 10.0 else 0
        return _trim(ms, places) + (" ms" if strip else "ms")
    return fmt


def seconds_ms_format() -> FormatFn:
    def fmt(seconds: float, strip: bool) -> str:
        return _trim(seconds * 1000.0, 2) + (" ms" if strip else "ms")
    return fmt


def mda_ratio_format() -> FormatFn:
    def fmt(value: float, _strip: bool) -> str:
        return mda_ratio_label(value)
    return fmt


def _choice_format(choices: tuple[tuple[float, str], ...]) -> FormatFn:
    def fmt(value: float, strip: bool) -> str:
        for choice, text in choices:
            if abs(value - choice) < 1e-6:
                return text
        return _trim(value, 0)

    return fmt


def caps_mode_format() -> FormatFn:
    return _choice_format(((0.0, "No lim"), (1.0, "Sat 2x"), (2.0, "Sat 4x")))


def calf_stereo_link_format() -> FormatFn:
    return _choice_format(((0.0, "Avg"), (1.0, "Max")))


def mda_gate_thr_format() -> FormatFn:
    def fmt(value: float, strip: bool) -> str:
        if value <= -60.0:
            return "OFF"
        return _db_text(value, strip, 1)

    return fmt


def _generic_text(param: Parameter | None, value: float, strip: bool) -> str:
    if param is None:
        return _trim(value, 1)
    if param.type is Type.ENUMERATION:
        pairs = param.get_enum_value_list()
        if pairs:
            label, _ = min(pairs, key=lambda p: abs(p[1] - value))
            return label
        return _trim(value, 0)
    if param.type is Type.TOGGLED:
        lo, hi = param.declared_extents
        return "On" if value >= (lo + hi) / 2.0 else "Off"
    num = param.format_value(value)
    unit = param.unit_symbol
    if unit:
        return f"{num}{' ' if strip else ''}{unit}"
    return num


@dataclass(frozen=True)
class CompressorSpec:
    thr_sym: Symbol
    rat_sym: Symbol
    mak_sym: Symbol
    kn_sym: Symbol | None
    att_sym: Symbol
    rel_sym: Symbol
    law: GainLaw
    in_audio_sym: str = "lv2_audio_in_1"
    out_audio_sym: str = "lv2_audio_out_1"
    extras: tuple[Symbol, ...] = ()
    labels: tuple[tuple[Symbol, str], ...] = ()
    formatters: tuple[tuple[Symbol, FormatFn], ...] = ()

    @property
    def core_symbols(self) -> tuple[Symbol, ...]:
        out: list[Symbol] = [self.thr_sym]
        if self.kn_sym is not None:
            out.append(self.kn_sym)
        out.extend((self.rat_sym, self.mak_sym, self.att_sym, self.rel_sym))
        return tuple(out)

    @property
    def inverted(self) -> frozenset[Symbol]:
        return self.law.inverted

    def label(self, symbol: Symbol, param: Parameter | None = None) -> str:
        for sym, text in self.labels:
            if sym == symbol:
                return text
        if symbol == self.thr_sym:
            return "Thresh"
        if self.kn_sym is not None and symbol == self.kn_sym:
            return "Knee"
        if symbol == self.rat_sym:
            return "Ratio"
        if symbol == self.mak_sym:
            return "Makeup"
        if symbol == self.att_sym:
            return "Attack"
        if symbol == self.rel_sym:
            return "Release"
        if param is not None:
            return param.name
        return str(symbol)

    def _formatter_for(self, symbol: Symbol) -> FormatFn | None:
        for sym, fn in self.formatters:
            if sym == symbol:
                return fn
        return None

    def format_row(self, symbol: Symbol, value: float, param: Parameter | None = None) -> str:
        fn = self._formatter_for(symbol)
        return fn(value, False) if fn is not None else _generic_text(param, value, False)

    def format_strip(self, symbol: Symbol, value: float, param: Parameter | None = None) -> str:
        fn = self._formatter_for(symbol)
        return fn(value, True) if fn is not None else _generic_text(param, value, True)


# Re-export law classes for panel modules.
__all__ = [
    "CompressorSpec",
    "TransferCurve",
    "CapsCompressLaw",
    "CalfCompressorLaw",
    "CalfMonoCompressorLaw",
    "DecibelKneeLaw",
    "MdaDynamicsLaw",
    "FormatFn",
    "THRESH_COLOR",
    "RATIO_COLOR",
    "MAKEUP_COLOR",
    "KNEE_COLOR",
    "db_format",
    "linear_db_format",
    "calf_mono_knee_format",
    "caps_threshold_format",
    "ratio_format",
    "unitless_format",
    "ms_format",
    "adaptive_ms_format",
    "seconds_ms_format",
    "mda_ratio_format",
    "mda_gate_thr_format",
    "caps_mode_format",
    "calf_stereo_link_format",
]

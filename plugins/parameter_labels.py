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

import re
from collections import Counter
from functools import lru_cache
from typing import TYPE_CHECKING

from common.parameter import Symbol
from uilib.misc import get_text_size, truncate_middle

if TYPE_CHECKING:
    import pygame._freetype


# Substitutions are cumulative, in preference order.
_RULES = tuple(
    (re.compile(r"\b(?:" + pattern + r")\b", re.I), replacement)
    for pattern, replacement in (
        ("high[ -]?pass filter", "HPF"),
        ("low[ -]?pass filter", "LPF"),
        ("high[ -]?pass", "HP"),
        ("low[ -]?pass", "LP"),
        ("frequency", "Freq"),
        ("threshold", "Thresh"),
        ("modulation", "Mod"),
        ("channel", "Ch"),
        ("oscillator", "Osc"),
        ("envelope", "Env"),
        ("left", "L"),
        ("right", "R"),
        ("input", "In"),
        ("output", "Out"),
        ("volume", "Vol"),
        ("level", "Lvl"),
        ("feedback", "Fbk"),
        ("attack", "Atk"),
        ("release", "Rel"),
        ("delay", "Dly"),
        ("sidechain", "SC"),
        ("sample and hold", "S&H"),
        ("triangle", "Tri"),
        ("square", "Sq"),
        ("modulated", "Mod"),
        ("resonance", "Res"),
        ("amount", "Amt"),
        ("sensitivity", "Sens"),
        ("balance", "Bal"),
        ("control", "Ctrl"),
        ("filter", "Filt"),
        ("distortion", "Dist"),
        ("crossover", "Xover"),
        ("amplitude", "Amp"),
        ("bandwidth", "BW"),
        ("sustain", "Sus"),
        ("decay", "Dec"),
        ("makeup gain", "Makeup"),
        ("cutoff", "Cut"),
        ("distance", "Dist"),
        ("left/right", "L/R"),
        ("crossfeed", "Xfeed"),
        ("randomness", "Rand"),
        ("harmonics", "Harm"),
        ("stereo", "St"),
        ("phase", "Ph"),
        ("offset", "Ofs"),
        ("gain", "Gn"),
        ("reduction", "Red"),
        ("global", "Gbl"),
        ("chorus", "Cho"),
        ("depth", "Dpt"),
        ("transpose", "Trans"),
        ("detune", "Det"),
        ("room", "Rm"),
        ("length", "Len"),
        ("height", "Ht"),
        ("width", "Wid"),
        ("speed", "Spd"),
        ("mode", "Md"),
        ("time", "Tm"),
        ("tuning", "Tune"),
        ("compression", "Comp"),
        ("emphasis", "Emph"),
        ("center", "Ctr"),
        ("osc(\\d+)", "O\\1"),
        ("trans", "Tp"),
        ("note-on", "On"),
        ("note-off", "Off"),
        ("position", "Pos"),
        ("acceleration", "Accel"),
        ("grain", "Gr"),
        ("spacing", "Spc"),
        ("tap (\\d+)", "T\\1"),
        ("mid b(\\d+)", "M\\1"),
        ("ratio", "Rat"),
        ("control changes", "CC"),
        ("ctrl changes", "CC"),
        ("program changes", "PC"),
        ("polykey-pressure", "Poly AT"),
        ("block", "Blk"),
        ("cho gbl", "Cho G"),
        ("master", "Mstr"),
        ("gr size", "Gr Sz"),
        ("(\\d+)Hz lvl", "\\1Hz"),
        ("band (\\d+)", "B\\1"),
        ("lfo intensity", "LFO Amt"),
        ("dly tm sync", "Dly Sync"),
        ("dly twice", "Dly 2x"),
        ("factor", "Mult"),
        ("source", "Src"),
        ("voice count", "Voices"),
        ("brightness", "Bright"),
        ("saturation", "Sat"),
        ("correction", "Corr"),
        ("antialiasing", "AntiAlias"),
    )
)


_CAMEL_CASE = re.compile(r"(?<=[a-z])(?=[A-Z][a-z])")
_CUT = re.compile(r"\b(high|low)cut\b", re.I)
_COMPOUND = re.compile(
    r"\b(lfo|amp|filter|noise|pulse|input|output|delay|speed|reverb|room|pre)"
    r"(intensity|type|rate|sync|waveform|drive|volume|time|twice|factor|level|size|delay)"
    r"(sync|ms|\d+)?\b",
    re.I,
)
_MID = re.compile(r"\b(Lo|Hi) Mid\b")
_ACRONYM = re.compile(r"\b(lfo|midi|[lr])\b")
_WORD = re.compile(r"[a-z]+")
_BAND_SYMBOL = re.compile(r"(L|M[0-9]*|H)(.+)", re.I)
_INDEX = re.compile(r"(\d+)$")
_BAND = re.compile(r"Level of band (\d+) Hz", re.I)
_CROSSOVER = re.compile(r"(Low|Mid)-(Mid|High) Freq|([LM]) <> ([MH])", re.I)
_STEREO = re.compile(r"(L|Left|R|Right) (?:Haas )?(Delay|Feedback)", re.I)
_GLOBAL_DEPTH = re.compile(r"(?:(\w+) )?global depth", re.I)
_UNIT = re.compile(r"\((ms|dB|inches|mm|cm|m|Hz|s)\)")


@lru_cache(maxsize=512)
def _normalize(name: str) -> str:
    name = _CUT.sub(lambda m: m[1] + " cut", name.replace("_", " "))
    name = _COMPOUND.sub(lambda m: " ".join(part for part in m.groups() if part), name)
    name = _CAMEL_CASE.sub(" ", name)
    name = _MID.sub(lambda m: m[1] + "Mid", name)
    name = _ACRONYM.sub(lambda m: m[0].upper(), name)
    return " ".join(name.split())


class ParameterLabels:
    def __init__(self, plugin: str, names: dict[Symbol, str]):
        self._plugin = set(_WORD.findall(plugin.lower()))
        self._names = names
        keys = [_CAMEL_CASE.sub(" ", n.replace("_", " ")).lower() for n in names.values()]
        self._full = Counter(keys)
        self._words = Counter(word for n in keys for word in set(n.split()))
        self._prefix = next(iter(self._full), "").partition(" ")[0]
        if not all(n.startswith(self._prefix + " ") for n in self._full):
            self._prefix = ""

    def _simplify(self, symbol: Symbol, name: str) -> str:
        if self._full[name.lower()] > 1:
            stem = "freq" if name.lower() == "frequency" else name.lower()
            band = _BAND_SYMBOL.fullmatch(symbol)
            if band and band[2].lower() == stem:
                return f"{band[1]} {name}"
            number = _INDEX.search(symbol)
            if number:
                return f"{name} {number[1]}"
        band = _BAND.fullmatch(name)
        if band:
            return f"{band[1]}Hz Level"
        crossover = _CROSSOVER.fullmatch(name)
        if crossover:
            return name[0].upper() + "↔" + (crossover[2] or crossover[4])[0].upper()
        words = name.lower().split()
        if len(words) < 2:
            return name
        first, last = words[0], words[-1]
        if first in {"filter", "distortion", "chorus", "reverb"} and (first in self._plugin or first == self._prefix):
            return name.split(" ", 1)[1]
        stereo = _STEREO.fullmatch(name)
        if stereo:
            pair = [n for n in self._full if n.endswith(last) and _STEREO.fullmatch(n)]
            if len(pair) == 2 and {n[0].upper() for n in pair} == {"L", "R"}:
                return f"{first[0].upper()} {last.title()}"
        if words == ["master", "gain"] and self._words["master"] == 1:
            return "Master"
        if words in (["left", "echo", "level"], ["right", "echo", "level"]):
            return name.split()[0][0] + " Echo"
        if len(words) == 2:
            if (
                first in {"envelope", "mod", "modulation", "stereo", "oscillator", "tube", "grain"}
                and last
                in {
                    "attack",
                    "release",
                    "decay",
                    "sustain",
                    "hold",
                    "detune",
                    "depth",
                    "rate",
                    "phase",
                    "drive",
                    "density",
                    "duration",
                    "width",
                }
                and self._words[last] == 1
            ):
                return name.split()[1]
            for family in ({"low", "lomid", "mid", "himid", "high"}, {"wet", "dry"}, {"input", "output"}):
                if (
                    first in family
                    and last in {"gain", "lvl", "level", "amount"}
                    and any(f"{other} {last}" in self._full for other in family - {first})
                ):
                    return name.split()[0]
        return name

    def fit(self, symbol: Symbol, font: pygame._freetype.Font, max_width: int, *, uppercase: bool = False) -> str:
        name = self._names[symbol]
        normalized = _normalize(name)
        text = self._simplify(symbol, normalized)
        if text.lower() != normalized.lower() and text.lower() in self._full:
            text = name
        shown = text.upper() if uppercase else text[:1].upper() + text[1:]
        if get_text_size(shown, font)[0] <= max_width:
            return shown
        depth = _GLOBAL_DEPTH.fullmatch(text)
        if depth:
            candidate = depth[1] or "Depth All"
            if candidate.lower() not in self._full:
                shown = candidate.upper() if uppercase else candidate
                if get_text_size(shown, font)[0] <= max_width:
                    return shown
        for compact in _abbreviations(text):
            if compact.lower() in self._full:
                continue
            shown = compact.upper() if uppercase else compact[:1].upper() + compact[1:]
            if get_text_size(shown, font)[0] <= max_width:
                return shown
        original = name.upper() if uppercase else name
        if name != normalized and get_text_size(original, font)[0] <= max_width:
            return original
        if get_text_size("…", font)[0] > max_width:
            return ""
        return truncate_middle(shown, font, max_width)


@lru_cache(maxsize=256)
def _abbreviations(text: str) -> tuple[str, ...]:
    compact = _UNIT.sub(lambda m: "in" if m[1] == "inches" else m[1], text)
    candidates = [] if compact == text else [compact]
    for pattern, replacement in _RULES:
        if pattern.search(compact):
            compact = pattern.sub(replacement, compact)
            candidates.append(compact)
    return tuple(candidates)

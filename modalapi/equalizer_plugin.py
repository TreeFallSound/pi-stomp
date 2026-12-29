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

from collections.abc import Mapping

from common.parameter import BYPASS_SYMBOL, TTL_INTEGER, TTL_LOGARITHMIC, TTL_TOGGLED, Parameter, PortInfo, Ranges
from modalapi.plugin import Plugin
from modalapi.plugin_customization import PluginCustomization

EQUALIZER_INSTANCE_ID = "pistomp_equalizer"
EQUALIZER_URI = "http://gareus.org/oss/lv2/fil4#stereo"


def _toggle(symbol: str, name: str, default: float) -> PortInfo:
    ranges = Ranges(minimum=0.0, maximum=1.0, default=default)
    return PortInfo(symbol=symbol, name=name, ranges=ranges, properties=[TTL_INTEGER, TTL_TOGGLED])


def _gain(symbol: str, name: str) -> PortInfo:
    return PortInfo(
        symbol=symbol, name=name, ranges={"minimum": -18.0, "maximum": 18.0, "default": 0.0}, units={"symbol": "dB"}
    )


def _freq(symbol: str, name: str, minimum: float, maximum: float, default: float) -> PortInfo:
    ranges = Ranges(minimum=minimum, maximum=maximum, default=default)
    return PortInfo(symbol=symbol, name=name, ranges=ranges, units={"symbol": "Hz"}, properties=[TTL_LOGARITHMIC])


def _width(symbol: str, name: str, minimum: float, maximum: float, default: float) -> PortInfo:
    return PortInfo(symbol=symbol, name=name, ranges={"minimum": minimum, "maximum": maximum, "default": default})


# x42-eq's control inputs, from fil4.ttl. For a plugin on a board, MOD-UI reads them for us.
PORTS: tuple[PortInfo, ...] = (
    _gain("gain", "Gain"),
    _toggle("HighPass", "Highpass", 0.0),
    _freq("HPfreq", "Highpass Frequency", 5.0, 1250.0, 20.0),
    _width("HPQ", "Highpass Resonance", 0.0, 1.4, 0.7),
    _toggle("LowPass", "Lowpass", 0.0),
    _freq("LPfreq", "Lowpass Frequency", 500.0, 20000.0, 20000.0),
    _width("LPQ", "Lowpass Resonance", 0.0, 1.4, 1.0),
    _toggle("LSsec", "Lowshelf", 1.0),
    _freq("LSfreq", "Lowshelf Frequency", 25.0, 400.0, 80.0),
    _width("LSq", "Lowshelf Bandwidth", 0.0625, 4.0, 1.0),
    _gain("LSgain", "Lowshelf Gain"),
    _toggle("sec1", "Section 1", 1.0),
    _freq("freq1", "Frequency 1", 20.0, 2000.0, 160.0),
    _width("q1", "Bandwidth 1", 0.0625, 4.0, 0.5),
    _gain("gain1", "Gain 1"),
    _toggle("sec2", "Section 2", 1.0),
    _freq("freq2", "Frequency 2", 40.0, 4000.0, 397.0),
    _width("q2", "Bandwidth 2", 0.0625, 4.0, 0.5),
    _gain("gain2", "Gain 2"),
    _toggle("sec3", "Section 3", 1.0),
    _freq("freq3", "Frequency 3", 100.0, 10000.0, 1250.0),
    _width("q3", "Bandwidth 3", 0.0625, 4.0, 0.5),
    _gain("gain3", "Gain 3"),
    _toggle("sec4", "Section 4", 1.0),
    _freq("freq4", "Frequency 4", 200.0, 20000.0, 2500.0),
    _width("q4", "Bandwidth 4", 0.0625, 4.0, 0.5),
    _gain("gain4", "Gain 4"),
    _toggle("HSsec", "Highshelf", 1.0),
    _freq("HSfreq", "Highshelf Frequency", 1000.0, 16000.0, 8000.0),
    _width("HSq", "Highshelf Bandwidth", 0.0625, 4.0, 1.0),
    _gain("HSgain", "Highshelf Gain"),
)


def build_equalizer_plugin(values: Mapping[str, float], *, enabled: bool, customization: PluginCustomization) -> Plugin:
    parameters = {
        BYPASS_SYMBOL: Parameter(
            PortInfo(symbol=BYPASS_SYMBOL, shortName="bypass", ranges={"minimum": 0.0, "maximum": 1.0}),
            0.0 if enabled else 1.0,
            None,
            EQUALIZER_INSTANCE_ID,
        )
    }
    for port in PORTS:
        parameter = Parameter(port, 0.0, None, EQUALIZER_INSTANCE_ID)
        lo, hi = parameter.declared_extents
        parameter.reconcile(max(lo, min(hi, values.get(parameter.symbol, parameter.default))))
        parameters[parameter.symbol] = parameter
    plugin = Plugin(
        EQUALIZER_INSTANCE_ID,
        parameters,
        {"name": "Equalizer"},
        category="Filter",
        uri=EQUALIZER_URI,
        customization=customization,
    )
    remember_as_saved(plugin)
    return plugin


def remember_as_saved(plugin: Plugin) -> None:
    """What Reset returns to."""
    plugin.pedalboard_snapshot = {symbol: p.value for symbol, p in plugin.parameters.items()}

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

"""Parametric Amp: a NAM player whose models bring their own knobs.

LV2 fixes a port's name, so the plugin has eight generic ones and describes the
loaded model's controls in a JSON property:
{"resizable": true, "controls": [{"name": "Gain", "min": 0, "max": 10}, {"name": "Bright", "positions": ["Off", "On"]}]}
"""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from typing import NotRequired, TypedDict

from common.parameter import TTL_ENUMERATION, PortInfo, Symbol
from modalapi.plugin_customization import PinnedParam, PortDescriptions
from plugins.customization import register
from plugins.nam import NAM_CUSTOMIZATION

PARAMETRIC_AMP_URI = "https://github.com/TreeFallSound/parametric-amp-lv2"
_CONTROLS_URI = f"{PARAMETRIC_AMP_URI}#controls"
_CONTROL_PORTS = tuple(Symbol(f"control_{n}") for n in range(1, 9))
_QUALITY = Symbol("quality_scale")


class _Knob(TypedDict):
    name: str
    min: float
    max: float


class _Switch(TypedDict):
    name: str
    positions: list[str]


class _Model(TypedDict):
    resizable: NotRequired[bool]  # holds both a Full and a Lite network
    controls: NotRequired[list[_Knob | _Switch]]


def _describe(symbol: Symbol, control: _Knob | _Switch) -> PortInfo:
    """Ports run 0 to 1 whatever the model's own range; switch positions share it evenly."""
    name = str(control["name"])
    if "positions" not in control:
        return {
            "symbol": symbol,
            "shortName": name,
            "displayRanges": {"minimum": float(control["min"]), "maximum": float(control["max"])},
        }
    positions = control["positions"]
    last = max(1, len(positions) - 1)
    return {
        "symbol": symbol,
        "shortName": name,
        "properties": [TTL_ENUMERATION],
        "scalePoints": [{"label": str(label), "value": i / last} for i, label in enumerate(positions)],
    }


def _parse_controls(param_uri: str, value: str) -> PortDescriptions | None:
    if param_uri != _CONTROLS_URI:
        return None
    try:
        model: _Model = json.loads(value)
        controls = model.get("controls", [])
        ports: dict[Symbol, PortInfo | None] = dict.fromkeys(_CONTROL_PORTS)
        ports.update({symbol: _describe(symbol, c) for symbol, c in zip(_CONTROL_PORTS, controls)})
        ports[_QUALITY] = {"symbol": _QUALITY} if model.get("resizable") else None
    except (AttributeError, KeyError, TypeError, ValueError):
        logging.warning(f"Parametric Amp sent controls we cannot read: {value!r}")
        return None
    return PortDescriptions(ports)


register(
    PARAMETRIC_AMP_URI,
    customization=replace(
        NAM_CUSTOMIZATION,
        pinned_params=(
            PinnedParam(Symbol("input_level"), "Input"),
            PinnedParam(Symbol("output_level"), "Output"),
        ),
    ),
    patch_data_fn=_parse_controls,
)

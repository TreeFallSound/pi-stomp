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

import json
import logging
from collections.abc import Mapping
from typing import NotRequired, TypedDict

from common.parameter import TTL_ENUMERATION, Parameter, PortInfo, Symbol

PORT_DESCRIPTIONS_URI = "https://github.com/TreeFallSound/pi-stomp/ns#portDescriptions"


class _Named(TypedDict):
    name: NotRequired[str]


class _Knob(_Named):
    min: float
    max: float


class _Switch(_Named):
    positions: list[str]


# Documented in docs/port-descriptions.md
PortDescription = _Named | _Knob | _Switch


def _overlay(param: Parameter, description: PortDescription) -> PortInfo:
    info: PortInfo = {"symbol": param.symbol}
    lo, hi = param.declared_extents
    if "name" in description:
        info["shortName"] = str(description["name"])
    if "positions" in description:
        positions = description["positions"]
        step = (hi - lo) / max(1, len(positions) - 1)
        info["properties"] = [TTL_ENUMERATION]
        info["scalePoints"] = [{"label": str(label), "value": lo + i * step} for i, label in enumerate(positions)]
    elif "min" in description:
        info["displayRanges"] = {"minimum": float(description["min"]), "maximum": float(description["max"])}
    return info


def parse_port_descriptions(
    value: str, parameters: Mapping[Symbol, Parameter]
) -> dict[Symbol, PortInfo | None] | None:
    """What to `describe` each parameter as, or None if the message is unreadable."""
    try:
        described: dict[str, PortDescription | None] = json.loads(value)
        overlays: dict[Symbol, PortInfo | None] = {}
        for symbol, param in parameters.items():
            description = described.get(symbol, _Named())
            overlays[symbol] = None if description is None else _overlay(param, description)
        return overlays
    except (AttributeError, KeyError, TypeError, ValueError):
        logging.warning(f"Unreadable port descriptions: {value!r}")
        return None

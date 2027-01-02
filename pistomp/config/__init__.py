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

import logging
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import msgspec

from pistomp.config import adapt_controls, adapt_v1
from pistomp.config.adapt_v1 import adapt
from pistomp.config.model import LongpressMidiCC, PedalboardConfig
from pistomp.config.schema_controls import DEVICE_FILE, PEDALBOARD_FILE, Controls, parse_controls
from pistomp.config.schema_v1 import (
    ConfigDocument,
    ConfigError,
    data_dir,
    hardware_version,
    json_schema,
    load_cfg_from_file,
    load_default_cfg,
    merge,
    parse,
    read_bundle_config,
)

__all__ = [
    "ConfigDocument",
    "ConfigError",
    "Layers",
    "board_controls",
    "hardware_version",
    "json_schema",
    "layers",
    "load_cfg_from_file",
    "load_default_cfg",
    "parse",
    "resolve",
]

_SECTIONS = ("controls",)


def _read(path: Path) -> dict[Any, Any]:
    try:
        raw = msgspec.yaml.decode(path.read_bytes())
    except FileNotFoundError:
        return {}
    except (OSError, msgspec.DecodeError):
        logging.exception("config: ignoring %s", path)
        return {}
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        logging.warning("config: ignoring %s, expected a mapping", path)
        return {}
    for name in raw:
        if name not in _SECTIONS:
            logging.warning("config: %s: ignoring unknown section %r", path, name)
    return raw


def _gear(config: PedalboardConfig) -> set[str]:
    holds = (
        *(b.longpress for b in config.footswitches),
        *(b.longpress for b in config.encoders),
        *(c.action for c in config.chords),
    )
    ports = (
        *(h.midi_port for h in holds if isinstance(h, LongpressMidiCC)),
        *(b.midi_port for b in (*config.footswitches, *config.encoders, *config.analog_controls)),
    )
    return {port for port in ports if port is not None}


def board_controls(bundle: str | Path) -> Controls:
    path = Path(bundle) / PEDALBOARD_FILE
    return parse_controls(_read(path).get("controls"), "pedalboard", path)


@dataclass(frozen=True)
class Layers:
    """The config after each file, lowest first. Without a board, the last two equal `device`."""

    standard: PedalboardConfig  # default_config.yml
    device: PedalboardConfig  # + device.yml
    board: PedalboardConfig  # + the board's config.yml
    resolved: PedalboardConfig  # + the board's pedalboard.yml
    device_controls: Controls
    board_controls: Controls


def layers(default: ConfigDocument, bundle: str | Path | None = None, directory: str | Path = data_dir) -> Layers:
    """`directory` holds device.yml. A missing or broken file counts as empty."""
    standard = adapt(merge(default))

    path = Path(directory) / DEVICE_FILE
    device_controls = parse_controls(_read(path).get("controls"), "device", path)
    device = board = resolved = adapt_controls.apply(standard, device_controls, "device")
    controls = Controls()
    old = standard
    if bundle is not None:
        document = read_bundle_config(bundle)
        if document is not None:
            old = adapt(merge(default, document))
            board = adapt_v1.overlay(device, document, old)
        controls = board_controls(bundle)
        resolved = adapt_controls.apply(board, controls, "pedalboard")

    if not resolved.external_midi.get("enabled", False) and _gear(resolved) - _gear(old):
        # Enabling the gear must not also start the old on-load messages.
        resolved = replace(resolved, external_midi={**resolved.external_midi, "enabled": True, "messages": {}})
    return Layers(standard, device, board, resolved, device_controls, controls)


def resolve(
    default: ConfigDocument, bundle: str | Path | None = None, directory: str | Path = data_dir
) -> PedalboardConfig:
    """The config for `bundle`, or for the device alone."""
    return layers(default, bundle, directory).resolved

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
from dataclasses import replace
from pathlib import Path
from typing import Any

import msgspec

from pistomp.config import adapt_controls, adapt_v1
from pistomp.config.adapt_v1 import adapt
from pistomp.config.model import LongpressMidiCC, PedalboardConfig
from pistomp.config.schema_controls import DEVICE_FILE, PEDALBOARD_FILE, parse_controls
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
    "hardware_version",
    "json_schema",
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


def resolve(
    default: ConfigDocument, bundle: str | Path | None = None, directory: str | Path = data_dir
) -> PedalboardConfig:
    """The config for `bundle`, or for the device alone. `directory` holds device.yml.
    A missing or broken file counts as empty."""
    base = adapt(merge(default))

    path = Path(directory) / DEVICE_FILE
    config = adapt_controls.apply(base, parse_controls(_read(path).get("controls"), "device", path), "device")
    old = base
    if bundle is not None:
        document = read_bundle_config(bundle)
        if document is not None:
            old = adapt(merge(default, document))
            config = adapt_v1.overlay(config, document, old)
        path = Path(bundle) / PEDALBOARD_FILE
        config = adapt_controls.apply(
            config, parse_controls(_read(path).get("controls"), "pedalboard", path), "pedalboard"
        )

    if not config.external_midi.get("enabled", False) and _gear(config) - _gear(old):
        # Enabling the gear must not also start the old on-load messages.
        config = replace(config, external_midi={**config.external_midi, "enabled": True, "messages": {}})
    return config

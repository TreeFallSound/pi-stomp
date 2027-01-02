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

"""Config loading: the file formats, their adapters, and the model.

Import the model types from `pistomp.config.model`. This module holds the
entry points that read a file.
"""

from dataclasses import replace
from pathlib import Path

from pistomp.config import adapt_controls, adapt_v1
from pistomp.config.adapt_v1 import adapt
from pistomp.config.model import ControlType, EncoderBinding, LongpressMidiCC, PedalboardConfig
from pistomp.config.schema_controls import (
    DEVICE_FILE,
    HARDWARE_FILE,
    PEDALBOARD_FILE,
    Controls,
    parse_controls,
    parse_wiring,
    read_yaml,
)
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

STANDARD_DIR = Path(__file__).resolve().parent / "standard"


def _read_board(bundle: str | Path | None) -> Controls | None:
    path = Path(bundle) / PEDALBOARD_FILE if bundle is not None else None
    if path is None or not path.exists():
        return None
    return parse_controls(read_yaml(path), "pedalboard", path)


def _read_device(version: float, directory: Path) -> tuple[PedalboardConfig, PedalboardConfig] | None:
    """The wiring alone, then with this device's controls. None until the player
    has a device.yml or a hardware.yml."""
    device, hardware = directory / DEVICE_FILE, directory / HARDWARE_FILE
    if not device.exists() and not hardware.exists():
        return None
    standard = STANDARD_DIR / ("v3" if version >= 3.0 else "v2")
    wired = adapt_controls.wire(
        version,
        tuple(parse_wiring(read_yaml(path), path) for path in (standard / HARDWARE_FILE, hardware)),
    )
    config = wired
    for path in (standard / DEVICE_FILE, device):
        config = adapt_controls.apply(config, parse_controls(read_yaml(path), "device", path), wired)
    return wired, config


def _with_knob_ccs(wired: PedalboardConfig) -> PedalboardConfig:
    """default_config.yml cannot give the volume knob a CC, so a board that makes
    it an ordinary knob takes the standard one, unless another control sends it."""
    standard = STANDARD_DIR / ("v3" if wired.version >= 3.0 else "v2") / HARDWARE_FILE
    ours = adapt_controls.wire(wired.version, (parse_wiring(read_yaml(standard), standard),))
    taken = {b.midi_CC for b in (*wired.footswitches, *wired.encoders, *wired.analog_controls)}

    def filled(binding: EncoderBinding) -> EncoderBinding:
        own = ours.encoder(binding.id)
        if binding.type is not ControlType.VOLUME or own is None or own.midi_CC in taken:
            return binding
        return replace(binding, midi_CC=own.midi_CC)

    return replace(wired, encoders=tuple(filled(b) for b in wired.encoders))


def _reaches_gear(config: PedalboardConfig) -> bool:
    holds = (
        *(b.longpress for b in config.footswitches),
        *(b.longpress for b in config.encoders),
        *(c.action for c in config.chords),
    )
    return any(isinstance(h, LongpressMidiCC) and h.midi_port is not None for h in holds) or any(
        b.midi_port is not None for b in (*config.footswitches, *config.encoders, *config.analog_controls)
    )


def resolve(
    default: ConfigDocument, bundle: str | Path | None = None, directory: str | Path = data_dir
) -> PedalboardConfig:
    """The configuration in effect for one pedalboard bundle.

    A device.yml or hardware.yml replaces default_config.yml, and a
    pedalboard.yml replaces the controls of the bundle's config.yml. Blends and
    the MIDI sent on load have no place in the new files yet, so they always
    come from the old ones.
    """
    old_board = read_bundle_config(bundle)
    old = adapt(merge(default, old_board))
    board = _read_board(bundle)
    device = _read_device(old.version, Path(directory))
    if board is None and device is None:
        return old

    if device is None:
        config = adapt(merge(default))
        wired = _with_knob_ccs(config)
    else:
        wired, config = device
        if board is None and old_board is not None:
            config = adapt_v1.overlay(config, old_board)
    if board is not None:
        config = adapt_controls.apply(config, board, wired)

    external = old.external_midi
    if not external.get("enabled", False) and _reaches_gear(config):
        # Choosing gear is enough to send to it, but the messages stay off.
        external = {**external, "enabled": True, "messages": {}}
    return replace(config, external_midi=external, blend_snapshots=old.blend_snapshots)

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

"""NAM (Neural Amp Modeler) plugin customizations.

Registers custom tile colors, border, display name, and subtitle
for NAM plugin URIs.  A fullscreen panel will be added here in a
future change.
"""

from __future__ import annotations

import os
from dataclasses import replace

from common.color import RectBorder
from modalapi.plugin import Plugin
from common.parameter import Symbol
from modalapi.plugin_customization import PinnedParam
from plugins.customization import PluginCustomization, register

NAM_URIS = (
    "http://github.com/mikeoliphant/neural-amp-modeler-lv2",
    "http://gareus.org/oss/lv2/nam#mono",
    "http://gareus.org/oss/lv2/nam#stereo",
    "https://tone3000.com/plugins/nam",
)
PARAMETRIC_AMP_URI = "https://github.com/TreeFallSound/parametric-amp-lv2"

_NAM_YELLOW = (224, 179, 0)
_NAM_RED = (220, 20, 20)
_NAM_BLUE = (20, 30, 220)


def _model_filename(plugin: Plugin) -> str | None:
    """None for an empty slot, so the tile keeps its generic name."""
    path = next((path for uri, path in plugin.file_paths.items() if uri.endswith("#model")), "")
    return os.path.basename(path) or None


def _nam_display_name(plugin: Plugin) -> str | None:
    name = _model_filename(plugin)
    if name is None:
        return None
    stem, _ = os.path.splitext(name)
    return stem


def _nam_subtitle(plugin: Plugin) -> str | None:
    name = _model_filename(plugin)
    if name is None:
        return None
    return f"NAM: {name}"


_NAM_CUSTOMIZATION = PluginCustomization(
    category="NAM",
    tile_border=RectBorder(
        top=_NAM_RED,
        right=_NAM_YELLOW,
        bottom=_NAM_BLUE,
        left=_NAM_YELLOW,
    ),
    display_name_fn=_nam_display_name,
    subtitle_fn=_nam_subtitle,
    pinned_params=(
        PinnedParam(Symbol("input_level"), "Input"),
        PinnedParam(Symbol("output_level"), "Output"),
        PinnedParam(Symbol("quality_scale"), "Quality"),
    ),
)

register(*NAM_URIS, customization=_NAM_CUSTOMIZATION)
register(
    PARAMETRIC_AMP_URI,
    customization=replace(
        _NAM_CUSTOMIZATION,
        # No Quality: the plugin describes it, and a dial can't follow.
        pinned_params=(
            PinnedParam(Symbol("input_level"), "Input"),
            PinnedParam(Symbol("output_level"), "Output"),
        ),
    ),
)

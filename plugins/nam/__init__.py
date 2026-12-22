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
import re
import urllib.parse
from dataclasses import dataclass, field, replace

from common.color import RectBorder
from modalapi.plugin import Plugin
from common.parameter import Symbol
from modalapi.plugin_customization import FileProperty, PluginExtraData, PinnedParam, extra_data_as
from plugins.customization import PluginCustomization, register

NAM_URIS = (
    "http://github.com/mikeoliphant/neural-amp-modeler-lv2",
    "http://gareus.org/oss/lv2/nam#mono",
    "http://gareus.org/oss/lv2/nam#stereo",
    "https://tone3000.com/plugins/nam",
)

_NAM_YELLOW = (224, 179, 0)
_NAM_RED = (220, 20, 20)
_NAM_BLUE = (20, 30, 220)

_MODEL_RE = re.compile(r"<[^>]*#model>\s+<([^>]+)>")

_ATOM_PATH = "http://lv2plug.in/ns/ext/atom#Path"
_MODEL_URI = "http://github.com/mikeoliphant/neural-amp-modeler-lv2#model"
_GAREUS_MODEL_URI = "http://gareus.org/oss/lv2/nam#model"
_FALLBACK_MODEL_URIS = {
    NAM_URIS[0]: _MODEL_URI,
    NAM_URIS[1]: _GAREUS_MODEL_URI,
    NAM_URIS[2]: _GAREUS_MODEL_URI,
}


@dataclass(frozen=True)
class NamData(PluginExtraData):
    """The model file referenced by a NAM instance's effect TTL or property."""

    model_path: str
    ttl_escaped: bool = field(default=False, compare=False, repr=False)

    def resolve_bundle(self, bundlepath: str, instance_number: int | None) -> "NamData":
        if not self.ttl_escaped or not self.model_path:
            return self
        decoded = urllib.parse.unquote(self.model_path)
        if decoded.startswith("file://"):
            parsed = urllib.parse.urlparse(decoded)
            return replace(self, model_path=urllib.parse.unquote(parsed.path), ttl_escaped=False)
        if os.path.isabs(decoded):
            return replace(self, model_path=decoded, ttl_escaped=False)
        if bundlepath and instance_number is not None:
            effect_dir = os.path.join(bundlepath, f"effect-{instance_number}")
            return replace(self, model_path=os.path.realpath(os.path.join(effect_dir, decoded)), ttl_escaped=False)
        return self


def _parse_nam(ttl: str) -> NamData | None:
    m = _MODEL_RE.search(ttl)
    return NamData(model_path=m.group(1), ttl_escaped=True) if m else None


def _is_model_uri(param_uri: str) -> bool:
    local = param_uri.rsplit("#", 1)[-1].rsplit("/", 1)[-1]
    return param_uri == _MODEL_URI or local.lower() == "model"


def _patch_nam(param_uri: str, value: str) -> NamData | None:
    if not _is_model_uri(param_uri):
        return None
    return NamData(model_path=value)


def _patch_nam_for_plugin(plugin: Plugin, param_uri: str, value: str) -> NamData | None:
    if param_uri == nam_model_property(plugin):
        return NamData(model_path=value)
    return None


def _resolve_escaped_path(plugin: Plugin, raw: str) -> str:
    decoded = urllib.parse.unquote(raw)
    if decoded.startswith("file://"):
        parsed = urllib.parse.urlparse(decoded)
        return urllib.parse.unquote(parsed.path)
    if os.path.isabs(decoded):
        return decoded
    if plugin.bundle_path and plugin.instance_number is not None:
        effect_dir = os.path.join(plugin.bundle_path, f"effect-{plugin.instance_number}")
        return os.path.realpath(os.path.join(effect_dir, decoded))
    return decoded


def nam_model_path(plugin: Plugin) -> str:
    """The original model path, resolved to an absolute path when it came from
    an effect TTL. Raw WebSocket paths are returned verbatim (literal % stays)."""
    data = extra_data_as(plugin, NamData)
    if data is None or not data.model_path:
        return ""
    if data.ttl_escaped:
        return _resolve_escaped_path(plugin, data.model_path)
    return data.model_path


def nam_model_property(plugin: Plugin) -> str | None:
    """The instance's writable atom:Path model property from plugin metadata."""
    params = (plugin.info or {}).get("parameters") or []
    candidates: list[dict] = []
    for param in params:
        if not isinstance(param, dict):
            continue
        if param.get("writable") and param.get("type") == _ATOM_PATH:
            uri = param.get("uri")
            if isinstance(uri, str) and uri:
                candidates.append(param)
    if candidates:
        for param in candidates:
            if param["uri"] == _MODEL_URI:
                return _MODEL_URI
        for param in candidates:
            if _is_model_uri(param["uri"]):
                return param["uri"]
        for param in candidates:
            file_types = param.get("fileTypes") or []
            if isinstance(file_types, list) and "nammodel" in file_types:
                return param["uri"]
        for param in candidates:
            text = f"{param.get('label', '')} {param.get('shortName', '')}".lower()
            if "model" in text:
                return param["uri"]
        uri = candidates[0]["uri"]
        return uri if isinstance(uri, str) else None
    return _FALLBACK_MODEL_URIS.get(plugin.uri or "")


def _model_filename(plugin: Plugin) -> str | None:
    path = nam_model_path(plugin)
    if not path:
        return None
    return os.path.basename(path)


def _nam_display_name(plugin: Plugin) -> str | None:
    name = _model_filename(plugin)
    if name is None:
        return None
    stem, _ = os.path.splitext(name)
    return stem


def _nam_model_row_value(plugin: Plugin) -> str:
    return _nam_display_name(plugin) or ""


def _nam_subtitle(plugin: Plugin) -> str | None:
    name = _model_filename(plugin)
    if name is None:
        return None
    return f"NAM: {name}"


def _open_nam_model_picker(plugin: Plugin, handler, on_close) -> None:
    from plugins.nam.model_picker import open_model_picker

    open_model_picker(plugin, handler, on_close)


register(
    *NAM_URIS,
    customization=PluginCustomization(
        tile_active_color=_NAM_YELLOW,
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
        file_property=FileProperty(
            label="Model",
            property_uri_fn=nam_model_property,
            path_fn=nam_model_path,
            display_fn=_nam_model_row_value,
            open_fn=_open_nam_model_picker,
            patch_fn=_patch_nam_for_plugin,
        ),
    ),
    extra_data_fn=_parse_nam,
    patch_data_fn=_patch_nam,
)

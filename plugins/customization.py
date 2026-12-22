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

"""URI → PluginCustomization registry. The type lives in `modalapi.plugin_customization`."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from common.parameter import Symbol
from modalapi.plugin_customization import FileProperty, PluginCustomization, PluginExtraData

__all__ = [
    "FileProperty",
    "PluginCustomization",
    "register",
    "hide_params",
    "lookup",
    "patch_extra_data",
    "registered_uris",
]


ExtraDataParser = Callable[[str], PluginExtraData | None]
# (property URI, value) -> extra data. Returns None for properties it doesn't own.
PatchDataParser = Callable[[str, str], PluginExtraData | None]
_URI_MAP: dict[str, tuple[PluginCustomization, ExtraDataParser | None]] = {}
_PATCH_MAP: dict[str, PatchDataParser] = {}


def register(
    *uris: str,
    customization: PluginCustomization,
    extra_data_fn: ExtraDataParser | None = None,
    patch_data_fn: PatchDataParser | None = None,
) -> None:
    """`extra_data_fn` (if given) is called by `lookup` with the plugin's `effect.ttl` contents to populate `customization.extra_data`.

    `patch_data_fn` does the same from a live `patch_set` value. A freshly added
    plugin has no `effect-N` bundle until the board is saved, so it's the only
    route to extra data for one.
    """
    for uri in uris:
        prior, _ = _URI_MAP.get(uri, (None, None))
        if prior is not None and prior.hidden_params:
            customization = replace(
                customization, hidden_params=customization.hidden_params | prior.hidden_params
            )
        _URI_MAP[uri] = (customization, extra_data_fn)
        if patch_data_fn is not None:
            _PATCH_MAP[uri] = patch_data_fn


def hide_params(*uris: str, symbols: frozenset[Symbol]) -> None:
    """Redundant ports, declared independently of any panel. The plugin package
    owning the panel and the curated table need not know about each other, so
    both this and `register` merge `hidden_params` — either import order works."""
    for uri in uris:
        customization, parser = _URI_MAP.get(uri, (PluginCustomization(), None))
        _URI_MAP[uri] = (
            replace(customization, hidden_params=customization.hidden_params | symbols),
            parser,
        )


def lookup(
    uri: str | None,
    bundlepath: str = "",
    instance_number: int | None = None,
) -> PluginCustomization:
    if not uri:
        return PluginCustomization()
    customization, parser = _URI_MAP.get(uri, (PluginCustomization(), None))
    if parser is not None and instance_number is not None:
        try:
            ttl = (Path(bundlepath) / f"effect-{instance_number}" / "effect.ttl").read_text(encoding="utf-8")
        except OSError:
            return customization
        extra = parser(ttl)
        if extra is not None:
            return replace(customization, extra_data=extra.resolve_bundle(bundlepath, instance_number))
        return customization
    return customization


def patch_extra_data(uri: str | None, param_uri: str, value: str) -> PluginExtraData | None:
    """Extra data for a live `patch_set`, or None if nothing owns this property."""
    if not uri:
        return None
    parser = _PATCH_MAP.get(uri)
    return parser(param_uri, value) if parser is not None else None


def registered_uris() -> frozenset[str]:
    return frozenset(_URI_MAP)

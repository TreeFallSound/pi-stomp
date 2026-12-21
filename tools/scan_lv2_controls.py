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

"""Inventory installed controls via system python3-lilv (run with PYTHONPATH=.)."""

import argparse
import json
import math
import os
from importlib import import_module
from urllib.parse import unquote, urlsplit

from common.parameter import Parameter, PortInfo, ScalePoint, Type

LV2 = "http://lv2plug.in/ns/lv2core#"
PATCH = "http://lv2plug.in/ns/ext/patch#"
MOD = "http://moddevices.com/ns/mod#"


def local_name(uri: str) -> str:
    return uri.rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def scan() -> list[dict]:
    lilv = import_module("lilv")
    world = lilv.World()
    world.load_all()
    input_class = world.new_uri(LV2 + "InputPort")
    control_class = world.new_uri(LV2 + "ControlPort")
    designation_key = world.new_uri(LV2 + "designation")
    short_name_key = world.new_uri(LV2 + "shortName")
    writable_key = world.new_uri(PATCH + "writable")
    records = []
    for plugin in sorted(world.get_all_plugins(), key=lambda p: str(p.get_uri())):
        controls = []
        for index in range(plugin.get_num_ports()):
            port = plugin.get_port_by_index(index)
            if not port.is_a(input_class) or not port.is_a(control_class):
                continue
            default, lo, hi = (float(str(n)) if n is not None else None for n in port.get_range())
            uris = sorted(map(str, port.get_properties() or ()))
            flags = sorted({local_name(uri) for uri in uris})
            designation = port.get(designation_key)
            short_name = port.get(short_name_key)
            points: list[ScalePoint] = sorted(
                (ScalePoint(value=float(str(p.get_value())), label=str(p.get_label()))
                 for p in port.get_scale_points() or ()),
                key=lambda p: (p["value"], p["label"]),
            )
            info = PortInfo(symbol=str(port.get_symbol()), name=str(port.get_name()), properties=flags, scalePoints=points)
            if designation is not None:
                info["designation"] = str(designation)
            if short_name is not None:
                info["shortName"] = str(short_name)
            param = Parameter(info, 0, None)
            reasons = []
            if param.hidden:
                reasons.append("hidden")
            if param.is_trigger:
                reasons.append("trigger")
            if MOD + "tapTempo" in uris:
                reasons.append("tap-tempo")
            if lo is not None and hi is not None and (not math.isfinite(lo) or not math.isfinite(hi) or lo >= hi):
                reasons.append("invalid-or-fixed-range")
            if param.type is Type.ENUMERATION and len({p["value"] for p in points}) < 2:
                reasons.append("enum-without-two-choices")
            controls.append({
                "index": index, "symbol": info["symbol"], "name": param.name, "type": param.type.name,
                "logarithmic": param.is_logarithmic, "default": default, "minimum": lo, "maximum": hi,
                "designation": info.get("designation"), "properties": uris, "scale_points": points,
                "exclusions": reasons,
            })
        writable = sorted(map(str, plugin.get_value(writable_key) or ()))
        records.append({
            "uri": str(plugin.get_uri()), "name": str(plugin.get_name()),
            "bundle": unquote(urlsplit(str(plugin.get_bundle_uri())).path),
            "controls": controls, "patch_writable": writable,
            "visible_count": sum("hidden" not in p["exclusions"] for p in controls),
            "value_count": sum(not p["exclusions"] for p in controls),
        })
    return records


def apply_customizations(records: list[dict]) -> None:
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    from plugins import lookup

    for record in records:
        customization = lookup(record["uri"])
        visible = [
            port for port in record["controls"]
            if "hidden" not in port["exclusions"] and port["symbol"] not in customization.hidden_params
        ]
        record["custom_hidden"] = sorted(
            port["symbol"] for port in record["controls"] if port["symbol"] in customization.hidden_params
        )
        record["custom_panel"] = customization.panel_cls is not None
        record["direct_editor_candidate"] = (
            len(visible) == 1
            and not visible[0]["exclusions"]
            and not record["patch_writable"]
            and not record["custom_panel"]
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="report all plugins, not only the single-control cohorts")
    parser.add_argument("--apply-customizations", metavar="FILE", type=argparse.FileType("r"),
                        help="apply this checkout's UI policy to an inventory saved with --all")
    args = parser.parse_args()
    if args.apply_customizations is not None:
        with args.apply_customizations as source:
            inventory = json.load(source)
        if len(inventory["plugins"]) != inventory["scanned"]:
            parser.error("--apply-customizations requires an inventory generated with --all")
        records = inventory["plugins"]
        apply_customizations(records)
    else:
        records = scan()
    matches = [
        r for r in records
        if len(r["controls"]) == 1 or r["visible_count"] == 1 or r["value_count"] == 1
        or r.get("direct_editor_candidate", False)
    ]
    print(json.dumps(
        {"scanned": len(records), "plugin_count": len(matches), "plugins": records if args.all else matches},
        indent=2, ensure_ascii=False, allow_nan=False,
    ))


if __name__ == "__main__":
    main()

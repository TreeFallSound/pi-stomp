#!/usr/bin/env python3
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

# Writes schemas/*.json, which editors use to check and complete the config files.
#
#     uv run python -m tools.config_schemas

import json
from pathlib import Path

from pistomp.config.schema_controls import DEVICE_FILE, HARDWARE_FILE, PEDALBOARD_FILE, json_schema

SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "schemas"


def rendered() -> dict[Path, str]:
    return {
        SCHEMAS_DIR / Path(name).with_suffix(".json"): json.dumps(json_schema(name), indent=2) + "\n"
        for name in (DEVICE_FILE, PEDALBOARD_FILE, HARDWARE_FILE)
    }


if __name__ == "__main__":
    SCHEMAS_DIR.mkdir(exist_ok=True)
    for path, text in rendered().items():
        path.write_text(text)

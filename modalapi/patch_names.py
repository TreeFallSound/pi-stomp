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

"""Read the names of an external device's patches from a REAPER .reabank file."""

from __future__ import annotations

import logging
import re
from pathlib import Path

PATCH_NAMES_DIR = "patch-names"

_PATCH = re.compile(r"(\d+)\s+(.+)")


def parse_reabank(text: str, source: str | Path) -> dict[int, str]:
    """The patch names of the first bank, by number."""
    names: dict[int, str] = {}
    in_bank = False
    for line_number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line.split()[0].lower() == "bank":
            if in_bank:
                break
            in_bank = True
            continue
        match = _PATCH.fullmatch(line)
        if match is None or int(match[1]) > 127:
            logging.warning("patch names: ignoring %s line %d: %r", source, line_number, line)
            continue
        names[int(match[1])] = match[2]
    return names


def load_patch_names(path: Path) -> dict[int, str]:
    """Names only label the values on the LCD, so an unusable file gives none."""
    try:
        names = parse_reabank(path.read_text(encoding="utf-8-sig", errors="replace"), path)
    except OSError as e:
        logging.warning("patch names: cannot read %s: %s", path, e)
        return {}
    if not names:
        logging.warning("patch names: %s has no names", path)
    return names

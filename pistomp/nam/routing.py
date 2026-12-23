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

"""JACK routing while the NAM Capture page is open.

The board is taken off both outputs: a pedal between Out2 and In2 would otherwise
close a loop through it. Cables from In2 into the board stay, since they only
branch off the signal. Connections are not part of the pedalboard, so loading
another board neither changes nor restores them.
"""

from __future__ import annotations

import logging
import subprocess

IN1 = "system:capture_1"  # guitar
IN2 = "system:capture_2"  # from the pedal
OUT1 = "system:playback_1"  # what the player hears
OUT2 = "system:playback_2"  # to the pedal

# Its LED would flicker through the recording.
INPUT_METER = "pistomp-inputmeter:in_2"

# (source, destination) pairs
Saved = list[tuple[str, str]]


def to_isolate() -> Saved:
    """Every connection that isolate() should remove and restore() put back."""
    saved = [(src, out) for out in (OUT1, OUT2) for src in _connections(out)]
    if INPUT_METER in _connections(IN2):
        saved.append((IN2, INPUT_METER))
    return saved


def isolate(saved: Saved) -> None:
    for src, dst in saved:
        disconnect(src, dst)


def restore(saved: Saved) -> None:
    for src, dst in saved:
        connect(src, dst)


def connect(src: str, dst: str) -> None:
    _run("jack_connect", src, dst)


def disconnect(src: str, dst: str) -> None:
    _run("jack_disconnect", src, dst)


def _connections(port: str) -> list[str]:
    try:
        out = subprocess.check_output(["jack_lsp", "-c", port], stderr=subprocess.DEVNULL, text=True, timeout=2.0)
    except (subprocess.SubprocessError, FileNotFoundError) as exc:
        logging.warning("jack_lsp failed for %s: %s", port, exc)
        return []
    # Output format: port name on its own line, connections indented below it.
    return [line.strip() for line in out.splitlines() if line.startswith((" ", "\t"))]


def _run(tool: str, src: str, dst: str) -> None:
    try:
        subprocess.call([tool, src, dst], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2.0)
    except (subprocess.SubprocessError, FileNotFoundError) as exc:
        logging.warning("%s %s %s failed: %s", tool, src, dst, exc)

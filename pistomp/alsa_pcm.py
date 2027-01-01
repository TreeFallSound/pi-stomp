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

import glob

ASOUND_DIR = "/proc/asound"


def _read_text(path: str) -> str:
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def _parse_hw_params(text: str) -> dict[str, str]:
    params = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        tokens = value.split()
        if sep and tokens:
            params[key.strip()] = tokens[0]
    return params


def read_hw_params(card_index: int = 0) -> dict[str, str]:
    """Parsed hw_params for a card's playback PCM; empty dict if unreadable.

    Values are the first token, so 'rate: 48000 (48000/1)' yields '48000'.
    Empty off-device, or when nothing holds the PCM open (the file reads
    'closed') — on-device we Requires=jack.service, so jackd always does.

    jackd's -p lands in 'period_size', which is what jack_bufsize reports.
    'buffer_size' is period x nperiods (-n) and is not the JACK buffer size.
    """
    return _parse_hw_params(_read_text("%s/card%d/pcm0p/sub0/hw_params" % (ASOUND_DIR, card_index)))


def _status_owner_pid(path: str) -> int | None:
    for line in _read_text(path).splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() == "owner_pid":
            try:
                return int(value.strip())
            except ValueError:
                return None
    return None


def read_active_hw_params() -> dict[str, str]:
    """hw_params for the playback PCM jackd currently holds open, read from /proc."""
    for status_path in glob.glob("%s/card*/pcm[0-9]*p/sub*/status" % ASOUND_DIR):
        pid = _status_owner_pid(status_path)
        if pid is None or _read_text("/proc/%d/comm" % pid).strip() != "jackd":
            continue
        params = _parse_hw_params(_read_text(status_path[:-len("status")] + "hw_params"))
        if params:
            return params
    return {}

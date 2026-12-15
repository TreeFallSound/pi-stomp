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

import json
import subprocess
from dataclasses import dataclass
from typing import Protocol

HELPER = "pistomp-audio-select"
LIST_TIMEOUT_S = 5.0
CHANGE_TIMEOUT_S = 10.0


class AudioSelectError(Exception):
    pass


@dataclass(frozen=True)
class HatInfo:
    overlay: str
    detected: bool


@dataclass(frozen=True)
class ExternalCard:
    id: str
    name: str
    supported: bool


@dataclass(frozen=True)
class DeviceList:
    current: str
    hat: HatInfo
    cards: tuple[ExternalCard, ...]


class AudioSelect(Protocol):
    """Every call blocks on a subprocess: run it on a worker thread."""

    def devices(self) -> DeviceList: ...

    def select_device(self, target: str) -> None: ...

    def select_hat(self, overlay: str) -> None: ...

    def reset(self) -> None: ...


def parse_device_list(text: str) -> DeviceList:
    try:
        raw = json.loads(text)
        hat = raw["hat"]
        cards = tuple(ExternalCard(str(c["id"]), str(c["name"]), bool(c["supported"])) for c in raw["cards"])
        return DeviceList(str(raw["current"]), HatInfo(str(hat["overlay"]), bool(hat["detected"])), cards)
    except (ValueError, KeyError, TypeError) as e:
        raise AudioSelectError(f"unreadable device list: {e}") from e


class SudoAudioSelect:
    def devices(self) -> DeviceList:
        return parse_device_list(self._run(["list"], LIST_TIMEOUT_S))

    def select_device(self, target: str) -> None:
        self._run(["device", target], CHANGE_TIMEOUT_S)

    def select_hat(self, overlay: str) -> None:
        self._run(["hat", overlay], CHANGE_TIMEOUT_S)

    def reset(self) -> None:
        self._run(["reset"], CHANGE_TIMEOUT_S)

    @staticmethod
    def _run(args: list[str], timeout: float) -> str:
        try:
            done = subprocess.run(["sudo", "-n", HELPER, *args], capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError) as e:
            raise AudioSelectError(f"{HELPER} {args[0]}: {e}") from e
        if done.returncode != 0:
            raise AudioSelectError(f"{HELPER} {args[0]} exited {done.returncode}: {done.stderr.strip()}")
        return done.stdout

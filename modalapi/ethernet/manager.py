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

"""Ethernet (wired) status: a read-only view of the pi's JackBridge slave.

The Mac drives the bridge lifecycle. Starting it from here as well leaves two
netadapters contending for one stream.
"""

import logging
import os
import subprocess
import threading
from dataclasses import dataclass
from functools import cached_property
from typing import Optional

from common.util import TEARDOWN_JOIN_S
from pistomp.alsa_pcm import read_hw_params

# From pistomp-companion, packaged by pi-gen-pistomp's `jackbridge` deb.
STATUS_BIN = "/usr/local/libexec/jackbridge/jackbridge-pi-status"
SERVICE = "pi-stomp-jackbridge.service"
POLL_INTERVAL_S = 2.0


def _int(s: Optional[str]) -> int:
    """Parse an int from status output. Return 0 for None, empty, or bad text."""
    if not s:
        return 0
    try:
        return int(s)
    except ValueError:
        return 0


@dataclass(frozen=True)
class LinkStatus:
    netadapters: int
    ports_wired: int
    route: str
    resyncing: bool
    restarts: int
    xruns: tuple[int, int, int]


class EthernetManager:
    """Poll the Ethernet carrier and the JackBridge status on a background thread.

    `_changed` is set when the carrier or service state flips.
    """

    @cached_property
    def iface(self) -> str:
        """First wired (non-loopback, non-wireless) interface found in sysfs."""
        try:
            for name in sorted(os.listdir("/sys/class/net")):
                if name == "lo":
                    continue
                if os.path.exists(f"/sys/class/net/{name}/wireless"):
                    continue
                return name
        except OSError:
            pass
        return "eth0"

    def __init__(self) -> None:
        self.carrier_up: bool = False
        self.service_active: bool = False
        self._link: Optional[LinkStatus] = None
        self._watching: bool = False
        self._ipv4: Optional[str] = None
        self._sample_rate: Optional[int] = None
        self._period: Optional[int] = None
        self._changed: bool = False
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="ethernet-mgr")
        self._thread.start()

    def shutdown(self) -> None:
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=TEARDOWN_JOIN_S)

    # ----- background polling -----

    def _run(self) -> None:
        # Prime state immediately so the first UI tick sees real values.
        self._refresh()
        while not self._stop.is_set():
            self._wake.wait(POLL_INTERVAL_S)
            self._wake.clear()
            if not self._stop.is_set():
                self._refresh()

    def watch_link(self, on: bool) -> None:
        """Read the link status only while someone is looking: the helper opens a JACK client."""
        with self._lock:
            if on == self._watching:
                return
            self._watching = on
            self._link = None
        if on:
            self._wake.set()

    def _refresh(self) -> None:
        carrier = self._probe_carrier()
        active = carrier and self._probe_service_active()
        link = self._probe_link() if active and self._watching else None
        ipv4 = self._probe_ipv4() if carrier else None

        if active:
            # One /proc read. jack_samplerate and jack_bufsize each fork and
            # join the RT graph to read what hw_params already holds.
            params = read_hw_params()
            sample_rate = int(params["rate"]) if "rate" in params else None
            period = int(params["period_size"]) if "period_size" in params else None
        else:
            sample_rate = period = None

        with self._lock:
            if carrier != self.carrier_up or active != self.service_active:
                self._changed = True
            self.carrier_up = carrier
            self.service_active = active
            self._link = link if self._watching else None
            self._ipv4 = ipv4
            self._sample_rate = sample_rate
            self._period = period

    def drain_changed(self) -> bool:
        with self._lock:
            c = self._changed
            self._changed = False
            return c

    def _probe_carrier(self) -> bool:
        try:
            with open(f"/sys/class/net/{self.iface}/carrier") as f:
                return f.read().strip() == "1"
        except OSError:
            return False

    @staticmethod
    def _probe_service_active() -> bool:
        try:
            return subprocess.call(["systemctl", "is-active", "--quiet", SERVICE], timeout=3) == 0
        except Exception as e:
            logging.warning("systemctl is-active failed for %s: %s", SERVICE, e)
            return False

    def _probe_link(self) -> Optional[LinkStatus]:
        status = self._read_pi_status()
        if not status:
            return None
        return LinkStatus(
            netadapters=_int(status.get("netadapters")),
            ports_wired=_int(status.get("ports_wired")),
            route=status.get("route", ""),
            resyncing=status.get("link") == "resyncing",
            restarts=_int(status.get("net_restarts")),
            xruns=(_int(status.get("xruns_1m")), _int(status.get("xruns_5m")), _int(status.get("xruns_15m"))),
        )

    @staticmethod
    def _read_pi_status() -> dict[str, str]:
        """Run jackbridge-pi-status and parse its key=value lines.

        The helper only reads and always exits 0. Any error gives an empty
        dict.
        """
        try:
            out = subprocess.check_output(
                [STATUS_BIN],
                text=True,
                timeout=3,
                stderr=subprocess.DEVNULL,
            )
        except Exception as e:
            logging.debug("jackbridge-pi-status failed: %s", e)
            return {}

        status: dict[str, str] = {}
        for line in out.splitlines():
            key, sep, val = line.partition("=")
            if sep:
                status[key] = val
        return status

    def _probe_ipv4(self) -> Optional[str]:
        try:
            out = subprocess.check_output(["ip", "-4", "-o", "addr", "show", self.iface], timeout=2).decode()
        except Exception as e:
            logging.debug("ip addr show %s failed: %s", self.iface, e)
            return None
        for line in out.splitlines():
            parts = line.split()
            if "inet" in parts:
                i = parts.index("inet")
                if i + 1 < len(parts):
                    return parts[i + 1]
        return None

    # ----- UI-thread reads (cached values; no I/O) -----

    def read_ipv4(self) -> Optional[str]:
        with self._lock:
            return self._ipv4

    def read_jack_settings(self) -> tuple[Optional[int], Optional[int]]:
        with self._lock:
            return self._sample_rate, self._period

    def read_link(self) -> Optional[LinkStatus]:
        """None until the first reading after watch_link(True)."""
        with self._lock:
            return self._link

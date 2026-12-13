# This file is part of pi-stomp.
#
# pi-stomp is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# pi-stomp is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with pi-stomp.  If not, see <https://www.gnu.org/licenses/>.

import logging
import os
import threading
import time
from typing import Callable, Optional

from common.command_queue import CommandQueue

from . import ops
from .bluez import BluezClient
from .commands import RefreshStateCmd
from .types import BtDevice, BtStatus

HCI_SYSFS_DIR = os.path.join(os.sep, "sys", "class", "bluetooth")
_STATE_PROBE_INTERVAL_S = 5.0


def has_adapter(sysfs_dir: str = HCI_SYSFS_DIR) -> bool:
    try:
        return any(name.startswith("hci") for name in os.listdir(sysfs_dir))
    except OSError:
        return False


class BluetoothManager:
    """Owns the bluez client and a CommandQueue.

    Unlike wifi there is no periodic status poll: bluez pushes
    PropertiesChanged, which the client folds into its device table. poll()
    still runs every 2s while a Bluetooth surface is visible, and dedupes on
    a content signature so unchanged polls publish nothing."""

    def __init__(
        self,
        on_status_change: Optional[Callable[[BtStatus], None]] = None,
    ) -> None:
        self.lock: threading.Lock = threading.Lock()
        self.on_status_change: Optional[Callable[[BtStatus], None]] = on_status_change
        # The package's -P policy leaves the radio off until this process has
        # an agent; restore_after_start then powers it and connects known
        # devices. Nothing else may power the adapter first.
        self.client: BluezClient = BluezClient(on_reattach=ops.restore_after_start)
        self.last_status: BtStatus = {}
        self._last_sig: tuple = ()
        self._has_adapter: bool = has_adapter()
        self._capable: bool = False
        self._enabled: bool = False
        self._last_state_probe: float = 0.0
        self.queue: CommandQueue = CommandQueue(self)
        self._start_thread = threading.Thread(target=self._startup, name="bt-start", daemon=True)
        self._start_thread.start()

    # ----- startup / status -----

    def _startup(self) -> None:
        """Probe the image's capability and connect to bluez. Both block, so
        neither may run on the UI thread."""
        if not self._has_adapter:
            return
        self._capable = ops.bluetoothd_is_capable()
        self.sync_service_state()

    def request_refresh(self) -> None:
        """CommandQueue nudges this after a write op; poll() recomputes
        unconditionally, so there is nothing to arm."""
        return

    @property
    def supported(self) -> bool:
        """Hardware present, judged by an hci node in sysfs rather than board
        model — Pi 3/4 do register one, since config.txt gives Bluetooth the
        mini UART rather than disabling it. The node exists whether or not
        bluetoothd runs, which is what lets the menu offer to turn it on."""
        return self._has_adapter

    @property
    def capable(self) -> bool:
        return self._capable

    def status(self) -> BtStatus:
        devices = self.client.snapshot() if self.client.available else []
        return BtStatus(
            supported=self.supported,
            capable=self._capable,
            enabled=self._enabled,
            powered=self.client.powered,
            discovering=self.client.discovering,
            connected=[d["name"] for d in devices if d["connected"]],
        )

    def poll(self, visible: bool = True) -> None:
        """Main-thread tick: drain callbacks, then publish a changed snapshot.

        Callbacks always drain, so a command outlives the menu that issued it.
        The snapshot is recomputed only while a surface that shows it is on
        screen; ghost eviction is time-driven, so the device list has to
        change with no signal from bluez at all."""
        self.queue.poll()
        if not visible:
            return
        self._probe_service_state()
        status = self.status()
        # Devices are not part of the published status, so the status alone
        # cannot tell a new discovery from a repeat — dedupe on both.
        sig = (tuple(sorted(status.items())), self._device_sig())
        with self.lock:
            if sig == self._last_sig:
                return
            self._last_sig = sig
            self.last_status = status
        if self.on_status_change is not None:
            self.on_status_change(status)

    def _probe_service_state(self) -> None:
        now = time.monotonic()
        if now - self._last_state_probe < _STATE_PROBE_INTERVAL_S:
            return
        self._last_state_probe = now
        self.queue.submit_scan(RefreshStateCmd(), lambda _result: None)

    def sync_service_state(self) -> bool:
        """Worker-side reconcile: systemd may have started or stopped the unit
        without the menu. A unit it started needs our client and agent too;
        retry only on the transition, so a wedged start is not reattempted
        every probe."""
        active = ops.service_active()
        if active and not self._enabled and not self.client.available and self.client.start():
            # start() returns with the agent registered; only then can a
            # device that re-pairs on every connect be picked up.
            self.client.call(ops.restore_after_start(self.client), timeout=120.0)
        self._enabled = active
        return active

    def _device_sig(self) -> tuple:
        """RSSI bucketed to the drawn bar count so jitter doesn't republish."""
        return tuple(
            sorted(
                (d["address"], d["name"], d["paired"], d["connected"], None if d["rssi"] is None else d["rssi"] // 10)
                for d in self.devices()
            )
        )

    def shutdown(self) -> None:
        try:
            self.queue.shutdown(join=False)
        except Exception:
            pass
        self.client.stop(join=False)

    # ----- devices -----

    def devices(self) -> list[BtDevice]:
        return self.client.snapshot() if self.client.available else []

    # ----- verbs, called from the queue's worker thread -----

    def set_enabled(self, enabled: bool) -> Optional[str]:
        """Menu on/off owns the radio, not just the daemon. Down: power off
        over D-Bus while bluetoothd still answers, drop the client, stop the
        unit, block the radio — the block runs even when the unit refuses to
        stop. Up: unblock, start, power on."""
        if not enabled:
            return self._disable()
        ops.rfkill_set_blocked(False)
        err = ops.enable_service()
        if err is not None:
            logging.error("Bluetooth enable failed: %s", err)
            return err
        self._enabled = True
        if self.client.start():
            self.client.call(ops.restore_after_start(self.client), timeout=120.0)
        return None

    def _disable(self) -> Optional[str]:
        if self.client.available:
            try:
                self.client.call(ops.power_off(self.client))
            except Exception as e:
                logging.warning("Bluetooth power-off failed: %s", e)
        # Drop the connection before the daemon goes away, so nothing is
        # left holding object paths that stop existing.
        self.client.stop()
        err = ops.disable_service()
        block_err = ops.rfkill_set_blocked(True)
        if block_err is not None:
            logging.warning("Bluetooth rfkill block failed: %s", block_err)
        if err is not None:
            logging.error("Bluetooth disable failed: %s", err)
            return err
        self._enabled = False
        return None

    def start_discovery(self) -> None:
        if self.client.available:
            self.client.call(ops.start_discovery(self.client))

    def stop_discovery(self) -> None:
        if self.client.available:
            self.client.call(ops.stop_discovery(self.client))

    def resolve_path(self, device: BtDevice) -> Optional[str]:
        """A stored path can be stale — bluez purges unpaired LE objects the
        moment discovery stops. Fall back to a fresh address lookup."""
        if self.client.device_props(device["path"]):
            return device["path"]
        return self.client.find_path(device["address"])

    def pair(self, device: BtDevice) -> None:
        path = self.resolve_path(device)
        if path is None:
            raise RuntimeError("the device is no longer in range")
        ops.pair_and_connect(self.client, path)

    def connect(self, device: BtDevice) -> None:
        path = self.resolve_path(device)
        if path is None:
            raise RuntimeError("the device is no longer in range")
        ops.connect(self.client, path)

    def disconnect(self, device: BtDevice) -> None:
        path = self.resolve_path(device)
        if path is not None:
            ops.disconnect(self.client, path)

    def remove(self, device: BtDevice) -> None:
        path = self.resolve_path(device)
        if path is not None:
            ops.remove(self.client, path)

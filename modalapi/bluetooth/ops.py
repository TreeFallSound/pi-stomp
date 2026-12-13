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

"""Stateless bluetooth verbs. Every function here blocks and must run on the
CommandQueue worker thread, never the UI thread."""

import asyncio
import logging
import subprocess
import time
from typing import Optional

from dbus_fast import DBusError, Variant

from .bluez import BluezClient

SERVICE = "bluetooth.service"

_PAIR_TIMEOUT_S = 45.0
_CONNECT_TIMEOUT_S = 30.0
_POLL_INTERVAL_S = 0.25
_BUSY_RETRIES = 16
_BUSY_RETRY_INTERVAL_S = 0.25


def _run(args: list[str], timeout: int = 30, sudo: bool = False) -> tuple[int, str]:
    # pi-Stomp runs as the `pistomp` user; anything that mutates system state
    # needs sudo, as the wifi module's nmcli calls already do.
    cmd = (["sudo", "-n"] if sudo else []) + args
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError) as e:
        return 1, str(e)
    out = (p.stdout or b"").decode("utf-8", "replace") + (p.stderr or b"").decode("utf-8", "replace")
    return p.returncode, out.strip()


# ----- image capability -----


def bluetoothd_is_capable() -> bool:
    """True when bluetoothd will start with -E, which is what registers the
    BLE-MIDI GATT profile. systemd reports the merged unit config even while
    the service is disabled, so this answers from a cold start."""
    rc, out = _run(["systemctl", "show", SERVICE, "-p", "ExecStart", "--value"], timeout=10)
    if rc != 0:
        return False
    return has_experimental_flag(out)


def has_experimental_flag(exec_start: str) -> bool:
    """Scan a systemd ExecStart value for bluetoothd's experimental flag."""
    for token in exec_start.replace(";", " ").split():
        if token == "--experimental":
            return True
        # Short flags may be clustered ("-nE"); long options must not match.
        if token.startswith("-") and not token.startswith("--") and "E" in token[1:]:
            return True
    return False


def service_active() -> bool:
    """Whether the radio is on now. is-enabled is the boot flag: a unit started
    by hand is active while still disabled, and the menu must say on."""
    rc, out = _run(["systemctl", "is-active", SERVICE], timeout=10)
    return rc == 0 and out == "active"


def enable_service() -> Optional[str]:
    rc, out = _run(["systemctl", "enable", "--now", SERVICE], timeout=60, sudo=True)
    return None if rc == 0 else out


def disable_service() -> Optional[str]:
    rc, out = _run(["systemctl", "disable", "--now", SERVICE], timeout=60, sudo=True)
    return None if rc == 0 else out


def rfkill_set_blocked(blocked: bool) -> Optional[str]:
    """Mirror of pistomp-bluetooth's drop-in soft-unblock, both directions, so
    "off" means off even if bluetoothd exited without powering down. Writes
    sysfs because the image ships no rfkill(8); trailing `true` tolerates a
    board with no bluetooth rfkill node."""
    script = 'for f in /sys/class/rfkill/*; do [ "$(cat $f/type)" = bluetooth ] && echo %d > $f/soft; done; true' % (
        1 if blocked else 0
    )
    rc, out = _run(["sh", "-c", script], timeout=10, sudo=True)
    return None if rc == 0 else out


# ----- adapter -----


async def _set_adapter_flag(client: BluezClient, name: str, value: bool = True) -> None:
    """A freshly restarted bluetoothd answers Busy until the adapter finishes
    initialising. That resolves on its own, so retry a bounded number of times
    rather than putting a dialog in front of the user."""
    for attempt in range(_BUSY_RETRIES + 1):
        try:
            await client.set_adapter_property(name, Variant("b", value))
            return
        except DBusError as e:
            if "Busy" not in str(e) or attempt == _BUSY_RETRIES:
                raise
            await asyncio.sleep(_BUSY_RETRY_INTERVAL_S)


async def power_on(client: BluezClient) -> None:
    await _set_adapter_flag(client, "Powered")
    # Pairable persists in the adapter's settings and is only opened while the
    # nearby list is on screen, so clear whatever a previous session left.
    await _set_adapter_flag(client, "Pairable", False)


async def power_off(client: BluezClient) -> None:
    """Take the radio down. Must run while bluetoothd is still alive: the
    adapter's D-Bus object disappears with the daemon. Discoverable and
    Pairable go first so nothing can pair in the gap; neither is fatal."""
    for name in ("Discoverable", "Pairable"):
        try:
            await _set_adapter_flag(client, name, False)
        except DBusError as e:
            logging.warning("Bluetooth: clearing %s failed: %s", name, e)
    await _set_adapter_flag(client, "Powered", False)


async def _clear_pairable(client: BluezClient) -> None:
    try:
        await _set_adapter_flag(client, "Pairable", False)
    except DBusError as e:
        logging.warning("Bluetooth: clearing Pairable failed: %s", e)


async def _wait_for_flag_async(client: BluezClient, path: str, flag: str, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        props = client.device_props(path)
        if not props:
            return False
        if props.get(flag):
            return True
        await asyncio.sleep(_POLL_INTERVAL_S)
    return False


async def reconnect_trusted(client: BluezClient) -> None:
    """BlueZ powers the adapter and auto-connects trusted devices as soon as
    the daemon starts, which at boot is before this process has registered an
    agent. A device that re-pairs on every connect (EV-1-WL) is then refused
    and stays idle. Retry now that the agent exists."""
    for device in client.snapshot():
        if device["connected"] or not (device["trusted"] or device["paired"]):
            continue
        name = device["name"] or device["address"]
        try:
            await client.device_call(device["path"], "Connect")
        except DBusError as e:
            if "InProgress" not in str(e):
                logging.warning("Bluetooth: reconnect %s failed: %s", name, e)
                continue
            if not await _wait_for_flag_async(client, device["path"], "Connected", _CONNECT_TIMEOUT_S):
                logging.warning("Bluetooth: reconnect %s did not complete", name)


async def restore_after_start(client: BluezClient) -> None:
    """Re-assert the app's adapter policy and pick up devices BlueZ tried to
    connect before the agent was available."""
    await power_on(client)
    await reconnect_trusted(client)


async def start_discovery(client: BluezClient) -> None:
    # Pairable is the nearby list's, not the radio's: it opens for the length
    # of a scan and closes with it.
    await _set_adapter_flag(client, "Pairable")
    if client.discovering:
        return
    try:
        await client.adapter_call(
            "SetDiscoveryFilter",
            "a{sv}",
            [{"Transport": Variant("s", "auto"), "DuplicateData": Variant("b", False)}],
        )
        try:
            await client.adapter_call("StartDiscovery")
        except DBusError as e:
            if "InProgress" not in str(e):
                raise
    except DBusError:
        await _clear_pairable(client)
        raise


async def stop_discovery(client: BluezClient) -> None:
    # Before the scan, so a discovery that refuses to stop cannot leave the
    # adapter accepting pairings behind a closed menu.
    await _clear_pairable(client)
    if not client.discovering:
        return
    try:
        await client.adapter_call("StopDiscovery")
    except DBusError as e:
        logging.debug("StopDiscovery: %s", e)


# ----- devices -----


def _wait_for_flag(client: BluezClient, path: str, flag: str, timeout: float) -> bool:
    """Poll the signal-fed device dict until `flag` goes true. Used to ride out
    org.bluez.Error.InProgress, which means an attempt is already running."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        props = client.device_props(path)
        if not props:
            return False  # bluez purged the object — the device went away
        if props.get(flag):
            return True
        time.sleep(_POLL_INTERVAL_S)
    return False


def _wait_for_any_flag(client: BluezClient, path: str, flags: tuple[str, ...], timeout: float) -> bool:
    """As _wait_for_flag, for a list of flags; a non-bonding device reports
    Connected instead of Paired."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        props = client.device_props(path)
        if not props:
            return False
        if any(props.get(flag) for flag in flags):
            return True
        time.sleep(_POLL_INTERVAL_S)
    return False


async def _pair(client: BluezClient, path: str) -> None:
    await client.device_call(path, "Pair")


async def _cancel_pairing(task: "asyncio.Task[None]") -> None:
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


async def _pair_until_connected(client: BluezClient, path: str) -> None:
    """Pair, but stop waiting the moment the link is up.

    A non-bonding device (EV-1-WL) produces no Paired flag, and Pair() against
    a link that is already connected never completes. The connection is the
    outcome the user is watching for, so treat it as the end of pairing."""
    task = asyncio.ensure_future(_pair(client, path))
    deadline = time.monotonic() + _PAIR_TIMEOUT_S
    try:
        while not task.done():
            props = client.device_props(path)
            if props.get("Paired") or props.get("Connected"):
                await _cancel_pairing(task)
                return
            if time.monotonic() >= deadline:
                await _cancel_pairing(task)
                raise TimeoutError()
            await asyncio.sleep(_POLL_INTERVAL_S)
        task.result()
    finally:
        if not task.done():
            task.cancel()


def pair_and_connect(client: BluezClient, path: str) -> None:
    """Pair (only an unknown device), trust, then connect.

    Trusting first makes bluez auto-connect the moment the device is seen, and
    that in-flight attempt makes our own Pair() return InProgress. Only a
    fresh, untrusted device pairs reliably; a known one is connected directly,
    because Pair() on a non-bonding device never completes."""
    props = client.device_props(path)
    if not props:
        raise RuntimeError("the device is no longer in range")

    # A known device needs no pairing: Trusted is the store that makes it
    # known, and pairing a connected non-bonding device (EV-1-WL) never
    # completes. The user may also have started the pedal's pairing mode
    # after tapping, so it can connect while Pair() is in flight.
    if not (props.get("Paired") or props.get("Trusted") or props.get("Connected")):
        try:
            client.call(_pair_until_connected(client, path), timeout=_PAIR_TIMEOUT_S)
        except (DBusError, TimeoutError) as e:
            # Pair() lost a race with the link: InProgress, or the timeout of
            # a device that refuses bonding. A live link is the outcome the
            # user is watching for, whatever Pair() reports.
            now = client.device_props(path)
            if now.get("Connected") or now.get("Paired"):
                pass
            elif isinstance(e, DBusError) and "AlreadyExists" in str(e):
                pass
            elif isinstance(e, DBusError) and "InProgress" in str(e):
                if not _wait_for_any_flag(client, path, ("Paired", "Connected"), _PAIR_TIMEOUT_S):
                    raise
            else:
                raise

    # Trust is what lets bluez auto-accept this device's future reconnections;
    # ReconnectUUIDs doesn't cover MIDI. It is also all bluez keeps of a device
    # that refuses bonding, so a failure here must not read as a paired device.
    if not client.device_props(path).get("Trusted"):
        client.call(client.set_device_property(path, "Trusted", Variant("b", True)))

    connect(client, path)


def connect(client: BluezClient, path: str) -> None:
    if client.device_props(path).get("Connected"):
        return
    try:
        client.call(client.device_call(path, "Connect"), timeout=_CONNECT_TIMEOUT_S)
    except DBusError as e:
        if "InProgress" not in str(e):
            raise
        if not _wait_for_flag(client, path, "Connected", _CONNECT_TIMEOUT_S):
            raise


def disconnect(client: BluezClient, path: str) -> None:
    client.call(client.device_call(path, "Disconnect"), timeout=_CONNECT_TIMEOUT_S)


def remove(client: BluezClient, path: str) -> None:
    try:
        client.call(client.adapter_call("RemoveDevice", "o", [path]))
    except DBusError as e:
        if "DoesNotExist" not in str(e):
            raise

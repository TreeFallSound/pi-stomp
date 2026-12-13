"""Bluetooth ops/manager tests. The filter-predicate cases are pure functions
with no fixture — they encode what a live scan actually returned on a Pi 5."""

import asyncio
import time
from typing import Optional, cast
from unittest.mock import MagicMock, patch

import pytest
from dbus_fast import DBusError

from modalapi.bluetooth import BtDevice, DeviceKind, device_kind, is_interesting, parse_bluez_error
from modalapi.bluetooth import bluez
from modalapi.bluetooth import manager as manager_mod
from modalapi.bluetooth import ops
from modalapi.bluetooth.manager import BluetoothManager, has_adapter

MIDI_UUID = "03B80E5A-EDE8-4B33-A751-6CE34EC4C700"
HOG_UUID = "00001812-0000-1000-8000-00805f9b34fb"


# ----- filter predicate -----


def test_midi_device_is_midi():
    props = {"Name": "EV-1-WL", "UUIDs": [MIDI_UUID]}
    assert is_interesting(props)
    assert device_kind(props) is DeviceKind.MIDI


def test_hid_over_gatt_is_input():
    props = {"Name": "R400 Presenter", "UUIDs": [HOG_UUID]}
    assert is_interesting(props)
    assert device_kind(props) is DeviceKind.INPUT


def test_nameless_beacon_is_filtered_out():
    """BlueZ fills Alias with a MAC-derived string, so Alias is always truthy.
    Testing Name is the only thing that keeps beacons out of the list."""
    assert not is_interesting({"Alias": "D4-06-0F-EE-16-83", "RSSI": -80})


def test_named_but_uninteresting_is_filtered_out():
    assert not is_interesting({"Name": "Fitbit Charge", "UUIDs": ["0000180d-0000-1000-8000-00805f9b34fb"]})


def test_paired_device_always_shows_even_without_a_name():
    assert is_interesting({"Paired": True, "Alias": "AA-BB-CC-DD-EE-FF"})


def test_peripheral_major_class_is_input():
    assert device_kind({"Name": "Keyboard", "Class": 0x000540}) is DeviceKind.INPUT


def test_appearance_hid_range_is_input():
    assert device_kind({"Name": "Mouse", "Appearance": 0x03C2}) is DeviceKind.INPUT


def test_midi_wins_over_hid_when_a_device_advertises_both():
    assert device_kind({"Name": "Both", "UUIDs": [MIDI_UUID, HOG_UUID]}) is DeviceKind.MIDI


# ----- error mapping -----


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("org.bluez.Error.AuthenticationFailed: x", "pairing failed"),
        (
            "org.bluez.Error.ConnectionAttemptFailed: br-connection-page-timeout",
            "couldn't connect — is it still in pairing mode?",
        ),
        ("org.bluez.Error.NotAvailable: no", "the device is no longer in range"),
        ("something InProgress happened", "already connecting"),
    ],
)
def test_parse_bluez_error(raw, expected):
    assert parse_bluez_error(Exception(raw)) == expected


# ----- capability probe -----


@pytest.mark.parametrize(
    "exec_start,capable",
    [
        ("{ path=/usr/libexec/bluetooth/bluetoothd ; argv[]=/usr/libexec/bluetooth/bluetoothd -E ; }", True),
        ("{ path=/usr/libexec/bluetooth/bluetoothd ; argv[]=/usr/libexec/bluetooth/bluetoothd ; }", False),
        ("argv[]=/usr/libexec/bluetooth/bluetoothd --experimental", True),
        ("argv[]=/usr/libexec/bluetooth/bluetoothd -nE", True),
        # A long option that merely contains E must not read as the short flag.
        ("argv[]=/usr/libexec/bluetooth/bluetoothd --nodetach --EXPERIMENTAL-NOPE", False),
    ],
)
def test_has_experimental_flag(exec_start, capable):
    assert ops.has_experimental_flag(exec_start) is capable


@pytest.mark.parametrize(
    "exec_start,excluded",
    [
        ("argv[]=/usr/libexec/bluetooth/bluetoothd -E -P policy", True),
        ("argv[]=/usr/libexec/bluetooth/bluetoothd -E -Ppolicy", True),
        ("argv[]=/usr/libexec/bluetooth/bluetoothd -E -P foo,policy", True),
        ("argv[]=/usr/libexec/bluetooth/bluetoothd -E --noplugin=policy", True),
        ("argv[]=/usr/libexec/bluetooth/bluetoothd -E --noplugin policy", True),
        ("argv[]=/usr/libexec/bluetooth/bluetoothd -E", False),
        ("argv[]=/usr/libexec/bluetooth/bluetoothd -E -P alias", False),
        ("argv[]=/usr/libexec/bluetooth/bluetoothd -E -P", False),
    ],
)
def test_has_no_policy_flag(exec_start, excluded):
    assert ops.has_no_policy_flag(exec_start) is excluded


def test_bluetoothd_is_capable_requires_both_flags():
    """-E alone is the old image: the daemon powers the radio before our agent
    exists, which is the boot race. The menu must not offer Bluetooth then."""
    with patch.object(ops, "_run", return_value=(0, "argv[]=bluetoothd -E")):
        assert ops.bluetoothd_is_capable() is False
    with patch.object(ops, "_run", return_value=(0, "argv[]=bluetoothd -E -P policy")):
        assert ops.bluetoothd_is_capable() is True


def test_bluetoothd_is_capable_false_when_systemctl_fails():
    with patch.object(ops, "_run", return_value=(1, "not found")):
        assert ops.bluetoothd_is_capable() is False


# ----- adapter presence -----


def test_has_adapter_true_when_hci_node_exists(tmp_path):
    (tmp_path / "hci0").mkdir()
    assert has_adapter(str(tmp_path)) is True


def test_has_adapter_false_when_no_hci_node_is_registered(tmp_path):
    """An empty sysfs dir — a board whose controller never attached. Not the
    Pi 3/4 case: they give Bluetooth the mini UART and do register hci0."""
    assert has_adapter(str(tmp_path)) is False


def test_has_adapter_false_when_directory_is_absent():
    assert has_adapter("/nonexistent/sysfs/path") is False

# ----- bluetoothd restart -----


def test_bluetoothd_losing_the_bus_name_clears_the_device_table():
    client = _client_with_ghost()
    client._on_signal(_msg("org.freedesktop.DBus", "NameOwnerChanged", ["org.bluez", ":1.5", ""], path="/org/freedesktop/DBus"))
    assert not client.available
    assert client.snapshot() == []


def test_bluetoothd_reappearing_reregisters_the_agent():
    """A restarted bluetoothd has no agent; a device that re-pairs on every
    connect (EV-1-WL) is refused until we register again."""
    client = bluez.BluezClient()
    calls = []

    async def fake_attach():
        calls.append("attach")

    client._attach = fake_attach

    async def run():
        client._on_signal(_msg("org.freedesktop.DBus", "NameOwnerChanged", ["org.bluez", "", ":1.9"], path="/org/freedesktop/DBus"))
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    asyncio.run(run())
    assert calls == ["attach"]


def test_bluetoothd_reappearing_restores_power_and_closes_pairing():
    """bluetoothd comes back Powered and Pairable; the app's policy has to be
    re-asserted or the pairing window reopens behind a closed menu."""
    calls = []

    async def fake_attach():
        calls.append("attach")

    async def restore(client):
        calls.append("power_on")

    client = bluez.BluezClient(on_reattach=restore)
    client._attach = fake_attach

    async def run():
        client._on_signal(_msg("org.freedesktop.DBus", "NameOwnerChanged", ["org.bluez", "", ":1.9"], path="/org/freedesktop/DBus"))
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    asyncio.run(run())
    assert calls == ["attach", "power_on"]


def test_failed_reattach_does_not_assert_adapter_policy():
    calls = []

    async def fail_attach():
        raise RuntimeError("no adapter")

    async def restore(client):
        calls.append("power_on")

    client = bluez.BluezClient(on_reattach=restore)
    client._attach = fail_attach

    async def run():
        client._on_signal(_msg("org.freedesktop.DBus", "NameOwnerChanged", ["org.bluez", "", ":1.9"], path="/org/freedesktop/DBus"))
        await asyncio.sleep(0)
        await asyncio.sleep(0)

    asyncio.run(run())
    assert calls == []


# ----- ghost eviction: stale unpaired devices must vanish -----


def _msg(interface, member, body, path=""):
    """A bare dbus_fast Message shaped like a bluez signal."""
    from dbus_fast import Message, MessageType

    return Message(
        message_type=MessageType.SIGNAL,
        interface=interface,
        member=member,
        path=path,
        body=body,
    )


def _client_with_ghost():
    """A BluezClient whose adapter is up and whose device table holds one
    unpaired device. The device object stays in the table — that's what
    bluez does mid-discovery after the device has gone dark — but the
    snapshot must stop listing it once it is stale."""
    client = bluez.BluezClient()
    with client._lock:
        client._adapter_path = "/org/bluez/hci0"
        client._devices["/org/bluez/hci0/dev_X"] = {
            "Address": "AA:BB:CC:DD:EE:FF",
            "Name": "Ghost Pedal",
            "UUIDs": [MIDI_UUID],
            "Paired": False,
            "Connected": False,
        }
    return client


def test_stale_unpaired_device_is_withheld_from_snapshot():
    client = _client_with_ghost()
    client._seen["/org/bluez/hci0/dev_X"] = time.monotonic() - bluez._STALE_AFTER_S - 1
    assert client.snapshot() == []


def test_fresh_unpaired_device_stays_in_snapshot():
    client = _client_with_ghost()
    client._seen["/org/bluez/hci0/dev_X"] = time.monotonic()
    assert [d["name"] for d in client.snapshot()] == ["Ghost Pedal"]


def test_paired_device_never_goes_stale():
    """A bonded device idle with discovery off doesn't advertise either —
    staleness must not mark it absent and cost the user their connect row."""
    client = _client_with_ghost()
    with client._lock:
        client._devices["/org/bluez/hci0/dev_X"]["Paired"] = True
    client._seen["/org/bluez/hci0/dev_X"] = time.monotonic() - bluez._STALE_AFTER_S * 10
    assert [d["name"] for d in client.snapshot()] == ["Ghost Pedal"]


def test_trusted_device_never_goes_stale_and_loses_its_signal():
    """The EV-1-WL refuses bonding, so Trusted is all bluez keeps of it. It
    must stay listed while dark, but a stale RSSI must not read as in range."""
    client = _client_with_ghost()
    with client._lock:
        client._devices["/org/bluez/hci0/dev_X"]["Trusted"] = True
        client._devices["/org/bluez/hci0/dev_X"]["RSSI"] = -50
    client._seen["/org/bluez/hci0/dev_X"] = time.monotonic() - bluez._STALE_AFTER_S * 10
    [device] = client.snapshot()
    assert device["trusted"] and device["rssi"] is None


def test_trusted_device_is_interesting_without_a_name():
    assert is_interesting({"Trusted": True, "Alias": "AA-BB-CC-DD-EE-FF"})


def test_connected_device_never_goes_stale():
    client = _client_with_ghost()
    with client._lock:
        client._devices["/org/bluez/hci0/dev_X"]["Connected"] = True
    client._seen["/org/bluez/hci0/dev_X"] = time.monotonic() - bluez._STALE_AFTER_S * 10
    assert [d["name"] for d in client.snapshot()] == ["Ghost Pedal"]


def test_rssi_change_refreshes_the_heartbeat():
    """PropertiesChanged carrying RSSI is the advertisement heartbeat; the
    same signal without RSSI (e.g. a ServicesResolved flip) must not."""
    client = _client_with_ghost()
    path = "/org/bluez/hci0/dev_X"
    old = time.monotonic() - bluez._STALE_AFTER_S - 1
    client._seen[path] = old
    client._on_signal(_msg("org.freedesktop.DBus.Properties", "PropertiesChanged", ["org.bluez.Device1", {"RSSI": -50}], path=path))
    assert client._seen[path] > old
    assert [d["name"] for d in client.snapshot()] == ["Ghost Pedal"]


def test_non_rssi_change_does_not_refresh_the_heartbeat():
    client = _client_with_ghost()
    path = "/org/bluez/hci0/dev_X"
    client._seen[path] = time.monotonic() - bluez._STALE_AFTER_S - 1
    client._on_signal(
        _msg("org.freedesktop.DBus.Properties", "PropertiesChanged", ["org.bluez.Device1", {"ServicesResolved": True}], path=path)
    )
    assert client.snapshot() == []


def test_interfaces_added_marks_device_fresh():
    client = _client_with_ghost()
    client._seen["/org/bluez/hci0/dev_X"] = time.monotonic() - bluez._STALE_AFTER_S - 1
    client._on_signal(
        _msg(
            "org.freedesktop.DBus.ObjectManager",
            "InterfacesAdded",
            ["/org/bluez/hci0/dev_X", {"org.bluez.Device1": {"Name": "Ghost Pedal", "UUIDs": [MIDI_UUID]}}],
            path="/org/bluez/hci0",
        )
    )
    assert [d["name"] for d in client.snapshot()] == ["Ghost Pedal"]


def test_interfaces_removed_clears_the_heartbeat():
    client = _client_with_ghost()
    path = "/org/bluez/hci0/dev_X"
    client._seen[path] = time.monotonic()
    client._on_signal(
        _msg("org.freedesktop.DBus.ObjectManager", "InterfacesRemoved", [path, ["org.bluez.Device1"]], path="/org/bluez/hci0")
    )
    assert client.snapshot() == []
    assert path not in client._seen


@pytest.fixture
def manager():
    """A BluetoothManager with the startup probe stubbed out — no D-Bus, no
    systemctl, no threads reaching the network."""
    with patch.object(manager_mod.BluetoothManager, "_startup", lambda self: None):
        mgr = BluetoothManager()
    yield mgr
    mgr.shutdown()


def test_hidden_poll_drains_callbacks_but_publishes_nothing(manager):
    seen = []
    manager.on_status_change = seen.append
    drained = []
    manager.queue.poll = lambda: drained.append(True)
    manager.poll(visible=False)
    assert drained and seen == []
    manager.poll(visible=True)
    assert len(seen) == 1


def test_pair_fails_when_the_device_cannot_be_trusted():
    """Without Trusted a non-bonding device vanishes on disconnect, so the
    pair must report the failure instead of connecting anyway."""
    client = MagicMock()
    client.device_props.return_value = {"Paired": True}

    def call(coro, timeout=None):
        raise DBusError("org.bluez.Error.Failed", "nope")

    client.call.side_effect = call
    with pytest.raises(DBusError):
        ops.pair_and_connect(client, "/org/bluez/hci0/dev_X")
    client.device_call.assert_not_called()


class _PairClient:
    """Just enough of BluezClient for pair_and_connect, without a bus."""

    def __init__(self, props, connects_during_pair=False, pair_error=None):
        self.props = dict(props)
        self.connects_during_pair = connects_during_pair
        self.pair_error = pair_error
        self.paired = False
        self.trusted = 0
        self.device_calls: list[str] = []

    def device_props(self, path):
        return dict(self.props)

    async def set_device_property(self, path, name, value):
        self.trusted += 1
        self.props["Trusted"] = True

    async def device_call(self, path, member):
        self.device_calls.append(member)

    def call(self, coro, timeout=None):
        name = coro.cr_code.co_name
        coro.close()
        if name == "_pair_until_connected":
            self.paired = True
            if self.connects_during_pair:
                self.props["Connected"] = True
            raise self.pair_error or TimeoutError()
        if name == "set_device_property":
            self.trusted += 1
            self.props["Trusted"] = True
            return None
        if name == "device_call":
            self.device_calls.append("Connect")
            self.props["Connected"] = True
            return None
        raise AssertionError("unexpected call to %s" % name)


def test_pairing_a_connected_device_never_issues_pair():
    """The pedal can go solid blue while Pair() is in flight (the user starts
    its pairing mode after tapping). Pair() then waits for a bond that never
    comes; a live link is already the outcome the user wanted."""
    client = _PairClient({"Connected": True, "Paired": False, "Trusted": False})
    ops.pair_and_connect(cast(bluez.BluezClient, client), "/org/bluez/hci0/dev_X")
    assert client.paired is False
    assert client.trusted == 1
    assert client.device_calls == []


def test_pair_timeout_is_success_when_the_link_came_up():
    client = _PairClient({"Connected": False, "Paired": False, "Trusted": False}, connects_during_pair=True)
    ops.pair_and_connect(cast(bluez.BluezClient, client), "/org/bluez/hci0/dev_X")
    assert client.paired is True
    assert client.props["Trusted"] is True
    assert client.device_calls == []


def test_pair_timeout_still_fails_when_the_link_did_not_come_up():
    client = _PairClient({"Connected": False, "Paired": False, "Trusted": False})
    with pytest.raises(TimeoutError):
        ops.pair_and_connect(cast(bluez.BluezClient, client), "/org/bluez/hci0/dev_X")
    assert client.props["Trusted"] is False


def test_pair_error_is_success_when_the_link_came_up():
    """The pedal can go solid blue in the instant between Pair() failing and
    the next status read; the failure must not surface as an error dialog."""
    client = _PairClient(
        {"Connected": False, "Paired": False, "Trusted": False},
        connects_during_pair=True,
        pair_error=DBusError("org.bluez.Error.AuthenticationFailed", "no"),
    )
    ops.pair_and_connect(cast(bluez.BluezClient, client), "/org/bluez/hci0/dev_X")
    assert client.props["Trusted"] is True
    assert client.device_calls == []


def test_pair_error_without_a_link_still_raises():
    client = _PairClient(
        {"Connected": False, "Paired": False, "Trusted": False},
        pair_error=DBusError("org.bluez.Error.AuthenticationFailed", "no"),
    )
    with pytest.raises(DBusError):
        ops.pair_and_connect(cast(bluez.BluezClient, client), "/org/bluez/hci0/dev_X")
    assert client.trusted == 0


def test_unsupported_manager_reports_no_devices(manager):
    """No adapter → the menu row never appears at all."""
    manager._has_adapter = False
    assert manager.supported is False
    assert manager.devices() == []


# ----- the menu follows the running unit, not the boot flag -----


@pytest.mark.parametrize(
    "rc,out,active",
    [
        (0, "active", True),
        (3, "inactive", False),
        (0, "activating", False),
        (0, "failed", False),
    ],
)
def test_service_active_reads_the_running_unit(rc, out, active):
    with patch.object(ops, "_run", return_value=(rc, out)):
        assert ops.service_active() is active


def test_status_reconciles_with_a_unit_started_outside_the_menu(manager):
    """is-enabled is the boot flag: a unit started by hand is active while
    still disabled. The menu used to report that as off."""
    manager._enabled = False
    manager.client = MagicMock()
    manager.client.available = False
    manager.client.start.return_value = True
    manager.client.call.side_effect = lambda coro, timeout=None: coro.close()
    with (
        patch.object(ops, "service_active", return_value=True),
        patch.object(ops, "restore_after_start", lambda c: _named_coro("restore")),
    ):
        assert manager.sync_service_state() is True
    manager.client.start.assert_called_once()
    manager.client.call.assert_called_once()
    assert manager.status()["enabled"] is True


def test_status_is_published_while_the_unit_is_off(manager):
    manager._enabled = True
    with (
        patch.object(ops, "service_active", return_value=False),
    ):
        assert manager.sync_service_state() is False
    assert manager.status()["enabled"] is False


def test_visible_poll_queues_a_state_probe(manager):
    submitted: list = []
    manager.queue.submit_scan = lambda cmd, on_done: submitted.append((cmd, on_done)) or True
    manager._last_state_probe = 0.0
    with patch.object(manager, "status", return_value={}), patch.object(manager, "_device_sig", return_value=()):
        manager.poll(visible=True)
    assert [type(cmd).__name__ for cmd, _ in submitted] == ["RefreshStateCmd"]


def test_state_probe_is_paced(manager):
    submitted: list = []
    manager.queue.submit_scan = lambda cmd, on_done: submitted.append((cmd, on_done)) or True
    manager._last_state_probe = 0.0
    manager._probe_service_state()
    manager._probe_service_state()
    assert len(submitted) == 1


# ----- reconnect after boot -----


class _ReconnectClient:
    """snapshot()/device_call() only: enough for reconnect_trusted."""

    def __init__(self, devices, error: Optional[Exception] = None, connect_on_attempt: Optional[int] = None):
        self.devices = devices
        self.error = error
        self.connect_on_attempt = connect_on_attempt
        self.calls: list[str] = []

    def snapshot(self):
        return self.devices

    async def device_call(self, path, member):
        self.calls.append(path)
        if self.connect_on_attempt is not None and len(self.calls) < self.connect_on_attempt:
            raise TimeoutError()
        if self.error is not None:
            raise self.error
        for d in self.devices:
            d["connected"] = True


def _bt(path, name="EV-1-WL", trusted=True, paired=False, connected=False):
    return BtDevice(path=path, address="D7:37:38:76:DB:CC", name=name, kind=DeviceKind.MIDI,
                    paired=paired, connected=connected, trusted=trusted, rssi=None)


def test_reconnect_trusted_connects_idle_known_devices():
    """BlueZ's own auto-connect is not dependable; once the agent exists the
    device has to be asked or it sits idle."""
    dev = _bt("/org/bluez/hci0/dev_X")
    client = _ReconnectClient([dev])
    asyncio.run(ops.reconnect_trusted(cast(bluez.BluezClient, client)))
    assert client.calls == ["/org/bluez/hci0/dev_X"]
    assert dev["connected"] is True


def test_reconnect_trusted_retries_once_after_a_timeout():
    """The pedal can be a beat behind the boot: the first attempt times out,
    the second finds it advertising."""
    dev = _bt("/a")
    client = _ReconnectClient([dev], connect_on_attempt=2)
    with patch.object(ops, "_RECONNECT_RETRY_S", 0.0):
        asyncio.run(ops.reconnect_trusted(cast(bluez.BluezClient, client)))
    assert client.calls == ["/a", "/a"]
    assert dev["connected"] is True


def test_reconnect_trusted_stops_after_two_timeouts(caplog):
    dev = _bt("/a")
    client = _ReconnectClient([dev], connect_on_attempt=99)
    with (
        patch.object(ops, "_RECONNECT_RETRY_S", 0.0),
        caplog.at_level("INFO"),
    ):
        asyncio.run(ops.reconnect_trusted(cast(bluez.BluezClient, client)))
    assert client.calls == ["/a", "/a"]
    assert "press its button" in caplog.text


def test_reconnect_trusted_skips_connected_and_unknown_devices():
    connected = _bt("/a", connected=True)
    unknown = _bt("/b", trusted=False)
    client = _ReconnectClient([connected, unknown])
    asyncio.run(ops.reconnect_trusted(cast(bluez.BluezClient, client)))
    assert client.calls == []


def test_reconnect_trusted_logs_a_failed_connect(caplog):
    client = _ReconnectClient([_bt("/a")], error=DBusError("org.bluez.Error.Failed", "nope"))
    with (
        patch.object(ops, "_RECONNECT_RETRY_S", 0.0),
        caplog.at_level("WARNING"),
    ):
        asyncio.run(ops.reconnect_trusted(cast(bluez.BluezClient, client)))
    assert "reconnect failed" in caplog.text


def test_restore_after_start_restores_policy_then_reconnects():
    order: list[str] = []
    client = MagicMock()

    async def power_on(c):
        order.append("power_on")

    async def reconnect(c):
        order.append("reconnect")

    with (
        patch.object(ops, "power_on", power_on),
        patch.object(ops, "reconnect_trusted", reconnect),
    ):
        asyncio.run(ops.restore_after_start(cast(bluez.BluezClient, client)))
    assert order == ["power_on", "reconnect"]


# ----- Busy retry -----


class _FlakyAdapter:
    """Answers Busy for the first `busy_times` calls, as a bluetoothd that is
    still initialising does."""

    def __init__(self, busy_times: int, error: str = "org.bluez.Error.Busy"):
        self.busy_times = busy_times
        self.calls = 0
        self.error = error

    async def set_adapter_property(self, name, value):
        self.calls += 1
        if self.calls <= self.busy_times:
            raise DBusError(self.error, self.error)


def _run_set_flag(adapter):
    with patch.object(ops.asyncio, "sleep", new=_no_sleep):
        return asyncio.run(ops._set_adapter_flag(adapter, "Powered"))


async def _no_sleep(_seconds):
    return None


def test_busy_is_retried_until_it_succeeds():
    adapter = _FlakyAdapter(busy_times=3)
    _run_set_flag(adapter)
    assert adapter.calls == 4


def test_busy_gives_up_after_the_retry_cap():
    adapter = _FlakyAdapter(busy_times=ops._BUSY_RETRIES + 1)
    with pytest.raises(DBusError):
        _run_set_flag(adapter)
    assert adapter.calls == ops._BUSY_RETRIES + 1


def test_non_busy_errors_are_not_retried():
    adapter = _FlakyAdapter(busy_times=1, error="org.bluez.Error.NotReady")
    with pytest.raises(DBusError):
        _run_set_flag(adapter)
    assert adapter.calls == 1


class _FlagClient:
    """Records adapter flag writes and discovery verbs, without a bus."""

    def __init__(self, discovering: bool = False, start_error: str = ""):
        self.flags: list[tuple[str, bool]] = []
        self.calls: list[str] = []
        self._discovering = discovering
        self.start_error = start_error

    async def set_adapter_property(self, name, value):
        self.flags.append((name, value.value))

    async def adapter_call(self, member, signature="", body=None):
        self.calls.append(member)
        if member == "StartDiscovery" and self.start_error:
            raise DBusError(self.start_error, self.start_error)

    @property
    def discovering(self) -> bool:
        return self._discovering


def test_power_on_leaves_the_adapter_unpairable():
    """Pairable persists in the adapter's settings, so power-up must clear it
    rather than inherit a pairing window a previous session left open."""
    client = _FlagClient()
    asyncio.run(ops.power_on(cast(bluez.BluezClient, client)))
    assert client.flags == [("Powered", True), ("Pairable", False)]


def test_nearby_scan_opens_the_pairing_window():
    client = _FlagClient()
    asyncio.run(ops.start_discovery(cast(bluez.BluezClient, client)))
    assert client.flags == [("Pairable", True)]
    assert client.calls == ["SetDiscoveryFilter", "StartDiscovery"]


def test_stop_discovery_closes_the_pairing_window_when_already_stopped():
    """The scan can end on bluez's side; the pairing window must close anyway."""
    client = _FlagClient(discovering=False)
    asyncio.run(ops.stop_discovery(cast(bluez.BluezClient, client)))
    assert client.flags == [("Pairable", False)]
    assert client.calls == []


def test_failed_scan_closes_the_pairing_window():
    client = _FlagClient(start_error="org.bluez.Error.NotReady")
    with pytest.raises(DBusError):
        asyncio.run(ops.start_discovery(cast(bluez.BluezClient, client)))
    assert client.flags == [("Pairable", True), ("Pairable", False)]


# ----- enable/disable owns the radio, not just the daemon -----


class _FakeClient:
    """Records the order of everything set_enabled does to the adapter."""

    def __init__(self, log, available=True):
        self._log = log
        self.available = available
        self.powered = True

    def call(self, coro, timeout=None):
        # Log the verb the manager handed us, so on/off cases read differently.
        name = getattr(coro, "__name__", "adapter_call")
        coro.close()  # never awaited in this fake
        self._log.append(name)

    def stop(self, join=True):
        self._log.append("client.stop")

    def start(self, on_change=None):
        self._log.append("client.start")
        return True


def _disable_with_fakes(manager, client_available=True):
    log = []
    manager.client = _FakeClient(log, available=client_available)
    with (
        patch.object(ops, "power_off", lambda c: _named_coro("power_off")),
        patch.object(ops, "disable_service", lambda: log.append("disable_service")),
        patch.object(ops, "rfkill_set_blocked", lambda b: log.append("rfkill_block" if b else "rfkill_unblock")),
    ):
        assert manager.set_enabled(False) is None
    return log


def _named_coro(name):
    """A throwaway coroutine whose __name__ the fake client logs."""

    async def _c():
        return None

    _c.__name__ = name
    return _c()


def test_disable_powers_the_radio_off_before_the_daemon_goes_away(manager):
    """The adapter's D-Bus object disappears with bluetoothd, so a power-off
    issued after stop/disable silently does nothing and the radio stays up."""
    log = _disable_with_fakes(manager)
    assert log == ["power_off", "client.stop", "disable_service", "rfkill_block"]


def test_disable_still_blocks_the_radio_when_dbus_is_unavailable(manager):
    """No bluez connection means no D-Bus power-off; the rfkill block is the
    guarantee."""
    log = _disable_with_fakes(manager, client_available=False)
    assert log == ["client.stop", "disable_service", "rfkill_block"]


def test_disable_still_blocks_the_radio_when_the_unit_fails(manager):
    """Off must mean off: a unit that will not stop is reported, and the radio
    is blocked regardless. The menu keeps reading enabled, as the unit is."""
    log = []
    manager.client = _FakeClient(log)
    manager._enabled = True
    with (
        patch.object(ops, "power_off", lambda c: _named_coro("power_off")),
        patch.object(ops, "disable_service", lambda: "Failed to disable unit"),
        patch.object(ops, "rfkill_set_blocked", lambda b: log.append("rfkill_block" if b else "rfkill_unblock")),
    ):
        assert manager.set_enabled(False) == "Failed to disable unit"
    assert log[-1] == "rfkill_block"
    assert manager._enabled is True


def test_enable_unblocks_the_radio_before_starting_the_unit(manager):
    """The adapter boots soft-blocked; starting bluetoothd against a blocked
    radio leaves it off-blocked."""
    log = []
    manager.client = _FakeClient(log)
    with (
        patch.object(ops, "restore_after_start", lambda c: _named_coro("restore")),
        patch.object(ops, "enable_service", lambda: log.append("enable_service")),
        patch.object(ops, "rfkill_set_blocked", lambda b: log.append("rfkill_block" if b else "rfkill_unblock")),
    ):
        assert manager.set_enabled(True) is None
    assert log == ["rfkill_unblock", "enable_service", "client.start", "restore"]
    assert "rfkill_block" not in log

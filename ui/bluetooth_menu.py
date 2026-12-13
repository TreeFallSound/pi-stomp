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

from typing import TYPE_CHECKING, Optional, Protocol, TypedDict, cast

from modalapi.bluetooth import (
    BluetoothManager,
    BtDevice,
    BtStatus,
    ConnectCmd,
    DeviceKind,
    DisconnectCmd,
    ForgetCmd,
    PairCmd,
    PowerCmd,
    StartDiscoveryCmd,
    StopDiscoveryCmd,
    parse_bluez_error,
)
from uilib import Config, MessageDialog, get_line_height
from uilib.glyphs import PillGlyph, SignalBarsGlyph
from uilib.menu import Menu, MenuItem, row_label
from uilib.rich_text import IconSeg, Segment, Spacer, TextSeg

if TYPE_CHECKING:
    from pistomp.lcd320x240 import Lcd


class _BluetoothHost(Protocol):
    """The handler-side surface BluetoothMenu needs."""

    bluetooth_manager: BluetoothManager
    bluetooth_status: Optional[BtStatus]


MENU_WIDTH = 288  # wider than the default; device names run long

ACTIVE_GLYPH = "✔"
SEP = "·"

# bluetoothd without -E registers no BLE-MIDI profile
NEEDS_UPDATE = ("Please install pistomp-bluetooth", "from Updates and Recovery")

# BLE-MIDI peripherals only advertise while discoverable.
EMPTY_NEARBY = "No devices found (pairing)"

POWER_WAITING: dict[Optional[bool], str] = {
    True: "Turning Bluetooth on…",
    False: "Turning Bluetooth off…",
}


class BtRow(TypedDict):
    address: str
    name: str
    kind: DeviceKind
    known: bool
    paired: bool
    connected: bool
    present: bool  # in range, or a bonded device that bluez reconnects on its own
    rssi: Optional[int]
    device: BtDevice


def signal_bars_level(rssi: int) -> int:
    """0..4-bar bucket for a dBm RSSI. BT RSSI is noisier than wifi's, so the
    bucketing is what keeps jitter out of the row signature."""
    return max(1, min(4, (rssi + 100) // 18))


RowSig = tuple[str, str, bool, bool, bool, Optional[int], Optional[str]]


def _rows_sig(rows: list[BtRow], busy: dict[str, str]) -> tuple[RowSig, ...]:
    return tuple(
        (
            r["address"],
            r["name"],
            r["paired"],
            r["connected"],
            r["present"],
            None if r["rssi"] is None else signal_bars_level(r["rssi"]),
            busy.get(r["address"]),
        )
        for r in rows
    )


def _glyph_height() -> int:
    return get_line_height(Config().get_font("default"))


class BluetoothMenu:
    """Pair, connect, and forget BLE-MIDI and HID devices; toggle the radio."""

    def __init__(self, lcd: "Lcd") -> None:
        self.lcd: "Lcd" = lcd
        self._root_menu: Optional["Menu"] = None
        self._nearby_menu: Optional["Menu"] = None
        self._root_sig: tuple[Optional[bool] | RowSig, ...] = ()
        self._nearby_sig: tuple[RowSig, ...] = ()
        self._busy: dict[str, str] = {}
        self._awaiting: Optional[str] = None  # address to pair as soon as it appears
        self._discovering: bool = False
        self._power_pending: Optional[bool] = None  # enable value of the in-flight PowerCmd

    @property
    def _host(self) -> _BluetoothHost:
        h = self.lcd.handler
        assert h is not None, "BluetoothMenu requires lcd.handler to be set"
        return cast(_BluetoothHost, h)

    @property
    def _manager(self) -> BluetoothManager:
        return self._host.bluetooth_manager

    @property
    def _status(self) -> BtStatus:
        return self._host.bluetooth_status or {}

    @property
    def _pstack(self):
        return self.lcd.pstack

    # ----- entry points -----

    def open(self, event: object = None, widget: object = None) -> None:
        self._render_root_menu()

    @property
    def showing(self) -> bool:
        current = self._pstack.current
        return current is not None and current in (self._root_menu, self._nearby_menu)

    def tick(self) -> None:
        """Handler poll hook (2s). Discovery is held open only while the nearby
        list is on screen or a known device is being waited for — bluez purges
        unpaired device objects the moment it stops, so leaving it running
        under a closed menu would just burn radio (and keep the adapter
        pairable)."""
        current = self._pstack.current
        nearby_open = self._nearby_menu is not None and current is self._nearby_menu
        awaiting = self._root_menu is not None and current is self._root_menu and self._awaiting is not None
        wanted = nearby_open or awaiting
        if wanted and self._discovering and not self._status.get("discovering"):
            # bluetoothd restarted under an open scan; the daemon does not
            # resume discovery, so ask again and reopen its pairing window.
            self._discovering = False
        if wanted and not self._discovering:
            self._start_discovery()
        elif not wanted and self._discovering:
            self._stop_discovery()

    def _start_discovery(self) -> None:
        self._discovering = True
        self._manager.queue.submit_scan(StartDiscoveryCmd(), self._on_discovery_change)

    def _stop_discovery(self) -> None:
        self._discovering = False
        self._awaiting = None
        self._manager.queue.submit_scan(StopDiscoveryCmd(), self._on_discovery_change)

    def _on_discovery_change(self, result: object) -> None:
        if isinstance(result, Exception):
            self._discovering = False

    # ----- rows -----

    def _current_rows(self) -> tuple[list[BtRow], list[BtRow]]:
        """Returns (root_rows, nearby_rows). Known is bluez's own paired or
        trusted set; the EV-1-WL refuses bonding, so trust is what keeps it."""
        rows = [self._row(d) for d in self._manager.devices()]
        root = [r for r in rows if r["known"]]
        nearby = [r for r in rows if not r["known"]]
        root.sort(key=lambda r: (not r["connected"], not r["present"], r["name"].lower()))
        nearby.sort(key=lambda r: -(r["rssi"] if r["rssi"] is not None else -999))
        return root, nearby

    @staticmethod
    def _row(device: BtDevice) -> BtRow:
        return BtRow(
            address=device["address"],
            name=device["name"] or device["address"],
            kind=device["kind"],
            known=device["paired"] or device["trusted"],
            paired=device["paired"],
            connected=device["connected"],
            present=device["paired"] or device["connected"] or device["rssi"] is not None,
            rssi=device["rssi"],
            device=device,
        )

    def _row_segments(self, row: BtRow, known: bool) -> list[Segment]:
        h = _glyph_height()
        busy = self._busy.get(row["address"])
        label = row["name"]
        segs: list[Segment] = [TextSeg(label)]
        if row["kind"] is not DeviceKind.OTHER:
            segs.append(TextSeg(" "))
            segs.append(IconSeg(PillGlyph("M" if row["kind"] is DeviceKind.MIDI else "I", height=h)))
        if row["connected"]:
            segs.append(TextSeg(" " + ACTIVE_GLYPH))
        segs.append(Spacer())
        if busy is not None:
            segs.append(TextSeg(busy))
        elif row["rssi"] is not None:
            segs.append(IconSeg(SignalBarsGlyph(signal_bars_level(row["rssi"]), height=h)))
        return segs

    # ----- render -----

    def _title(self) -> str:
        connected = self._status.get("connected") or []
        if connected:
            return "Bluetooth %s %s" % (SEP, connected[0])
        if not self._status.get("enabled"):
            return "Bluetooth %s Off" % SEP
        return "Bluetooth"

    def _build_items(self, rows: list[BtRow]) -> list[MenuItem]:
        items: list[MenuItem] = []
        if not self._status.get("capable"):
            items.extend((line, None, None) for line in NEEDS_UPDATE)
            return items
        wait = POWER_WAITING.get(self._power_pending)
        if wait is not None:
            # The radio toggle can take tens of seconds (rfkill, systemd,
            # bluez bring-up). Show it as the only thing happening rather
            # than a menu that ignores the last click.
            items.append((row_label(wait, enabled=False), None, None))
            return items
        if not self._status.get("enabled"):
            items.append(("Turn Bluetooth on", self._toggle_power, None))
            return items
        items.extend(
            (self._row_segments(r, known=True), self._on_device_tap, r, None, self._on_device_long_tap) for r in rows
        )
        items.append(("Nearby devices...", self._open_nearby_menu, None))
        items.append(("Turn Bluetooth off", self._toggle_power, None))
        return items

    def _render_root_menu(self, default_label: Optional[str] = None) -> None:
        rows, _ = self._current_rows()
        self._root_sig = (self._power_pending,) + _rows_sig(rows, self._busy)
        self._root_menu = self.lcd.draw_selection_menu(
            self._build_items(rows), self._title(), dismiss_option=True, default_item=default_label, width=MENU_WIDTH
        )

    def _render_nearby_menu(self, default_label: Optional[str] = None) -> None:
        _, nearby = self._current_rows()
        if nearby:
            items: list[MenuItem] = [(self._row_segments(r, known=False), self._on_nearby_tap, r) for r in nearby]
        else:
            items = [(EMPTY_NEARBY, None, None)]
        self._nearby_sig = _rows_sig(nearby, self._busy)
        self._nearby_menu = self.lcd.draw_selection_menu(
            items, "Nearby Devices", dismiss_option=True, default_item=default_label, width=MENU_WIDTH
        )

    def notify_status_change(self) -> None:
        """Rebuild in place, preserving the cursor. Refuses to touch anything
        unless one of our menus is on top, so a rebuild can't yank a dialog
        out from under the user."""
        current = self._pstack.current
        rows, nearby = self._current_rows()
        if self._nearby_menu is not None and current is self._nearby_menu:
            self._maybe_pair_awaited(nearby)
            if _rows_sig(nearby, self._busy) != self._nearby_sig:
                self._rerender_nearby()
        elif self._root_menu is not None and current is self._root_menu:
            self._maybe_pair_awaited(rows)
            if (self._power_pending,) + _rows_sig(rows, self._busy) != self._root_sig:
                self._rerender_root()

    def _maybe_pair_awaited(self, rows: list[BtRow]) -> None:
        """A known device the user tapped while it was out of range: act on it
        the moment discovery turns it up, so their only job is the button."""
        if self._awaiting is None:
            return
        for row in rows:
            if row["address"].upper() == self._awaiting.upper() and row["present"]:
                self._awaiting = None
                self._submit_for(row)
                return

    def _rerender_root(self) -> None:
        assert self._root_menu is not None
        keep = self._root_menu.selected_label()
        old = self._root_menu
        self._root_menu = None
        self._pstack.pop_panel(old)
        self._render_root_menu(default_label=keep)

    def _rerender_nearby(self) -> None:
        assert self._nearby_menu is not None
        keep = self._nearby_menu.selected_label()
        old = self._nearby_menu
        self._nearby_menu = None
        self._pstack.pop_panel(old)
        self._render_nearby_menu(default_label=keep)

    # ----- actions -----

    def _toggle_power(self, _: object = None) -> None:
        enable = not self._status.get("enabled")
        if self._power_pending is not None:
            # Already mid-toggle: the queue would dedupe it anyway, but the
            # user should not be left waiting on a click that did nothing.
            return
        if not self._manager.queue.submit(PowerCmd(enable), self._on_power_done):
            return  # an identical command is still in flight
        self._power_pending = enable
        self.notify_status_change()

    def _open_nearby_menu(self, _: object = None) -> None:
        self._render_nearby_menu()
        self._start_discovery()

    def _on_device_tap(self, row: BtRow) -> None:
        if row["connected"]:
            self._open_device_submenu(row)
            return
        if not row["present"]:
            # Out of range: start looking and connect (or pair) on sight.
            self._awaiting = row["address"]
            self._start_discovery()
            self._mark_busy(row, "Waiting…")
            return
        self._submit_for(row)

    def _submit_for(self, row: BtRow) -> None:
        # Trust is the known-device store, and Pair() on a non-bonding device
        # (EV-1-WL) never completes: connect what is already known.
        if row["known"]:
            self._submit_connect(row)
        else:
            self._submit_pair(row)

    def _on_nearby_tap(self, row: BtRow) -> None:
        self._submit_pair(row)

    def _on_device_long_tap(self, row: BtRow) -> None:
        self._open_device_submenu(row)

    def _open_device_submenu(self, row: BtRow) -> None:
        items: list[MenuItem] = []
        if row["connected"]:
            items.append(("Disconnect", self._disconnect, row))
        items.append(("Forget", self._forget, row))
        self.lcd.draw_selection_menu(items, row["name"], dismiss_option=True)

    # ----- command submission -----

    def _device_of(self, row: BtRow) -> BtDevice:
        return row["device"]

    def _mark_busy(self, row: BtRow, text: str) -> None:
        self._busy[row["address"]] = text
        self.notify_status_change()

    def _clear_busy(self, address: str) -> None:
        self._busy.pop(address, None)
        self.notify_status_change()

    def _submit_pair(self, row: BtRow) -> None:
        self._mark_busy(row, "Pairing…")
        address = row["address"]
        self._manager.queue.submit(PairCmd(self._device_of(row)), lambda err: self._on_device_op_done(err, address))

    def _submit_connect(self, row: BtRow) -> None:
        self._mark_busy(row, "Connecting…")
        address = row["address"]
        self._manager.queue.submit(ConnectCmd(self._device_of(row)), lambda err: self._on_device_op_done(err, address))

    def _disconnect(self, row: BtRow) -> None:
        self._pstack.pop_panel(None)
        self._manager.queue.submit(DisconnectCmd(self._device_of(row)), self._on_op_done)

    def _forget(self, row: BtRow) -> None:
        self._pstack.pop_panel(None)
        device = row["device"]
        self._manager.queue.submit(ForgetCmd(device), self._on_op_done)

    # ----- results -----

    def _on_power_done(self, err: object) -> None:
        # Clear first: the status publish later in this same poll tick is what
        # repaints the menu, and it only rerenders once the pending flag (part
        # of the root signature) has dropped.
        self._power_pending = None
        if err is None:
            return
        self.notify_status_change()
        self._on_op_done(err)

    def _on_device_op_done(self, err: object, address: str) -> None:
        self._clear_busy(address)
        if err is None and self._nearby_menu is not None and self._pstack.current is self._nearby_menu:
            # Pairing succeeded from the nearby list: drop back to the root so
            # the result is visible in the device list, not in the nearby row
            # that no longer exists once the device is paired.
            self._pop_nearby_to_root()
        self._on_op_done(err)

    def _pop_nearby_to_root(self) -> None:
        nearby = self._nearby_menu
        self._nearby_menu = None
        self._nearby_sig = ()
        self._pstack.pop_panel(nearby)
        self._stop_discovery()
        # Rebuild the root menu beneath, not a second one stacked on top.
        self._rerender_root()

    def _on_op_done(self, err: object) -> None:
        if isinstance(err, Exception):
            self._show_error(parse_bluez_error(err))
        elif isinstance(err, str):
            self._show_error(parse_bluez_error(err))

    def _show_error(self, message: str) -> None:
        self._pstack.push_panel(MessageDialog(self._pstack, message, title="Bluetooth"))

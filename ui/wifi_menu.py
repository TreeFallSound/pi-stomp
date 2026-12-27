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

import time
from typing import TYPE_CHECKING, Callable, NotRequired, Optional, Protocol, TypedDict, cast

from common.fonts import font_path

import common.util as util
from modalapi.bluetooth import BluetoothManager, BtStatus
from modalapi.ethernet import EthernetManager
from uilib.pygame_init import font as _make_font
from modalapi.wifi import (
    ConnectSavedCmd,
    ConnectScannedCmd,
    DisconnectCmd,
    ForgetCmd,
    ReplacePskCmd,
    SavedConnection,
    ScanCmd,
    ScannedNetwork,
    ToggleHotspotCmd,
    WifiManager,
    WifiStatus,
    parse_nmcli_error,
)
from uilib import (
    Box,
    Config,
    Dialog,
    InputEvent,
    LetterSelector,
    MessageDialog,
    RoundedPanel,
    TextWidget,
    WidgetAlign,
    get_line_height,
)
from uilib.glyphs import PillGlyph, SignalBarsGlyph, EthernetCableGlyph
from uilib.footer import FooterButton, FooterSlot
from uilib.menu import Menu, MenuItem, label_key
from uilib.rich_text import IconSeg, Segment, Spacer, TextSeg

if TYPE_CHECKING:
    from pistomp.lcd320x240 import Lcd


class _WifiHost(Protocol):
    """The handler-side surface WifiMenu needs."""

    wifi_manager: WifiManager
    wifi_status: Optional[WifiStatus]
    ethernet_manager: Optional[EthernetManager]
    bluetooth_manager: Optional[BluetoothManager]
    bluetooth_status: Optional[BtStatus]


ACTIVE_GLYPH = "\u2714"  # ✔
SEP = "\u00b7"  # ·

RESCAN_INTERVAL_S = 10.0  # NM rate-limits scans to one per 8s while connected


class Row(TypedDict):
    """A network line: saved profile, in-range network, or both."""

    ssid: str
    signal: Optional[int]
    security: Optional[str]
    saved: bool
    profile: Optional[SavedConnection]
    active: bool
    display_name: NotRequired[str]  # set when multiple saved profiles share an SSID


PasswordCallback = Callable[[str], None]


class _PassphraseEditor(RoundedPanel):
    """Single-panel passphrase entry. Cancel dismisses; OK with a non-empty
    passphrase dismisses and calls on_submit."""

    def __init__(self, ssid: str, pstack, on_submit: PasswordCallback) -> None:
        self._pstack = pstack
        self._on_submit = on_submit
        self._curline = ""

        font = _make_font(font_path("DejaVuSans.ttf"), 18)
        box = Box(0, 0, 300, 80)
        box = box.centre(pstack.box)
        super().__init__(box=box, parent=pstack, auto_destroy=True)
        self.set_outline(2, (255, 255, 255))

        TextWidget(box=Box.xywh(10, 8, 280, 0), text="Password for " + ssid, font=font, parent=self)
        self._edit = TextWidget(box=Box.xywh(10, 30, 280, 20), text="\u2588", font=font, parent=self)
        self._edit.set_background((64, 64, 64))
        selector = LetterSelector(box=Box.xywh(10, 52, 280, 22), font=font, parent=self, action=self._on_letter)
        self.add_sel_widget(selector)
        pstack.push_panel(self)
        self.refresh()

    def _on_letter(self, event: InputEvent, data: object) -> None:
        if event == InputEvent.CANCEL:
            self._pstack.pop_panel(self)
            return
        if event == InputEvent.OK:
            if self._curline:
                self._pstack.pop_panel(self)
                self._on_submit(self._curline)
            return
        if event == InputEvent.CLEAR:
            self._curline = ""
        elif event == InputEvent.BACKSPACE:
            self._curline = self._curline[:-1]
        elif event == InputEvent.LETTER:
            self._curline += str(data)
        self._edit.set_text(self._curline + "\u2588")


def signal_bars_level(signal: int) -> int:
    """0..4-bar bucket for the given dBm-ish signal value."""
    return max(1, min(4, (signal + 12) // 25))


# Signal is bucketed to the drawn bar count, so dBm jitter doesn't count as a change.
RowSig = tuple[str, Optional[str], bool, bool, Optional[int]]


def _rows_sig(rows: list["Row"]) -> tuple[RowSig, ...]:
    return tuple(
        (
            r["ssid"],
            r.get("display_name"),
            r["saved"],
            r["active"],
            None if r["signal"] is None else signal_bars_level(r["signal"]),
        )
        for r in rows
    )


def is_open_network(security: Optional[str]) -> bool:
    return not security or security == "--"


def _glyph_height() -> int:
    """Row height matching the default font's line height."""
    font = Config().get_font("default")
    return get_line_height(font)


class WifiMenu:
    """The wifi panel: scan, join, edit, forget networks; toggle hotspot."""

    def __init__(self, lcd: "Lcd") -> None:
        self.lcd: "Lcd" = lcd
        self._root_menu: Optional["Menu"] = None
        self._nearby_menu: Optional["Menu"] = None
        self._cached_scanned: list[ScannedNetwork] = []
        self._scan_completed: bool = False  # False until first scan result lands
        self._root_sig: tuple[RowSig, ...] = ()
        self._nearby_sig: tuple[RowSig, ...] = ()
        self._last_scan: float = 0.0

    @property
    def _host(self) -> _WifiHost:
        h = self.lcd.handler
        assert h is not None, "WifiMenu requires lcd.handler to be set"
        return cast(_WifiHost, h)

    @property
    def _wifi_manager(self) -> WifiManager:
        return self._host.wifi_manager

    @property
    def _wifi_status(self) -> WifiStatus:
        return self._host.wifi_status or {}

    @property
    def _saved_by_ssid(self) -> dict[str, list[SavedConnection]]:
        by_ssid: dict[str, list[SavedConnection]] = {}
        for c in self._wifi_manager.get_cached_saved():
            by_ssid.setdefault(c["ssid"], []).append(c)
        return by_ssid

    @property
    def _pstack(self):
        return self.lcd.pstack

    # ----- entry points -----

    @property
    def showing(self) -> bool:
        return self._root_menu is not None and self._pstack.current is self._root_menu

    def open(self, event: object = None, widget: object = None) -> None:
        if self._host.bluetooth_manager is not None:
            self._host.bluetooth_manager.poll()
        self._render_root_menu()
        self._submit_scan()

    def tick(self) -> None:
        """
        Handler poll hook (2s). Paces a fresh scan at RESCAN_INTERVAL_S.
        Only the "Nearby networks" list repeats scans; the root menu gets
        a single scan when opened.
        """
        if self._pstack.current is not self._nearby_menu:
            return
        now = time.monotonic()
        if now - self._last_scan >= RESCAN_INTERVAL_S:
            self._submit_scan()

    def _submit_scan(self) -> None:
        self._last_scan = time.monotonic()
        self._wifi_manager.queue.submit_scan(ScanCmd(), self._on_scan)

    def _on_scan(self, networks: list[ScannedNetwork]) -> None:
        if isinstance(networks, Exception):
            return
        # nmcli intermittently returns [] during transient states — don't clobber.
        if not networks and self._cached_scanned:
            return
        self._cached_scanned = networks
        first_result = not self._scan_completed
        self._scan_completed = True

        # Rebuild only when contents actually changed — avoids cursor resets.
        root_rows, nearby_rows = self._current_rows()
        current = self._pstack.current
        if self._nearby_menu is not None and current is self._nearby_menu:
            if first_result or _rows_sig(nearby_rows) != self._nearby_sig:
                self._rerender_nearby()
        elif self._root_menu is not None and current is self._root_menu:
            if _rows_sig(root_rows) != self._root_sig:
                self._rerender_root()

    def _current_rows(self) -> tuple[list[Row], list[Row]]:
        scanned = self._cached_scanned
        return self._build_rows(
            scanned,
            self._saved_by_ssid,
            {n["ssid"] for n in scanned},
            util.DICT_GET(self._wifi_status, "connection"),
        )

    def _rerender_root(self) -> None:
        assert self._root_menu is not None
        keep = self._current_label(self._root_menu)
        old = self._root_menu
        self._root_menu = None
        self._pstack.pop_panel(old)
        self._render_root_menu(default_label=keep)

    def _rerender_nearby(self) -> None:
        assert self._nearby_menu is not None
        keep = self._current_label(self._nearby_menu)
        old = self._nearby_menu
        self._nearby_menu = None
        self._pstack.pop_panel(old)
        self._render_nearby_menu(default_label=keep)

    def _render_root_menu(self, default_label: Optional[str] = None) -> None:
        wifi_status = self._wifi_status
        hotspot_active = bool(util.DICT_GET(wifi_status, "hotspot_active"))
        supported = util.DICT_GET(wifi_status, "wifi_supported") is not False
        rows, _ = self._current_rows()
        items = self._build_items(rows, hotspot_active, supported)
        self._root_sig = _rows_sig(rows)
        self._root_menu = self.lcd.draw_selection_menu(
            items, self.TITLE, default_item=default_label, footer=self._footer()
        )

    def _render_nearby_menu(self, default_label: Optional[str] = None) -> None:
        _, nearby = self._current_rows()
        if nearby:
            items: list[MenuItem] = [(self._row_segments(r), self._on_network_tap, r) for r in nearby]
        elif self._scan_completed:
            items = [("No other networks found", None, None)]
        else:
            items = [("Scanning...", None, None)]
        self._nearby_sig = _rows_sig(nearby)
        self._nearby_menu = self.lcd.draw_selection_menu(
            items, "Nearby Networks", dismiss_option=True, default_item=default_label
        )

    def notify_status_change(self) -> None:
        """Rebuild the root menu in place, preserving cursor."""
        if self._root_menu is None or self._pstack.current is not self._root_menu:
            return
        self._rerender_root()

    @staticmethod
    def _current_label(menu: "Menu") -> Optional[str]:
        sel_ref = getattr(menu, "sel_ref", None)
        if sel_ref is None:
            return None
        try:
            return label_key(sel_ref.data[0])
        except (IndexError, AttributeError):
            return None

    def toggle_hotspot(self, _: object = None) -> None:
        was_active = bool(util.DICT_GET(self._wifi_status, "hotspot_active"))
        self._pstack.pop_panel(None)
        self._wifi_manager.queue.submit(ToggleHotspotCmd(was_active), self._on_toggle_done)

    def _on_toggle_done(self, err: Optional[bytes]) -> None:
        if isinstance(err, Exception):
            err = str(err).encode("utf-8")
        if err is not None:
            self._pstack.push_panel(MessageDialog(self._pstack, parse_nmcli_error(err), title="Couldn't reconnect"))

    # ----- list assembly -----

    def _build_rows(
        self,
        scanned: list[ScannedNetwork],
        saved_by_ssid: dict[str, list[SavedConnection]],
        scanned_ssids: set[str],
        active_name: Optional[str],
    ) -> tuple[list[Row], list[Row]]:
        """Returns (saved_rows_for_root, nearby_unsaved_for_submenu)."""
        rows: list[Row] = []
        nearby: list[Row] = []
        for net in scanned:
            profiles = saved_by_ssid.get(net["ssid"], [])
            saved_profile = self._pick_profile(profiles, active_name)
            row: Row = {
                "ssid": net["ssid"],
                "signal": net["signal"],
                "security": net["security"],
                "saved": saved_profile is not None,
                "profile": saved_profile,
                "active": saved_profile is not None and saved_profile["name"] == active_name,
            }
            self._maybe_disambiguate(row, profiles)
            if saved_profile is not None:
                rows.append(row)
            else:
                nearby.append(row)
        rows.sort(key=lambda r: (not r["active"], -(r["signal"] or 0)))
        nearby.sort(key=lambda r: -(r["signal"] or 0))

        out_of_range: list[Row] = []
        for ssid, profiles in saved_by_ssid.items():
            if ssid in scanned_ssids:
                continue
            for profile in profiles:
                ooo_row: Row = {
                    "ssid": ssid,
                    "signal": None,
                    "security": None,
                    "saved": True,
                    "profile": profile,
                    "active": profile["name"] == active_name,
                }
                self._maybe_disambiguate(ooo_row, profiles)
                out_of_range.append(ooo_row)
        out_of_range.sort(key=lambda r: -(r["profile"]["timestamp"] if r["profile"] else 0))
        rows.extend(out_of_range)
        return rows, nearby

    def _build_items(self, rows: list[Row], hotspot_active: bool, supported: bool = True) -> list[MenuItem]:
        items: list[MenuItem] = []
        mgr = self._host.ethernet_manager
        if mgr is not None and mgr.carrier_up:
            h = _glyph_height()
            eth_label: list[Segment] = [IconSeg(EthernetCableGlyph(height=h)), TextSeg("  Wired Connection")]
            items.append((eth_label, self._open_ethernet_menu, None))
        items.extend((self._row_segments(r), self._on_network_tap, r, None, self._on_network_long_tap) for r in rows)
        if supported and not hotspot_active:
            items.append(("Nearby networks...", self._open_nearby_menu, None))
        items.append(("Join other network...", self._open_join_dialog, None))
        hotspot_label = "Disable Hotspot Mode" if hotspot_active else "Switch to Hotspot Mode"
        items.append((hotspot_label, self.toggle_hotspot, None))
        return items

    TITLE = "Wi-Fi & Bluetooth"

    def _row_segments(self, row: Row) -> list[Segment]:
        label = row.get("display_name") or row["ssid"]
        h = _glyph_height()
        segs: list[Segment] = [TextSeg(label)]
        if not row.get("saved") and is_open_network(row.get("security")):
            segs.append(TextSeg(" "))
            segs.append(IconSeg(PillGlyph("P", height=h)))
        if row.get("active"):
            segs.append(TextSeg(" " + ACTIVE_GLYPH))
        segs.append(Spacer())
        signal = row.get("signal")
        if signal is not None:
            segs.append(IconSeg(SignalBarsGlyph(signal_bars_level(signal), height=h)))
        return segs

    @staticmethod
    def _pick_profile(profiles: list[SavedConnection], active_name: Optional[str]) -> Optional[SavedConnection]:
        if not profiles:
            return None
        for p in profiles:
            if p["name"] == active_name:
                return p
        return max(profiles, key=lambda p: p["timestamp"] or 0)

    @staticmethod
    def _maybe_disambiguate(row: Row, profiles: list[SavedConnection]) -> None:
        """When several saved profiles share an SSID, surface the profile name."""
        profile = row.get("profile")
        if not (row.get("saved") and len(profiles) > 1 and profile is not None):
            return
        name = profile["name"]
        ssid = row["ssid"]
        if ssid and ssid.lower() in name.lower():
            row["display_name"] = name
        else:
            row["display_name"] = "%s (%s)" % (name, ssid) if ssid else name

    # ----- per-network actions -----

    def _on_network_tap(self, row: Row) -> None:
        """Routes by row state: saved+active → submenu, saved → connect, unsaved → join flow."""
        saved = row.get("saved")
        if saved:
            if row.get("active"):
                self._open_saved_submenu(row, include_disconnect=True)
                return
            self._connect_saved(row)
            return
        self._connect_scanned_flow(row)

    def _connect_scanned_flow(self, row: Row) -> None:
        """Connect to a scanned (unsaved) network. One attempt; show error on failure."""
        ssid = row["ssid"]

        def attempt(psk: Optional[str]) -> None:
            self._pstack.pop_panel(None)
            self._wifi_manager.queue.submit(
                ConnectScannedCmd(ssid=ssid, security=row.get("security") or "", psk=psk), self._on_op_done
            )

        if is_open_network(row.get("security")):
            attempt(None)
        else:
            self._open_password_prompt(ssid, attempt)

    def _on_network_long_tap(self, row: Row) -> None:
        """Long-press → saved-network submenu."""
        if row.get("saved"):
            self._open_saved_submenu(row, include_disconnect=bool(row.get("active")))

    def _open_saved_submenu(self, row: Row, include_disconnect: bool = False) -> None:
        items: list[MenuItem] = []
        if include_disconnect:
            items.append(("Disconnect", self._disconnect, row))
        items.append(("Replace password", self._open_replace_psk_dialog, row))
        items.append(("Forget", self._forget, row))
        self.lcd.draw_selection_menu(items, row["ssid"], dismiss_option=True)

    def _open_ethernet_menu(self, _: object = None) -> None:
        self.lcd.ethernet_menu.open()

    def _footer(self) -> list[FooterSlot]:
        """Close left, Bluetooth right, nothing between. A board with no adapter
        gets no mention of Bluetooth anywhere."""
        bt = self._host.bluetooth_manager
        if bt is None or not bt.supported:
            return [None, FooterButton("Close", self._close), None]
        count = len((self._host.bluetooth_status or {}).get("connected") or [])
        label = "Bluetooth (%d)..." % count if count else "Bluetooth..."
        return [
            FooterButton("Close", self._close),
            FooterButton(label, self._open_bluetooth_menu, span=2),
        ]

    def _close(self) -> None:
        if self._root_menu is not None:
            self._pstack.pop_panel(self._root_menu)

    def _open_bluetooth_menu(self) -> None:
        self.lcd.bluetooth_menu.open()

    def _open_nearby_menu(self, _: object = None) -> None:
        self._render_nearby_menu()
        self._submit_scan()

    def _on_op_done(self, err: Optional[bytes]) -> None:
        if isinstance(err, Exception):
            err = str(err).encode("utf-8")
        if err is not None:
            self._pstack.push_panel(MessageDialog(self._pstack, parse_nmcli_error(err), title="Couldn't connect"))

    def _connect_saved(self, row: Row) -> None:
        profile = row["profile"]
        assert profile is not None
        self._pstack.pop_panel(None)
        self._wifi_manager.queue.submit(ConnectSavedCmd(name=profile["name"], ssid=row["ssid"]), self._on_op_done)

    def _disconnect(self, row: Row) -> None:
        profile = row["profile"]
        assert profile is not None
        self._pstack.pop_panel(None)
        # Optimistic: clear the ✔ now; the status poll reconciles.
        status = self._wifi_status
        self._wifi_manager.set_status(
            {
                "wifi_supported": util.DICT_GET(status, "wifi_supported") is not False,
                "wifi_connected": False,
                "hotspot_active": False,
            }
        )
        self._wifi_manager.queue.submit(DisconnectCmd(name=profile["name"], ssid=row["ssid"]), self._on_disconnect_done)

    def _on_disconnect_done(self, err: Optional[bytes]) -> None:
        if isinstance(err, Exception):
            err = str(err).encode("utf-8")
        if err is not None:
            self._pstack.push_panel(MessageDialog(self._pstack, parse_nmcli_error(err), title="Couldn't disconnect"))

    def _open_replace_psk_dialog(self, row: Row) -> None:
        profile = row["profile"]
        assert profile is not None
        self._open_password_prompt(row["ssid"], lambda psk: self._submit_replace_psk(profile, row["ssid"], psk))

    def _submit_replace_psk(self, profile: SavedConnection, ssid: str, psk: str) -> None:
        self._pstack.pop_panel(None)
        self._wifi_manager.queue.submit(ReplacePskCmd(name=profile["name"], ssid=ssid, psk=psk), self._on_op_done)

    def _forget(self, row: Row) -> None:
        profile = row["profile"]
        assert profile is not None
        was_active = bool(row.get("active"))
        forgotten_ssid = row["ssid"]
        self._wifi_manager.queue.submit(
            ForgetCmd(name=profile["name"], ssid=forgotten_ssid),
            lambda err: self._on_forget_done(err, was_active, forgotten_ssid),
        )

    def _on_forget_done(self, err: Optional[bytes], was_active: bool, forgotten_ssid: str) -> None:
        if isinstance(err, Exception):
            err = str(err).encode("utf-8")
        if err is not None:
            self._pstack.push_panel(MessageDialog(self._pstack, parse_nmcli_error(err), title="Error"))
            return
        self._pstack.pop_panel(None)
        if self._root_menu is not None:
            self._pstack.pop_panel(self._root_menu)
            self._root_menu = None
        if was_active:
            fallback = self._pick_fallback_saved(forgotten_ssid)
            if fallback is not None:
                profile = fallback["profile"]
                assert profile is not None, "_pick_fallback_saved filters out rows with no profile"
                self._wifi_manager.queue.submit(
                    ConnectSavedCmd(name=profile["name"], ssid=fallback["ssid"]), self._on_op_done
                )
        self.open()

    def _pick_fallback_saved(self, exclude_ssid: str) -> Optional[Row]:
        """Strongest saved+in-range network other than `exclude_ssid`."""
        saved_by_ssid = self._saved_by_ssid
        scanned_ssids = {n["ssid"] for n in self._cached_scanned}
        rows, _ = self._build_rows(self._cached_scanned, saved_by_ssid, scanned_ssids, active_name=None)
        for r in rows:
            if r["ssid"] == exclude_ssid or r["signal"] is None or r["profile"] is None:
                continue
            return r
        return None

    # ----- dialogs -----

    def _open_password_prompt(self, ssid: str, on_submit: PasswordCallback) -> None:
        _PassphraseEditor(ssid, self._pstack, on_submit)

    def _open_join_dialog(self, _: object = None) -> None:
        d = Dialog(width=240, height=120, auto_destroy=True, title="Join other network")
        font = Config().get_font("default")
        from uilib.misc import get_text_size  # local import — uilib.__init__ doesn't re-export

        ssid_label_w = get_text_size("SSID :", font)[0]
        pw_label_w = get_text_size("Passwd :", font)[0]
        TextWidget(
            box=Box.xywh(0, 0, ssid_label_w, 0), text="SSID :", parent=d, h_margin=0, v_margin=3, align=WidgetAlign.NONE
        )
        ssid_w = TextWidget(
            box=Box.xywh(ssid_label_w, 0, 190, 0),
            text="",
            parent=d,
            outline=1,
            sel_width=3,
            outline_radius=5,
            align=WidgetAlign.NONE,
            name="ssid_field",
            edit_message="WiFi SSID",
        )
        d.add_sel_widget(ssid_w)
        TextWidget(
            box=Box.xywh(0, 30, pw_label_w, 0),
            text="Passwd :",
            parent=d,
            h_margin=0,
            v_margin=3,
            align=WidgetAlign.NONE,
        )
        pw_w = TextWidget(
            box=Box.xywh(pw_label_w, 30, 169, 0),
            text="",
            parent=d,
            outline=1,
            sel_width=3,
            outline_radius=5,
            align=WidgetAlign.NONE,
            name="pw_field",
            edit_message="Password",
        )
        d.add_sel_widget(pw_w)

        cancel = TextWidget(
            box=Box.xywh(0, 90, 0, 0),
            text="Cancel",
            parent=d,
            outline=1,
            sel_width=3,
            outline_radius=5,
            action=lambda x, y: self._pstack.pop_panel(d),
            align=WidgetAlign.NONE,
            name="cancel_btn",
        )
        d.add_sel_widget(cancel)

        def submit(_event, _button):
            ssid = ssid_w.text
            psk = pw_w.text
            if not ssid:
                return
            self._pstack.pop_panel(d)
            # "WPA2" → wpa-psk (WPA2 + WPA3-transition); "" → open.
            # WPA3-only networks need the scan flow (detects SAE).
            security = "WPA2" if psk else ""
            self._wifi_manager.queue.submit(
                ConnectScannedCmd(ssid=ssid, security=security, psk=psk or None), self._on_op_done
            )

        ok = TextWidget(
            box=Box.xywh(80, 90, 0, 0),
            text="Ok",
            parent=d,
            outline=1,
            sel_width=3,
            outline_radius=5,
            action=submit,
            align=WidgetAlign.NONE,
            name="ok_btn",
        )
        d.add_sel_widget(ok)
        self._pstack.push_panel(d)
        d.refresh()

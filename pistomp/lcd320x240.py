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

import functools
import logging
import os
import time
import socket
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Optional
from common.fonts import font_path
import common.token as Token
from pistomp.controller import ControlType
import common.util as util
from common.contexts import BindingDecl, ControlClass, EventKind, MidiCcEffect, ParamEffect, ShadowState
from common.parameter import BYPASS_SYMBOL, Parameter, Symbol
from modalapi.plugin import Plugin
from modalapi.usb import UsbDrive
from modalapi.user_files import FileProperty
from ui.about import AboutDialog
from ui.bluetooth_menu import BluetoothMenu
from ui.ethernet_menu import EthernetMenu
from ui.footswitch_menu import FootswitchMenu
from ui.system_menu import CARD, SystemMenu, SystemMenuState, TileKey, TintedIcon, icon_path
from ui.wifi_menu import WifiMenu
from common.color import accent_color_for, TILE_DEFAULT_COLOR
import pistomp.switchstate as switchstate
from pistomp.encoder_controller import EncoderController
from pistomp.footswitch import Footswitch
import pygame

from uilib import (
    Box,
    Config,
    ContainerWidget,
    FootswitchBarPanel,
    FootswitchWidget,
    get_text_size,
    Icon,
    ImageWidget,
    InputEvent,
    load_surface,
    Menu,
    Panel,
    PanelStack,
    Parameterdialog,
    ScrollingText,
    TextWidget,
)
from common.parameter_editing import EditContext
from uilib.glyphs.badge import BadgeGlyph
from uilib.dialog import Choices, MessageDialog
from uilib.footer import FooterButton
from uilib.menu import row_label
from uilib.misc import TextHAlign
from uilib.rich_text import IconSeg, Segment, Spacer, TextSeg
from uilib.gridpanel import GridPanel, TILE_W, CHANNEL
from uilib.pygame_init import font as _make_font
from uilib.lcd_ili9341 import LcdIli9341, PanelGamma
from uilib.text import PluginTile
from uilib.edited_mark import BOARD_COLOR, SNAPSHOT_COLOR, EditedMark
from modalapi.edit_actions import Action
from modalapi.edited_state import EditedFlags
from uilib.value_menu import ValueMenu
from modalapi.layout import build_layout_compress

from pistomp.input.event import ControllerEvent
from pistomp.input.sink import InputSink
from pistomp.analogmidicontrol import AnalogMidiControl, as_midi_value
from blend.manager import BlendMode

if TYPE_CHECKING:
    import board
    import digitalio

    from modalapi.modhandler import Modhandler

# Parameter dialog auto-dismiss timeout (seconds)
PARAMETER_DIALOG_TIMEOUT = 1.0

# Room for a control's name beside its knob icon
CONTROL_TEXT_W = TILE_W - 16

# Subtitle auto-hide after no nav encoder movement (seconds)
SUBTITLE_TIMEOUT = 1.3

# Wifi "processing" spinner full-cycle rate (Hz), wall-clock paced.
WIFI_SPINNER_HZ = 1.5

# ①②③: which tweak encoder (if any) is TTL/config-bound to Parameterdialog's
# parameter (legacy ANALOG binding, independent of any open custom panel).
_TWEAK_BADGES = {1: BadgeGlyph("1"), 2: BadgeGlyph("2"), 3: BadgeGlyph("3")}


class Subtitle(TextWidget):
    """Top-left floating label naming the current main-panel selection.

    Auto-sizes to its text and repaints the union of its old and new boxes, so a
    shrinking label reveals the toolbar icons it had overlapped (via the
    container's redraw_region dirty-rect path)."""

    ANCHOR_X = 3
    ANCHOR_Y = 2
    PAD_W = 2
    PAD_H = 2
    MAX_X1 = 200  # right edge: stop short of the toolbar icons

    def _draw_erase(self, ctx):
        # Transparent background: draw glyphs straight over whatever's beneath
        # (e.g. the title's selection outline). Stale text is cleared by the
        # container recompose in redraw_region(), not by erasing our own box.
        pass

    def set_description(self, text: str) -> None:
        if text == self.text:
            return
        old = self.box.copy() if self.box is not None else Box.xywh(self.ANCHOR_X, self.ANCHOR_Y, 0, 0)
        self.text = text
        self.text_size_valid = False
        if text:
            tw, th = get_text_size(text, self.font)
            width = min(tw + self.PAD_W, self.MAX_X1 - self.ANCHOR_X)  # clip long text at the icons
            new = Box.xywh(self.ANCHOR_X, self.ANCHOR_Y, width, th + self.PAD_H)
        else:
            new = Box.xywh(self.ANCHOR_X, self.ANCHOR_Y, 0, 0)
        self.set_box(new, refresh=False)
        if isinstance(self.parent, ContainerWidget):
            self.parent.redraw_region(old.union(new))


def _claim_panel_pin(pin: "board.Pin", value: bool) -> "digitalio.DigitalInOut":
    """Take an LCD pin as an output, retrying while another process draws with it.

    The switch from input to output releases the pin for a moment, so it is part of the claim.
    """
    import digitalio

    deadline = time.monotonic() + 2.0
    while True:
        try:
            claimed = digitalio.DigitalInOut(pin)
            claimed.switch_to_output(value)
            return claimed
        except Exception as e:
            # lgpio.error's str() has quotes around the message.
            if "GPIO busy" not in str(e) or time.monotonic() > deadline:
                raise
            time.sleep(0.02)


class Lcd:
    CAPTURE_SOCKET_PATH = "/tmp/pistomp-lcd.sock"

    def __init__(
        self,
        cwd,
        handler: "Modhandler",
        flip=False,
        display=None,
        spi_speed_hz=50_000_000,
        reset=True,
        gamma: PanelGamma | None = None,
    ):
        self.cwd = cwd
        self.imagedir = os.path.join(cwd, "images")
        Config(os.path.join(cwd, "ui", "config.json"))
        self.handler: "Modhandler" = handler
        self.flip = flip
        self.spi_speed_hz = spi_speed_hz

        self._capture_socket = None
        self._capture_check_tick = 0

        # UI poll cadence scales with SPI speed: slower clock → more ticks per frame push.
        self.poll_divisor = 8 if spi_speed_hz <= 24_000_000 else 2

        # TODO would be good to decouple the actual LCD hardware.  This file should work for any 320x240 display
        if display is None:
            import board
            import digitalio

            reset_pin = digitalio.DigitalInOut(board.D5) if reset else None
            display = LcdIli9341(
                board.SPI(),
                _claim_panel_pin(board.CE0, True),
                _claim_panel_pin(board.D6, False),
                reset_pin,
                spi_speed_hz,
                flip,
                gamma,
            )

        # Colors
        self.background = (0, 0, 0)
        self.foreground = (255, 255, 255)

        # TODO get fonts from config.json
        self.title_font = _make_font(font_path("DejaVuSans-Bold.ttf"), 26)
        self.small_font = _make_font(font_path("DejaVuSans.ttf"), 20)
        self.tiny_font = _make_font(font_path("DejaVuSans.ttf"), 16)
        self.subtitle_font = _make_font(font_path("DejaVuSans.ttf"), 14)
        self.title_split_orig = 190
        self.title_split = self.title_split_orig
        self.display_width = 320
        self.display_height = 240
        self.plugin_label_length = 7
        self.footswitch_height = 36
        self.footswitch_width = 80
        self.grid_top = 78
        # space between footswitch icons where index is the footswitch count
        #                                0    1    2    3    4   5   6   7
        self.footswitch_pitch_options = [120, 120, 120, 128, 80, 65, 65, 65]

        # widgets
        self.w_edited: EditedMark | None = None
        self._edited = EditedFlags()
        self._snapshot_prompt: MessageDialog | None = None
        self.w_wifi = None
        self._wifi_frames: list[pygame.Surface] = [
            load_surface(os.path.join(self.imagedir, f"wifi_processing_{i}.png")) for i in range(1, 4)
        ]
        self._wifi_frame_idx = -1  # -1 = static (not spinning)
        self.ethernet_menu: EthernetMenu = EthernetMenu(self)
        self.w_eq = None
        self.w_power = None
        self.w_wrench = None
        self.w_pedalboard = None
        self.w_colon = None
        self.w_preset = None
        self.w_plugins = []
        self.grid_panel: Optional[GridPanel] = None
        self.w_footswitches = []
        self.w_controls = []
        self._icons_by_parameter: dict[tuple[str | None, Symbol], Icon] = {}
        self.w_info_msg = None
        self.w_subtitle: Optional[Subtitle] = None
        self._subtitle_desc = ""  # last selection description seen
        self._subtitle_changed_at = 0.0  # monotonic time of last nav change
        self._backup_menu: Menu | None = None
        self._backup_menu_drives: list[UsbDrive] = []
        self.w_parameter_dialogs = {}
        self._parameter_dialog_binding_revision: int | None = None

        # panels
        self.pstack = PanelStack(display, image_format="RGB", use_dimming=True)
        self.main_panel = Panel(
            box=Box.xywh(0, 0, self.display_width, self.display_height), persist_on_board_change=True
        )
        self.main_panel_pushed = False
        self._is_pedalboard_load = False
        self.footswitch_menu: FootswitchMenu = FootswitchMenu(self)
        self.footswitch_panel = FootswitchBarPanel(
            box=Box.xywh(0, self.display_height - self.footswitch_height, self.display_width, self.footswitch_height),
            on_press=self.footswitch_menu.open,
            subtitle="Footswitch Bindings",
            shroud_alpha=255,
            gradient_start=0,
            gradient_pos=0.2,
            no_dim=True,
            accepts_input=False,
        )

        self.pedalboards = {}

        # Constructed here (not with ethernet_menu above) because WifiMenu needs
        # the PanelStack, which is created earlier in this block.
        self.wifi_menu: WifiMenu = WifiMenu(self)
        self.bluetooth_menu: BluetoothMenu = BluetoothMenu(self)

    #
    # Main
    #
    def link_data(self, pedalboards, current, footswitches):
        self.pedalboards = pedalboards
        self.current = current
        self.footswitches = footswitches

    def draw_main_panel(self):
        self.draw_tools()
        self.draw_title()
        if self._is_pedalboard_load:
            self._is_pedalboard_load = False
            self.main_panel.sel_widget(self.w_pedalboard)
        else:
            self.main_panel.sel_widget(self.w_wrench)
        self.draw_analog_assignments(self.current.analog_controllers)
        self.draw_plugins()
        self.draw_footswitches()
        # Re-append every call so it stays the last nav stop even when a
        # plugin/knob is added to main_panel.sel_list after it below.
        if self.footswitch_panel in self.main_panel.sel_list:
            self.main_panel.sel_list.remove(self.footswitch_panel)
        self.main_panel.add_sel_widget(self.footswitch_panel)
        if self.w_subtitle is None:
            # Created last so it composites on top of the toolbar icons. Not
            # selectable; updated from the current selection in _poll_updates.
            self.w_subtitle = Subtitle(
                box=Box.xywh(Subtitle.ANCHOR_X, Subtitle.ANCHOR_Y, 0, 0),
                text="",
                font=self.subtitle_font,
                text_halign=TextHAlign.LEFT,
                parent=self.main_panel,
                outline=0,
                sel_width=0,
            )
            self.w_subtitle.set_foreground((120, 120, 120))
        if not self.main_panel_pushed:
            self.pstack.push_panel(self.main_panel, refresh=False)
            self.pstack.push_panel(self.footswitch_panel, refresh=False)
            self.main_panel_pushed = True
            self.pstack.refresh()

    def handle(self, event: ControllerEvent) -> bool:
        # Ask the top input-accepting panel first. It returns True to stop the
        # event from reaching the normal handler cascade.
        top = self.pstack.current
        return top.handle(event) if isinstance(top, InputSink) else False

    def poll_updates(self):
        self._poll_updates()

    def _poll_updates(self):
        self._refresh_parameter_dialog_badges()
        for d in self.w_parameter_dialogs.values():
            d.tick()
        if self.pstack.current is self.main_panel:
            if self.w_pedalboard is not None:
                self.w_pedalboard.tick()
            if self.w_preset is not None:
                self.w_preset.tick()
        for wfs in self.w_footswitches:
            wfs.tick()

        self.pstack.poll_updates()
        # Tick from the top of the stack down to the nearest opaque panel.
        # TODO: make sure opaque=True == full screen + ensure performance hasn't regressed
        for panel in reversed(self.pstack.stack):
            panel.tick()
            if panel.opaque:
                break
        self._poll_backup_menu()
        self._poll_capture_socket()

        # Update control progress bars (analog controls and encoders)
        if self.pstack.current == self.main_panel:
            if self.w_subtitle is not None:
                sel = self.main_panel.sel_ref
                desc = (sel.describe() if sel is not None else None) or ""
                if desc != self._subtitle_desc:
                    self._subtitle_desc = desc
                    self._subtitle_changed_at = time.monotonic()
                # Show on change, hide after SUBTITLE_TIMEOUT of no nav movement.
                if time.monotonic() - self._subtitle_changed_at < SUBTITLE_TIMEOUT:
                    self.w_subtitle.set_description(desc)
                else:
                    self.w_subtitle.set_description("")
            for icon in self.w_controls:
                if icon.object is None:
                    continue

                midi_value = None
                if isinstance(icon.object, AnalogMidiControl):
                    ac = icon.object
                    bound = (
                        ac.parameter is not None
                        and not self.handler.hardware.is_external(ac)
                        and self.handler.current is not None
                        and self.handler.current.control_for(ac.parameter) is ac
                    )
                    midi_value = ac.bar_midi_value() if bound else as_midi_value(ac.last_read)
                elif isinstance(icon.object, EncoderController):
                    enc = icon.object
                    midi_value = (
                        enc.bar_midi_value() if enc.parameter is not None else self.handler.encoder_fallback(enc)
                    )
                elif isinstance(icon.object, BlendMode):
                    ic = icon.object.input_controller
                    input_ctrl = ic.controlled_input if ic is not None else None
                    if ic is not None and input_ctrl is not None:
                        position = ic.normalized_position()
                        midi_value = int(position * 127)

                        stops = ic.stops
                        closest_stop = min(stops, key=lambda s: abs(s.position - position))
                        snapshot_name = self.handler.current.presets.get(closest_stop.snapshot_index, "")
                        if snapshot_name and snapshot_name != icon.text:
                            icon.set_text(snapshot_name)
                    else:
                        logging.warning("BlendMode icon has no associated input controller")

                if midi_value is not None:
                    progress = midi_value / 127.0
                    if icon.progress != progress:
                        icon.set_progress(progress)

    def _poll_capture_socket(self):
        self._capture_check_tick += 1
        if self._capture_socket is None:
            # Check for socket existence every ~2 seconds (assuming 10-20ms poll rate)
            if self._capture_check_tick % 100 == 0:
                if os.path.exists(self.CAPTURE_SOCKET_PATH):
                    try:
                        self._capture_socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                        self._capture_socket.connect(self.CAPTURE_SOCKET_PATH)
                        # Increase buffer size to handle multiple 300KB frames (4MB = ~13 frames)
                        self._capture_socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4 * 1024 * 1024)
                        self._capture_socket.setblocking(True)
                        self.pstack.set_capture_callback(self._send_capture_frame)
                        logging.info("LCD capture connected")
                        # Force a full refresh so the recorder gets a frame immediately
                        self.pstack.refresh()
                    except Exception:
                        if self._capture_socket:
                            self._capture_socket.close()
                        self._capture_socket = None
        elif self._capture_check_tick % 500 == 0:
            # Periodically check if the socket is still valid
            try:
                self._capture_socket.send(b"", socket.MSG_DONTWAIT)
            except (socket.error, BrokenPipeError):
                self._disconnect_capture()

    def _send_capture_frame(self, image):
        if self._capture_socket:
            try:
                self._capture_socket.sendall(image.get_buffer().raw)
            except (socket.error, BrokenPipeError, BlockingIOError):
                # BlockingIOError means the recorder can't keep up - we disconnect
                # to avoid slowing down pi-stomp
                logging.warning("LCD capture disconnected or buffer full")
                self._disconnect_capture()

    def _disconnect_capture(self):
        if self._capture_socket:
            try:
                self._capture_socket.close()
            except Exception:
                pass
        self._capture_socket = None
        self.pstack.set_capture_callback(None)
        logging.info("LCD capture disabled")

    #
    # Toolbar
    #
    # Wi-Fi, audio, bypass, system. They close up to seat the asterisk, so the subtitle never has to.
    _TOOLBAR_X = (210, 240, 270, 296)
    _TOOLBAR_X_EDITED = (231, 253, 274, 296)

    def draw_tools(self):
        if self.w_wifi is not None:
            return
        self.w_edited = EditedMark(
            box=Box.xywh(206, 0, 20, 20),
            parent=self.main_panel,
            action=self.draw_edited_menu,
        )
        self.main_panel.add_sel_widget(self.w_edited)
        self.w_wifi = ImageWidget(
            box=Box.xywh(self._TOOLBAR_X[0], 0, 20, 20),
            image=os.path.join(self.imagedir, "wifi_gray.png"),
            parent=self.main_panel,
            action=self.wifi_menu.open,
            subtitle="Wi-Fi & Bluetooth",
        )
        self.main_panel.add_sel_widget(self.w_wifi)
        if self.w_eq is not None:
            return
        from uilib.glyphs.audio_midi_tile import audio_midi_tile_glyph

        self.w_eq = ImageWidget(
            box=Box.xywh(self._TOOLBAR_X[1], 0, 20, 20),
            image=audio_midi_tile_glyph("nominal"),
            parent=self.main_panel,
            action=self.draw_audio_menu,
            subtitle="Audio & MIDI",
        )
        self.main_panel.add_sel_widget(self.w_eq)
        self.w_power = ImageWidget(
            box=Box.xywh(self._TOOLBAR_X[2], 0, 20, 20),
            image=os.path.join(self.imagedir, "power_gray.png"),
            parent=self.main_panel,
            action=self.toggle_bypass,
            subtitle="Bypass",
        )
        self.main_panel.add_sel_widget(self.w_power)
        self.w_wrench = ImageWidget(
            box=Box.xywh(self._TOOLBAR_X[3], 0, 20, 20),
            image=os.path.join(self.imagedir, "wrench_silver.png"),
            parent=self.main_panel,
            action=self.draw_system_menu,
            subtitle="System",
        )
        self.main_panel.add_sel_widget(self.w_wrench)
        self.draw_edited(self._edited)

    def draw_edited(self, flags: EditedFlags):
        self._edited = flags
        if not flags.snapshot and self._snapshot_prompt in self.pstack.stack:
            self.pstack.pop_panel(self._snapshot_prompt)
        if self.w_edited is None:
            return
        if flags.snapshot:
            color = SNAPSHOT_COLOR
        elif flags.pedalboard:
            color = BOARD_COLOR
        else:
            color = None
        self.w_edited.set_color(color)
        self._space_toolbar(self._TOOLBAR_X if color is None else self._TOOLBAR_X_EDITED)
        if color is None and self.main_panel.sel_ref is self.w_edited:
            self.main_panel.sel_widget(self.w_wifi)

    def _space_toolbar(self, xs: tuple[int, int, int, int]) -> None:
        for icon, x in zip((self.w_wifi, self.w_eq, self.w_power, self.w_wrench), xs):
            if icon is not None:
                icon.set_box(Box.xywh(x, 0, 20, 20), refresh=False)
        self.main_panel.redraw_region(Box.xywh(self._TOOLBAR_X[0], 0, self.display_width - self._TOOLBAR_X[0], 20))

    def draw_edited_menu(self, event, widget):
        board = self.current.pedalboard.title
        if self._edited.snapshot:
            snapshot = self.current.presets.get(self.current.preset_index, "")
            message = f"{board} and its snapshot {snapshot} have unsaved edits."
        else:
            message = f"{board} has unsaved edits."
        self.draw_choice_dialog(
            message, [("Back", None), ("Save", self.handler.save_edits), ("Revert", self.handler.revert_edits)]
        )

    def toggle_bypass(self, event, widget):
        if event == InputEvent.CLICK:
            self.handler.system_toggle_bypass()
        elif event == InputEvent.LONG_CLICK:
            self.draw_bypass_preference()

    def draw_bypass_preference(self):
        pref = self.handler.settings.get_setting(Token.BYPASS)
        items = [
            ("Left", self.handler.change_bypass_preference, Token.LEFT, pref == Token.LEFT),
            ("Right", self.handler.change_bypass_preference, Token.RIGHT, pref == Token.RIGHT),
            (
                "Left & Right",
                self.handler.change_bypass_preference,
                Token.LEFT_RIGHT,
                pref == Token.LEFT_RIGHT or pref is None,
            ),
        ]
        self.draw_selection_menu(items, "Bypass Preference", auto_dismiss=True)

    #
    # Title (Pedalboard and Preset)
    #
    def draw_title(self):
        self.draw_pedalboard(self.current.pedalboard.title)
        self.draw_preset(self.current.presets[self.current.preset_index])
        self.draw_info_message("")  # clear loading msg
        self.main_panel.refresh()

    def draw_pedalboard(self, pedalboard_name):
        text_width = get_text_size(pedalboard_name, self.title_font)[0]
        spacing = 2  # Default sel_width for selectable widgets
        min_box_width = text_width + (spacing * 2)
        self.title_split = min(min_box_width, self.title_split_orig)

        if self.w_pedalboard is not None:
            self.w_pedalboard.set_text(pedalboard_name)
            self.w_pedalboard.set_box(box=Box.xywh(0, 20, self.title_split, 36), realign=True, refresh=True)
        else:
            self.w_pedalboard = ScrollingText(
                box=Box.xywh(0, 20, self.title_split, 36),
                text=pedalboard_name,
                font=self.title_font,
                parent=self.main_panel,
                action=self.draw_pedalboard_menu,
                subtitle="Pedalboard",
            )
            self.main_panel.add_sel_widget(self.w_pedalboard)

        colon_width = get_text_size(":", self.title_font)[0]
        colon_x = self.title_split + spacing
        if self.w_colon is not None:
            self.w_colon.set_box(box=Box.xywh(colon_x, 20, colon_width, 36), realign=True, refresh=True)
        else:
            self.w_colon = TextWidget(
                box=Box.xywh(colon_x, 20, colon_width, 36),
                text=":",
                font=self.title_font,
                h_margin=0,
                parent=self.main_panel,
            )

    def draw_preset(self, preset_name):
        colon_width = get_text_size(":", self.title_font)[0]
        padding = 2  # Must match padding in draw_pedalboard
        x = self.title_split + padding + colon_width + padding
        width = self.display_width - x
        if self.w_preset is not None:
            self.w_preset.set_text(preset_name)
            self.w_preset.set_box(box=Box.xywh(x, 20, width, 36), realign=True, refresh=True)
            return
        self.w_preset = ScrollingText(
            box=Box.xywh(x, 20, width, 36),
            text=preset_name,
            font=self.title_font,
            parent=self.main_panel,
            action=self.draw_preset_menu,
            subtitle="Snapshot",
        )
        self.main_panel.add_sel_widget(self.w_preset)

    def draw_pedalboard_menu(self, event, widget):
        items = []

        def pedalboard_change(pb):
            def go():
                self._is_pedalboard_load = True
                self.handler.pedalboard_change(pb)

            self._ask_before_leaving(
                self.current.pedalboard.title, self._edited.pedalboard, self.handler.save_edits, go
            )

        # None → no bank; show all pedalboards as stored (alphabetically).
        pbs = self.handler.pedalboards_in_bank() or self.pedalboards
        for p in pbs:
            items.append((p.title, pedalboard_change, p))

        self.draw_selection_menu(
            items, "Pedalboards", auto_dismiss=True, dismiss_option=True, default_item=self.current.pedalboard.title
        )

    def draw_preset_menu(self, event, widget):
        items = []

        def preset_change(index):
            current = self.current.presets.get(self.current.preset_index, "")
            self._snapshot_prompt = self._ask_before_leaving(
                f"Snapshot {current}",
                self._edited.snapshot,
                self.handler.edit_actions.save_snapshot,
                lambda: self.handler.preset_change(index),
            )

        for i, name in self.current.presets.items():
            items.append((name, preset_change, i))
        self.draw_selection_menu(items, "Snapshots", auto_dismiss=True, dismiss_option=True)

    def draw_selection_menu(
        self,
        items,
        title="",
        auto_dismiss=False,
        dismiss_option=False,
        font=None,
        title_font=None,
        default_item=None,
        width=None,
        footer=None,
        footer_rule=False,
    ):
        # items is a list of tuples: (label, callback, arg) or (label, callback, arg, is_active)
        # or (label, callback, arg, is_active, long_callback) where long_callback is called
        # instead of callback on a long press.
        def menu_action(event, params):
            if event == InputEvent.LONG_CLICK and len(params) >= 5 and params[4] is not None:
                params[4](params[2])
                return
            callback = params[1]
            if callback is None:
                return
            callback(params[2])

        extra = {}
        if font is not None:
            extra["font"] = font
        if title_font is not None:
            extra["title_font"] = title_font
        m = Menu(
            title=title,
            items=items,
            auto_destroy=True,
            default_item=default_item,
            width=width,
            footer=footer,
            footer_rule=footer_rule,
            max_height=200,
            auto_dismiss=auto_dismiss,
            dismiss_option=dismiss_option,
            action=menu_action,
            **extra,
        )
        self.pstack.push_panel(m)
        return m

    def draw_final_message(self, text, title="Please wait"):
        """Last thing on the screen: the stack is frozen, so nothing repaints over it."""
        self.pstack.push_panel(MessageDialog(self.pstack, text, title=title, choices=()))
        self.pstack.freeze()

    def _ask_before_leaving(
        self, what: str, edited: bool, save: Callable[[Action], None], go: Action
    ) -> MessageDialog | None:
        if not edited:
            go()
            return None
        return self.draw_choice_dialog(
            f"{what} has unsaved edits.", [("Back", None), ("Save", lambda: save(go)), ("Discard", go)]
        )

    def draw_choice_dialog(self, message: str, choices: Choices) -> MessageDialog:
        d = MessageDialog(self.pstack, message, title="Unsaved edits", choices=choices)
        self.pstack.push_panel(d)
        return d

    def draw_message_dialog(self, text, title="Error"):
        self.pstack.push_panel(MessageDialog(self.pstack, text, title=title))

    def draw_file_load_error(self, path: str) -> None:
        name = os.path.splitext(os.path.basename(path))[0]
        self.draw_message_dialog(f"Could not load file: {name}")

    def draw_plugins(self):
        with self.pstack.batch():
            self._draw_plugins()

    def _draw_plugins(self):
        # Tear down the previous render. The GridPanel destroys its tile
        # children; the outer panel's sel traversal stops yielding them
        # because GridPanel.sel_children() reads its (now-empty) tile_order.
        for w in self.w_footswitches:
            w.destroy()
        self.w_footswitches = []
        if self.grid_panel is not None:
            self.main_panel.del_sel_widget(self.grid_panel)
            self.grid_panel.destroy()
            self.grid_panel = None
        self.w_plugins = []
        plugins = self.current.pedalboard.plugins
        plugins_by_id = {p.instance_id.lstrip("/"): p for p in plugins}
        layout = build_layout_compress(plugins_by_id.keys(), self.current.pedalboard.connections)

        def tile_factory(node, box, parent):
            plugin = plugins_by_id[node.id]
            tile = PluginTile(
                plugin=plugin,
                box=box,
                text_fn=functools.partial(self._tile_text, plugin, box.width),
                outline_radius=5,
                parent=parent,
                action=self.plugin_event,
                border=plugin.tile_border,
                backdrop=self.background,
                foreground=self.foreground,
            )
            tile.set_font(self.small_font)
            self.w_plugins.append(tile)
            return tile

        # Grid area: below the title to the bottom of the LCD.
        # footswitch_panel is pushed on top of pstack and renders over this.
        self.grid_panel = GridPanel(
            layout,
            tile_factory,
            box=Box.xywh(0, self.grid_top, self.display_width, self.display_height - self.grid_top),
            bottom_inset=int(self.footswitch_panel.box.height),
            parent=self.main_panel,
        )
        self.main_panel.add_sel_widget(self.grid_panel)

        # Repaint the grid's backing surface with the final tile colors before main_panel blits it
        self.grid_panel.refresh()
        self.main_panel.refresh()

    def _tile_text(self, plugin: Plugin, width: int) -> tuple[str, str]:
        """A tile's label and subtitle."""
        name = plugin.display_name
        label = self.shorten_name(name[: self.plugin_label_length].replace("_", ""), width)
        return label, plugin.subtitle or (f"{plugin.category}: {name}" if plugin.category else name)

    def plugin_event(self, event, widget, plugin):
        panel_cls = plugin.panel_cls
        if event == InputEvent.CLICK:
            if panel_cls is not None and plugin.intercept_shortpress:
                self.handler.show_fullscreen_panel(plugin, panel_cls)
            else:
                self.handler.toggle_plugin_bypass(plugin)
        elif event == InputEvent.LONG_CLICK:
            if panel_cls is not None:
                self.handler.show_fullscreen_panel(plugin, panel_cls)
            else:
                from plugins.parameter_window import ParameterWindow

                badge_fn = functools.partial(self._badge_letter, plugin)
                panel = ParameterWindow(
                    plugin=plugin,
                    handler=self.handler,
                    on_dismiss=self.handler.hide_fullscreen_panel,
                    badge_fn=badge_fn,
                )
                self.pstack.push_panel(panel)

    def footswitch_event(self, event, widget, footswitch):
        if event == InputEvent.CLICK:
            footswitch._on_switch(switchstate.Value.RELEASED, time.monotonic())
        elif event == InputEvent.LONG_CLICK:
            footswitch._on_switch(switchstate.Value.LONGPRESSED, time.monotonic())

    #
    # Parameter Editing
    #
    def footswitch_badge_letter(self, plugin, param) -> str | None:
        """(A)-(D): the footswitch bound to this parameter, read from the
        handler's effective binding table (badge honesty — shadowed rows
        show nothing). None if no footswitch is bound."""
        if self.handler is None:
            return None
        for layer in self.handler.effective_table.layers:
            for decl in layer.rows.get((ControlClass.FOOTSWITCH, EventKind.PRESS), []):
                if decl.shadow_state is not ShadowState.ACTIVE:
                    continue
                if not isinstance(decl.control.id, str):
                    continue
                for effect in decl.effects:
                    # Match on symbol, not name: `name` is the shortName, and for
                    # :bypass the two differ ("bypass" vs ":bypass").
                    if isinstance(effect, ParamEffect) and effect.plugin is plugin and effect.symbol == param.symbol:
                        controller = self.handler.hardware.controllers.get(decl.control.id)
                        if isinstance(controller, Footswitch) and controller.id is not None:
                            return chr(ord("A") + controller.id)
        return None

    def tweak_badge_number(self, plugin, param: Parameter) -> int | None:
        """1/2/3: the tweak encoder TTL/config-bound directly to this
        parameter (the legacy ANALOG-class binding `_handle_encoder` falls
        back to when no open panel's `declare_bindings()` claims the encoder
        first — TWEAK rows themselves are always panel-scoped, never
        pedalboard-level, so this is the only way a bare parameter can be
        encoder-bound outside a custom panel)."""
        for decl, control_id in self._active_analog_rotate_rows():
            for effect in decl.effects:
                if isinstance(effect, ParamEffect) and effect.plugin is plugin and effect.symbol == param.symbol:
                    return self._encoder_badge_for_control_id(control_id)
        return None

    def _external_tweak_badge_number(self, param: Parameter) -> int | None:
        """1/2/3 for a synthetic external-MIDI parameter: the effective table's
        MidiCcEffect row keyed by param.binding names the controller."""
        if param.binding is None:
            return None
        for decl, control_id in self._active_analog_rotate_rows():
            if control_id == param.binding and any(isinstance(e, MidiCcEffect) for e in decl.effects):
                return self._encoder_badge_for_control_id(control_id)
        return None

    def _parameter_dialog_badge_state(self, parameter: Parameter) -> tuple[int | None, BadgeGlyph | None]:
        plugin = (
            next((p for p in self.current.pedalboard.plugins if p.instance_id == parameter.instance_id), None)
            if self.current is not None
            else None
        )
        if plugin is not None:
            number = self.tweak_badge_number(plugin, parameter)
        elif parameter.binding is not None:
            number = self._external_tweak_badge_number(parameter)
        else:
            number = None
        return number, _TWEAK_BADGES.get(number) if number is not None else None

    def _refresh_parameter_dialog_badges(self) -> None:
        revision = self.handler.binding_revision
        if revision == self._parameter_dialog_binding_revision:
            return
        self._parameter_dialog_binding_revision = revision
        for dialog in self.w_parameter_dialogs.values():
            if isinstance(dialog, Parameterdialog) and dialog.parent is not None:
                dialog.set_tweak_badge(*self._parameter_dialog_badge_state(dialog.parameter))

    def _active_analog_rotate_rows(self) -> Iterator[tuple[BindingDecl, str]]:
        """the rows a tweak badge can attribute to a real encoder"""
        if self.handler is None:
            return
        for layer in self.handler.effective_table.layers:
            for decl in layer.rows.get((ControlClass.ANALOG, EventKind.ROTATE), []):
                if decl.shadow_state is ShadowState.ACTIVE and isinstance(decl.control.id, str):
                    yield decl, decl.control.id

    def _encoder_badge_for_control_id(self, control_id: str) -> int | None:
        controller = self.handler.hardware.controllers.get(control_id)
        if (
            isinstance(controller, EncoderController)
            and controller.type not in (ControlType.NAV, ControlType.VOLUME)
            and controller.id is not None
        ):
            return controller.id
        return None

    def _badge_letter(self, plugin, param: Parameter) -> str | None:
        """(A)-(D) or 1/2/3: whichever physical control this parameter is
        bound to — footswitch and tweak encoder are mutually exclusive since
        `param.binding` names exactly one physical controller."""
        letter = self.footswitch_badge_letter(plugin, param)
        if letter is not None:
            return letter
        n = self.tweak_badge_number(plugin, param)
        return str(n) if n is not None else None

    def draw_symbol_menu(self, plugin: Plugin, rows: tuple[tuple[str, Symbol], ...], title: str = "") -> None:
        """A compound NAV selection (e.g. an EQ band's gain/freq/Q): a
        ParameterWindow over just `rows` symbols, so the same table-driven
        tweak routing and arc-ring rendering the main parameter window uses
        applies here. Replaces the plain Menu submenu — a tweak turn drives
        the selected slot (no leak to the pedalboard-bound parameter)."""
        from modalapi.plugin_customization import PinnedParam
        from plugins.parameter_window import ParameterWindow

        slots = tuple(PinnedParam(symbol=sym, label=lbl) for lbl, sym in rows)
        badge_fn = functools.partial(self._badge_letter, plugin)

        class _BandParamWindow(ParameterWindow):
            def build_slots(self):
                return slots

            def _list_params(self):
                return []

            def _file_properties(self):
                return ()

        panel = _BandParamWindow(
            plugin=plugin,
            handler=self.handler,
            on_dismiss=lambda: self.pstack.pop_panel(panel),
            badge_fn=badge_fn,
        )
        if title:
            deco = panel.decorator
            assert deco is not None
            deco.title.set_text(title)
        self.pstack.push_panel(panel)

    def draw_file_picker(self, plugin: Plugin, prop: FileProperty) -> None:
        from plugins.file_picker import FilePickerPanel

        panel = FilePickerPanel(
            plugin=plugin,
            handler=self.handler,
            prop=prop,
            on_dismiss=lambda: self.pstack.pop_panel(panel),
        )
        self.pstack.push_panel(panel)

    def open_parameter_dialog(self, context: EditContext, timeout=None) -> Parameterdialog:
        d = util.DICT_GET(self.w_parameter_dialogs, context.cache_key)
        if d is not None and d.parent is not None:
            return d

        parameter = context.parameter
        assert not parameter.has_choices

        d = Parameterdialog(
            self.pstack,
            context,
            width=270,
            height=130,
            auto_destroy=True,
            timeout=timeout,
        )
        d.set_tweak_badge(*self._parameter_dialog_badge_state(parameter))

        self.w_parameter_dialogs[context.cache_key] = d
        self.pstack.push_panel(d)
        return d

    def _open_parameter_menu(self, context: EditContext) -> ValueMenu:
        d = util.DICT_GET(self.w_parameter_dialogs, context.cache_key)
        if d is not None and d.parent is not None:
            return d

        d = ValueMenu(context, title=Parameterdialog.title_for(context), max_height=200, auto_destroy=True)
        self.w_parameter_dialogs[context.cache_key] = d
        self.pstack.push_panel(d)
        return d

    def open_parameter_editor(self, context: EditContext, timeout=None):
        if context.parameter.has_choices:
            return self._open_parameter_menu(context)
        return self.open_parameter_dialog(context, timeout)

    def on_parameter_described(self, parameter: Parameter) -> None:
        """The plugin's model renamed this control, or no longer has it. An open editor
        closes: its title, scale and choices belong to the old one."""
        key = (parameter.instance_id, parameter.symbol)
        editor = self.w_parameter_dialogs.get(key)
        if editor is not None and editor in self.pstack.stack:
            self.pstack.pop_panel(editor)
        icon = self._icons_by_parameter.get(key)
        if icon is not None:
            icon.subtitle = self._control_subtitle(parameter)
            icon.set_text(self.shorten_name(self._param_name(parameter), CONTROL_TEXT_W))
        for footswitch in self.footswitches:
            if footswitch.parameter is parameter:
                footswitch.set_value(parameter.value)

    def open_audio_parameter_dialog(self, context: EditContext):
        d = util.DICT_GET(self.w_parameter_dialogs, context.cache_key)
        if d is not None and d.parent is not None:
            return d

        d = Parameterdialog(
            self.pstack,
            context,
            width=270,
            height=130,
            auto_destroy=True,
            timeout=PARAMETER_DIALOG_TIMEOUT,
        )
        self.w_parameter_dialogs[context.cache_key] = d
        self.pstack.push_panel(d)
        return d

    def display_parameter_value(self, context: EditContext, value: float) -> None:
        if context.parameter.has_choices:
            self.open_parameter_editor(context)
            return
        self.open_parameter_dialog(context).update_value(value)

    #
    # Footswitches
    #
    def footswitch_label(self, footswitch, slot_width=None):
        """Label for a footswitch bound to a snapshot index or a plugin param."""
        width = slot_width if slot_width is not None else self.footswitch_width
        if footswitch.preset_callback_arg is not None:
            name = self.current.presets.get(footswitch.preset_callback_arg) if self.current else None
            return self.shorten_name(name, width) if name else str(footswitch.preset_callback_arg)
        param = footswitch.parameter
        if param is None:
            return None
        if param.symbol != BYPASS_SYMBOL:
            return self._param_label(param)
        plugin = self.current.pedalboard.find_plugin(param.instance_id) if self.current else None
        if plugin is not None:
            name = plugin.display_name
        else:
            name = param.instance_id
        return self.shorten_name(name, width)

    def draw_footswitches(self):
        # One slot-ordered pass over the physical switches, so selection order is
        # the stable physical order regardless of plugin/pedalboard ordering.
        # Bound switches (parameter set) get a colored, labeled, actionable dot;
        # unbound slots get a placeholder that only toggles its indicator.
        # Dots are evenly spaced across the 320px strip so the row reads as a
        # linear LED strip mirroring the physical hardware, regardless of count.
        num_fs = self.handler.get_num_footswitches() if self.handler else len(self.footswitches)
        pitch = self.get_footswitch_pitch(num_fs)
        slot_w = pitch
        for fs in sorted(self.footswitches, key=lambda f: f.id):
            x = pitch * fs.id
            if fs.preset_callback_arg is not None:
                label = self.footswitch_label(fs, slot_w)
                fs.set_display_label(label)
                # Snapshots are bound, just not to a plugin — a colorless dot
                # would drop the label to the near-black unbound tone.
                color = FootswitchWidget.DEFAULT_COLOR
                action = None
                active = self.current is not None and self.current.preset_index == fs.preset_callback_arg
                fs.toggled = active
                fs.set_led(active)  # a press never touches toggled for preset switches
            elif fs.parameter is not None:
                label = self.footswitch_label(fs, slot_w)
                fs.set_display_label(label)
                color = accent_color_for(fs.category)
                action = self.footswitch_event
            else:
                label = fs.get_display_label() or ""
                color = None
                action = None
            p = FootswitchWidget(
                Box.xywh(x, 0, slot_w, self.footswitch_height),
                label,
                color,
                not fs.toggled,
                small_font=self.tiny_font,
                taptempo=fs.taptempo,
                parent=self.footswitch_panel,
                action=action,
                object=fs,
            )
            self.w_footswitches.append(p)
        self.footswitch_panel.refresh()

    def update_footswitch(self, footswitch):
        for wfs in self.w_footswitches:
            if wfs.object == footswitch:
                slot_w = wfs.box.width if wfs.box is not None else self.footswitch_width
                if footswitch.preset_callback_arg is not None:
                    footswitch.set_display_label(self.footswitch_label(footswitch, slot_w))
                    active = self.current is not None and self.current.preset_index == footswitch.preset_callback_arg
                    footswitch.toggled = active
                    footswitch.set_led(active)
                    wfs.color = FootswitchWidget.DEFAULT_COLOR
                elif footswitch.parameter is not None:
                    # Binding may be new (e.g. MIDI learn) — reflect label + color.
                    footswitch.set_display_label(self.footswitch_label(footswitch, slot_w))
                    wfs.color = accent_color_for(footswitch.category)
                    wfs.action = self.footswitch_event
                else:
                    wfs.color = None
                    wfs.action = None
                wfs.toggle(not footswitch.toggled)
                wfs.label = footswitch.get_display_label() or ""
                wfs.refresh()
                break

    def update_footswitches(self):
        for fs in self.footswitches:
            self.update_footswitch(fs)

    def get_footswitch_pitch(self, num_fs: int | None = None):
        # Evenly spread the footswitch dots across the 320px strip so the row
        # mirrors the physical LED strip's left-to-right layout and scales
        # cleanly to any switch count (1-8) without overflow.
        if num_fs is None:
            num_fs = self.handler.get_num_footswitches() if self.handler else len(self.footswitches)
        if num_fs <= 0:
            return self.footswitch_pitch_options[-1]
        return self.display_width // num_fs

    #
    # System Menu
    #
    def draw_system_menu(self, event, widget):
        state = SystemMenuState(
            card_name=self.handler.audiocard.SHORT_NAME,
            recovery=self.handler.recovery_available,
        )
        menu = SystemMenu(
            state,
            imagedir=self.imagedir,
            has_usb_stick=lambda: bool(self.handler.displayed_usb_drives()),
            on_tile=self._open_system_tile,
            on_shutdown=lambda: self.handler.system_menu_shutdown(None),
            on_reboot=lambda: self.handler.system_menu_reboot(None),
        )
        self.pstack.push_panel(menu)

    def _open_system_tile(self, key: TileKey) -> None:
        if key == "tuner":
            self.pstack.pop_panel(None)
            self.handler.toggle_tuner_enable()
        elif key == "banks":
            self.draw_bank_menu(None)
        elif key == "backup":
            self.draw_backup_menu()
        elif key == "boards":
            self.draw_boards_menu()
        elif key == "audio":
            self.draw_audio_interface_menu()
        elif key == "capture":
            self.pstack.pop_panel(None)
            self.handler._mount_nam_capture_panel()
        elif key == "recovery":
            self.handler.system_menu_recovery_mode(None)
        elif key == "about":
            self.draw_about_dialog(None)

    def draw_boards_menu(self):
        items = [
            ("Save current pedalboard", self.handler.system_menu_save_current_pb, None),
            ("Reload pedalboards", self.handler.system_menu_reload, None),
            ("Update sample pedalboards", self.update_sample_pedalboards, None),
        ]
        self.draw_selection_menu(items, "Boards")

    def draw_backup_menu(self, default_item: str | None = None) -> None:
        drives = self.handler.displayed_usb_drives()
        if not drives:
            self.draw_message_dialog("No USB stick found", title="Backup")
            return
        can_backup = any(d.writable for d in drives)
        can_restore = any(d.archive for d in drives)
        if (default_item == "Backup data" and not can_backup) or (
            default_item == "Restore Backup data" and not can_restore
        ):
            default_item = "⬅"
        items = [
            (row_label("Backup data", enabled=can_backup), self.handler.user_backup_data, None),
            (
                row_label("Restore Backup data", enabled=can_restore),
                self.handler.user_restore_data,
                None,
            ),
        ]
        self._backup_menu = self.draw_selection_menu(items, "Backup", default_item=default_item)
        self._backup_menu_drives = drives

    def _poll_backup_menu(self) -> None:
        menu = self._backup_menu
        if menu is None or self.pstack.current is not menu:
            return
        if self.handler.displayed_usb_drives() == self._backup_menu_drives:
            return
        selected = menu.selected_label()
        with self.pstack.batch():
            self.pstack.pop_panel(menu)
            self.draw_backup_menu(default_item=selected)

    def draw_audio_interface_menu(self):
        card = self.handler.audiocard
        row: list[Segment] = [
            IconSeg(TintedIcon(icon_path(self.imagedir, "chip_row"), CARD)),
            TextSeg("  " + card.NAME),
            Spacer(),
            TextSeg("\u2714"),
        ]

        def restart_sound():
            self.pstack.pop_panel(None)
            self.handler.system_menu_restart_sound(None)

        self.draw_selection_menu(
            [(row, None, None)],
            "Audio Interface",
            width=300,
            footer=[
                FooterButton("Close", lambda: self.pstack.pop_panel(None)),
                None,
                FooterButton("Restart sound", restart_sound),
            ],
            footer_rule=True,
        )

    def update_sample_pedalboards(self, arg):
        self.pstack.pop_panel(None)
        self.draw_info_message("updating...")
        self.main_panel.refresh()
        result = self.handler.system_menu_update_sample_pedalboards()
        self.draw_info_message("")
        self.main_panel.refresh()

        # Show update stdout dialog
        self.draw_message_dialog(str(result), title="Pedalboard Update")

    def draw_about_dialog(self, arg):
        facts = [
            ("Software", self.handler.get_software_version()),
            ("Build", self.handler.build_version),
            ("State", self.handler.SystemState),
            ("Temperature", self.handler.temperature),
            ("Throttled", self.handler.throttled),
        ]
        wifi_ip = self.handler.wifi_ip
        if wifi_ip:
            facts.append(("WiFi", wifi_ip))
        eth_ip = self.handler.ethernet_ip
        if eth_ip:
            facts.append(("Ethernet", eth_ip))
        self.pstack.push_panel(AboutDialog(self.pstack, facts))

    def draw_bank_menu(self, event):
        current_bank = self.handler.get_bank()
        items = [("None (All pedalboards)", self.handler.set_bank, None, current_bank is None)]
        for k, v in self.handler.get_banks().items():
            items.append((k, self.handler.set_bank, k, k == current_bank))
        self.draw_selection_menu(items, "Bank Select", auto_dismiss=True)

    def draw_audio_menu(self, event, widget):
        from plugins.audio_midi.panel import AudioMidiPanel

        panel = AudioMidiPanel(
            handler=self.handler,
            on_dismiss=lambda: self._dismiss_panel(AudioMidiPanel),
        )
        self.pstack.push_panel(panel)

    def _dismiss_panel(self, panel_cls: type) -> None:
        panel = self.pstack.find_panel_type(panel_cls)
        if panel is not None:
            self.pstack.pop_panel(panel)

    #
    # General
    #
    def cleanup(self):
        # Walk every input-accepting panel (dialogs, tuner, plugin panels, …)
        # so buried panels are destroyed too, not just the top-most one.
        while self.pstack.current is not None:
            self.pstack.pop_panel(self.pstack.current)
        if self.footswitch_panel in self.pstack.stack:
            self.pstack.pop_panel(self.footswitch_panel)
        if self.main_panel_pushed and self.main_panel in self.pstack.stack:
            self.pstack.pop_panel(self.main_panel)
        self.pstack.refresh()  # black screen; a no-op once frozen

    # Toolbar
    def update_wifi(self, wifi_status):
        if self.w_wifi is None:
            return
        if self.handler.wifi_manager.queue.pending_op_count() > 0:
            # Wall-clock spin so the rate is independent of the poll divisor.
            idx = int(time.monotonic() * WIFI_SPINNER_HZ) % len(self._wifi_frames)
            if idx != self._wifi_frame_idx:
                self._wifi_frame_idx = idx
                self.w_wifi.replace_img(self._wifi_frames[idx])
        else:
            self._wifi_frame_idx = -1
            self.w_wifi.replace_img(self._resolved_wifi_png(wifi_status))

    def _resolved_wifi_png(self, wifi_status):
        if util.DICT_GET(wifi_status, "hotspot_active"):
            img = "wifi_orange.png"
        elif util.DICT_GET(wifi_status, "wifi_connected"):
            img = "wifi_silver.png"
        else:
            img = "wifi_gray.png"
        return os.path.join(self.imagedir, img)

    def update_audio_midi_tile(self) -> None:
        # State-reflecting toolbar tile for the Audio & MIDI menu (mute /
        # transport-rolling). Mirrors update_wifi/​update_bypass: swap the
        # w_eq ImageWidget's surface for a procedural glyph from
        # uilib.glyphs.audio_midi_tile. No-op before draw_tools() runs (the
        # tile is created lazily on the first main-panel build).
        if self.w_eq is None:
            return
        from uilib.glyphs.audio_midi_tile import audio_midi_tile_glyph

        jm = self.handler.jack_mute
        muted = jm is not None and jm.is_muted()
        if muted:
            state = "muted"
        elif self.handler.metronome.enabled and self.handler.transport_rolling:
            state = "metronome"
        elif self.handler.transport_rolling:
            state = "rolling"
        else:
            state = "nominal"
        self.w_eq.replace_img(audio_midi_tile_glyph(state))

    def update_sync_mode(self, mode) -> None:
        # Repaint hook for the Audio & MIDI panel's Clock Source row. The
        # open AudioMidiPanel subscribes to the handler's sync_mode; no-op
        # when that panel isn't on the stack.
        from plugins.audio_midi.panel import AudioMidiPanel

        panel = self.pstack.find_panel_type(AudioMidiPanel)
        if panel is not None and isinstance(panel, AudioMidiPanel):
            panel.on_sync_mode_changed(mode)

    def update_bypass(self, bypass_left, bypass_right):
        if self.w_power is None:
            return
        if not bypass_left and not bypass_right:
            img = "power_green.png"
        elif not bypass_left:
            img = "power_left.png"
        elif not bypass_right:
            img = "power_right.png"
        else:
            img = "power_gray.png"
        image_path = os.path.join(self.imagedir, img)
        self.w_power.replace_img(image_path)

    # Analog Assignments (Tweak, Expression Pedal, etc.)
    def draw_analog_assignments(self, controllers):
        # Position analog control bars to align exactly with the plugin grid
        # columns above them. Uses the same column pitch (TILE_W + CHANNEL) and
        # tile width (TILE_W) as GridPanel so the progress bars line up with
        # the plugin tiles left edge and width.
        minimum = 4 if self.handler.hardware.version >= 3 else 3
        num = max(minimum, len(controllers) + 1)
        pitch = TILE_W + CHANNEL
        height_per_control = 19

        # clean up previous control widgets
        for w in self.w_controls:
            w.destroy()
        self.w_controls = []
        self._icons_by_parameter.clear()

        y = 56  # vertical position on screen
        for i in range(0, num):
            x = i * pitch
            k = None
            v = None
            for key, value in controllers.items():
                id = util.DICT_GET(value, Token.ID)
                if id is not None and int(id) == i:
                    k = key
                    v = value
                    break

            # Look up the actual control instance for progress bar tracking
            analog_control = None
            for ac in self.handler.hardware.analog_controls + self.handler.hardware.encoders:
                if ac.id == i and ac.type != ControlType.NAV:
                    analog_control = ac
                    break

            # Substitute BlendMode object if this control is the blend mode input
            icon_object = analog_control
            if (
                analog_control is not None
                and self.handler.active_blend_mode
                and analog_control.id == self.handler.active_blend_mode.config.get("input_id", 0)
            ):
                icon_object = self.handler.active_blend_mode

            if k is None:
                # Non-mapped control
                name = "none"
                control_type = (
                    ControlType.EXPRESSION if i == 0 else ControlType.KNOB
                )  # HACK cuz we don't know type of unmapped
                subtitle = (
                    "Expression pedal (unassigned)" if control_type == ControlType.EXPRESSION else "Knob (unassigned)"
                )
                color = accent_color_for(None)
                text_color = color
                control_label_fn = None
                control_param = None
            else:
                # Mapped control or Volume
                control_type = util.DICT_GET(v, Token.TYPE)
                control_label_fn = None
                control_param = None
                if control_type == ControlType.VOLUME:
                    name = "volume"
                    subtitle = "Output volume"
                    control_type = ControlType.KNOB
                    color = TILE_DEFAULT_COLOR
                    text_color = color
                else:
                    port_name = util.DICT_GET(v, "port_name")
                    if port_name:
                        midi_cc = util.DICT_GET(v, "midi_cc")
                        subtitle = f"{port_name}:{midi_cc} (external MIDI)"
                        name = self.shorten_name(f"{port_name}:{midi_cc}", CONTROL_TEXT_W)
                        color = TILE_DEFAULT_COLOR
                        text_color = (180, 180, 255)  # light blue = external routing
                    else:
                        control_param = analog_control.parameter if analog_control is not None else None
                        control_label_fn = self._control_label_fn(control_param)
                        if control_param is None:
                            subtitle = k.split(":")[1]
                            name = self.shorten_name(subtitle, CONTROL_TEXT_W)
                        else:
                            subtitle = self._control_subtitle(control_param)
                            name = self._param_label(control_param)
                            if control_label_fn is None:
                                name = self.shorten_name(name, CONTROL_TEXT_W)
                        color = util.DICT_GET(v, Token.COLOR)
                        if color is None:
                            category = util.DICT_GET(v, Token.CATEGORY)
                            text_color = accent_color_for(category)
                            color = TILE_DEFAULT_COLOR
                        else:
                            text_color = color

            blend_initial_progress = None
            if isinstance(icon_object, BlendMode):
                text_color = TILE_DEFAULT_COLOR
                color = TILE_DEFAULT_COLOR
                # Initialize label and progress bar from the current input position.
                ic = icon_object.input_controller
                input_ctrl = ic.controlled_input if ic is not None else None
                if ic is not None and input_ctrl is not None:
                    position = ic.normalized_position()
                    blend_initial_progress = position
                    stops = ic.stops
                    closest_stop = min(stops, key=lambda s: abs(s.position - position))
                    snapshot_name = self.handler.current.presets.get(closest_stop.snapshot_index, "")
                    if snapshot_name:
                        name = snapshot_name
                        subtitle = f"Blend: {snapshot_name}"

            w = None
            if control_type == ControlType.KNOB:
                w = Icon(
                    box=Box.xywh(x, y, TILE_W, height_per_control),
                    text=name,
                    text_color=text_color,
                    parent=self.main_panel,
                    outline=0,
                    object=icon_object,
                    subtitle=subtitle,
                )
                w.set_foreground(color)
                w.add_knob()
                if blend_initial_progress is not None:
                    w.set_progress(blend_initial_progress)
                self.w_controls.append(w)
            elif control_type == ControlType.EXPRESSION:
                w = Icon(
                    box=Box.xywh(x, y, TILE_W, height_per_control),
                    text=name,
                    text_color=text_color,
                    parent=self.main_panel,
                    outline=0,
                    object=icon_object,
                    subtitle=subtitle,
                )
                w.set_foreground(color)
                w.add_pedal()
                if blend_initial_progress is not None:
                    w.set_progress(blend_initial_progress)
                self.w_controls.append(w)

            # Live-value labels (transport's ♩=120, Playing/Stopped) track the
            # param: the icon subscribes and re-renders its text on value echo.
            if control_label_fn is not None and control_param is not None and w is not None:
                w.bind_label(control_param, control_label_fn)
            elif control_param is not None and w is not None and not isinstance(icon_object, BlendMode):
                self._icons_by_parameter[(control_param.instance_id, control_param.symbol)] = w

            # No control of ours backs this tile (an external pedal): follow the
            # parameter mod-host echoes instead.
            if k is not None and analog_control is None and w is not None:
                display_param = util.DICT_GET(v, Token.PARAMETER)
                if display_param is not None:
                    w.bind_progress(display_param)

        # Rebuild path: widget create/destroy above marks regions dirty, but
        # the LCD push only fires on a refresh. Called standalone from
        # _rebind_pedalboard (midi-learn of an encoder), where there's no
        # enclosing draw_main_panel to refresh for us.
        self.main_panel.refresh()

    def draw_info_message(self, text):
        if self.w_info_msg is None:
            self.w_info_msg = TextWidget(
                box=Box.xywh(0, 0, 0, 0), text="", parent=self.main_panel, outline=0, sel_width=0
            )
        else:
            self.w_info_msg.set_text(text)

    # Plugins

    def shorten_name(self, name, width):
        text = ""
        for x in name.lower().replace("=", "").replace("_", "").replace("/", "").replace(" ", ""):
            test = text + x
            tw, _ = get_text_size(test, self.small_font)
            if tw >= width:
                break
            text = test
        return text

    def _control_label_fn(self, param: Parameter | None) -> Callable[[Parameter], str] | None:
        """Look up a parameter's plugin and return the plugin's control_label_fn, if any."""
        if param is None or self.current is None:
            return None
        plugin = self.current.pedalboard.find_plugin(param.instance_id) if param.instance_id else None
        if plugin is None:
            return None
        return plugin.customization.control_label_fn

    def _param_label(self, param: Parameter) -> str:
        fn = self._control_label_fn(param)
        return fn(param) if fn is not None else self._param_name(param)

    @staticmethod
    def _param_name(param: Parameter) -> str:
        return "none" if param.unused else param.name

    @staticmethod
    def _control_subtitle(param: Parameter) -> str:
        return f"{param.name} (unused)" if param.unused else param.name

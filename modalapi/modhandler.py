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

from pistomp.handler import Handler
from pistomp.audiocard import Audiocard
from modalapi.sync import SyncMode, SyncModeSetter

import bisect
import datetime
import json
import logging
import os
import shutil
import time
import pistomp.httpclient as req
from pistomp.httpclient import Response
import subprocess
import sys
from collections import namedtuple
from collections.abc import Callable
from dataclasses import replace
import functools
from functools import cached_property
from typing import cast, Any

import common.token as Token
import common.util as util
from common.contexts import (
    BindingDecl,
    BlendEffect,
    CallbackEffect,
    ContextKind,
    ContextLayer,
    ContextRef,
    ContextStack,
    ControlClass,
    ControlRef,
    EventKind,
    MidiCcEffect,
    ParamEffect,
    PedalboardEffect,
    PresetEffect,
    RawMidiCcEffect,
    RelayEffect,
    TapTempoEffect,
)
from common.parameter import BYPASS_SYMBOL, Parameter, PortInfo, Symbol, Type
from common.param_source import ParamSink
from common.parameter_editing import EditContext, ParameterSteps, effective_multiplier
from modalapi.plugin import Plugin
from blend.input_controller import InputController
import modalapi.pedalboard as Pedalboard
from modalapi.pedalboard import BPM_SYMBOL, BPB_SYMBOL, ROLLING_SYMBOL
import modalapi.usb as usb
import modalapi.wifi as Wifi
import modalapi.bluetooth as Bluetooth

# Importing the plugins package runs every plugin module's register() — this is
# the explicit, deterministic load of the customization registry. lookup is then
# injected into Pedalboard as its Customizer.
from plugins.base import PluginPanel
from plugins.customization import lookup as plugin_lookup
from plugins.customization import patch_extra_data
import modalapi.external_midi as ExternalMidi
from modalapi.ethernet import EthernetManager
from modalapi.jack_mute import JackMute
from modalapi.patch_names import PATCH_NAMES_DIR
from pistomp.lcd320x240 import Lcd
from uilib.menu import row_label
from pistomp.hardware import Hardware
import pistomp.settings as Settings
from blend.snapshot import SnapshotManager
from modalapi.edit_actions import Action, EditActions
from modalapi.equalizer_plugin import (
    EQUALIZER_INSTANCE_ID,
    EQUALIZER_URI,
    build_equalizer_plugin,
    remember_as_saved,
)
from modalapi.edited_state import EditedFlags
from modalapi.websocket_bridge import AsyncWebSocketBridge
from modalapi.ws_protocol import (
    coalesce_param_sets,
    parse_message,
    LoadingEndMessage,
    LoadingStartMessage,
    PedalboardEditedMessage,
    PedalSnapshotMessage,
    SnapshotEditedMessage,
    PluginBypassMessage,
    TransportMessage,
    RecordingStateMessage,
    RecordingErrorMessage,
    AddPluginMessage,
    PatchSetMessage,
    RemovePluginMessage,
    ConnectMessage,
    DisconnectMessage,
    ParamSetMessage,
    MidiMapMessage,
    WebSocketMessage,
)
from modalapi.pedalboard_monitor import FileChangeMonitor, read_pedalboard_bundle
import pistomp.config as config
from pistomp.analogmidicontrol import AnalogMidiControl
from pistomp.controller import ControlType, Controller
from modalapi.file_loads import FileLoads
from modalapi.user_files import FileProperty, OnListed, UserFileLister
from modalapi.version_check import DpkgDriftCheck

from pistomp.controller_manager import ControllerManager
from pistomp.current import Current
from pistomp.encoder_controller import (
    ENCODER_FALLBACK_DEFAULT,
    EncoderController,
    encoder_key as _encoder_key,
)
from pistomp.footswitch import Footswitch
from pistomp.footswitch_chords import FootswitchChords
from pistomp.input.event import (
    AnalogEvent,
    ControllerEvent,
    EncoderEvent,
    SwitchEvent,
    SwitchEventKind,
)
from pistomp.tuner import TunerBackend, TunerClient, TunerPanel
from pistomp.inputmeter.client import InputMeterClient
from pistomp.equalizer.service import Equalizer
from pistomp.metronome.service import Metronome
from rtmidi.midiconstants import CONTROL_CHANGE
from pathlib import Path

# Front-loaded: mod-ui usually binds its port within ~300ms of us first asking, so the
# common case costs one short sleep. Tail covers a slow LV2 scan. 4s total, 6 attempts.
STARTUP_REST_BACKOFF_S = (0.25, 0.25, 0.5, 1.0, 2.0)


class LongpressCcKey(namedtuple("LongpressCcKey", ["channel", "cc"])):
    """(channel, cc) identity for a raw-CC longpress row; tracks what value to
    send next. mod-ui's echo reconciles the learned plugin."""


class Modhandler(Handler):
    __single = None

    def __init__(self, audiocard: Audiocard, homedir, data_dir="/home/pistomp/data"):
        logging.info("Init modhandler")
        if Modhandler.__single:
            raise RuntimeError("Attempt to create second Modhandler singleton", Modhandler.__single)
        Modhandler.__single = self

        self.audiocard = audiocard

        self.homedir = homedir
        self.username = "pistomp"
        self.root_uri = "http://localhost:80/"
        self.settings = Settings.Settings()
        self.software_version = None
        self.build_version = "User build"
        self.build_file = "/home/pistomp/.osbuild"

        # background task(s)
        self._drift_check = DpkgDriftCheck()

        self.pedalboards = {}
        self.pedalboard_list = []  # TODO LAME to have two lists
        self.plugin_dict = {}

        # Unbound encoders own no value; the handler (the emitter) keeps their
        # MIDI-learn fallback CC, keyed by "channel:CC" so it persists across
        # pedalboard loads and any encoder mapped to the same CC.
        self._encoder_fallback: dict[str, int] = {}

        self.wifi_status: Wifi.WifiStatus = {}
        self.bluetooth_status: Bluetooth.BtStatus = {}
        self.SystemState = "unknown"
        self.throttled = "unknown"
        self.temperature = "unknown"
        self.bypass_left = False
        self.bypass_right = False

        self._current: Current | None = None
        self.edited = EditedFlags()
        self._lcd: Lcd | None = None
        self._hardware: Hardware | None = None

        # Stores snapshot index from loading_end until pedalboard change is detected
        self.next_pedalboard_preset_index = None

        # Bypass values from the connect dump (loading_start … loading_end); keyed by
        # instance_id.  Applied after the new board loads when the dump and the
        # last.json reload land in the same poll tick.
        self._pending_dump_bypass: dict[str, bool] = {}
        self._pending_dump_patch: dict[tuple[str, str], PatchSetMessage] = {}

        # Backup
        self.backup_file = "pistomp_backup.zip"
        self.data_dir = data_dir
        self._restoring = False

        # Banks
        self.banks_file = os.path.join(self.data_dir, "banks.json")
        self.banks = {}
        self.current_bank = None

        self.last_json_monitor = FileChangeMonitor(os.path.join(self.data_dir, "last.json"))
        self.banks_monitor = FileChangeMonitor(self.banks_file)

        # Clock source (Ableton Link / MIDI slave / Internal). mod-ui is the
        # single writer; this field is only updated from the transport echo
        # (and the optimistic mirror in set_sync_mode).
        self.sync_mode: SyncMode = SyncMode.INTERNAL
        self.transport_rolling: bool = False  # last transport echo's "rolling" flag
        self._sync_setter = SyncModeSetter(self.root_uri, self._rest_post)
        self.recording = False
        self.edit_actions = EditActions(self.root_uri, self._rest_post, on_error=lambda text: self.lcd.draw_message_dialog(text))
        self._rebuild_on_load = False
        self._revert_snapshot_name: str | None = None
        self._user_files = UserFileLister(self.root_uri)

        self.wifi_manager = Wifi.WifiManager(on_status_change=self._on_wifi_status_change)
        self.bluetooth_manager = Bluetooth.BluetoothManager(on_status_change=self._on_bluetooth_status_change)
        self.ethernet_manager = EthernetManager()

        # WebSocket bridge for MOD-UI communication
        self.ws_bridge = AsyncWebSocketBridge(ws_url="ws://localhost:80/websocket")
        self._file_loads = FileLoads(self.ws_bridge)
        self.ws_bridge.start()
        logging.info("WebSocket bridge started")

        # Suppress outbound WebSocket messages while a pedalboard change is in flight.
        self._is_pedalboard_loading = False

        # Tuner state
        self._tuner_backend_factory: Callable[[int], TunerBackend] = self._jack_tuner
        self._tuner_muted: bool = False

        self.metronome = Metronome(self.settings, on_change=self._on_metronome_change)
        self.equalizer = Equalizer(self.settings)
        self.equalizer_plugin: Plugin = build_equalizer_plugin(
            self.equalizer.values, enabled=self.equalizer.enabled, customization=plugin_lookup(EQUALIZER_URI)
        )
        self.jack_mute = JackMute(self.equalizer, self.metronome)
        self._input_meter: InputMeterClient | None = None

        # Callback function map.  Key is the user specified name, value is function from this handler
        # Used for calling handler callbacks pointed to by names which may be user set in the config file
        self.callbacks = {
            "set_mod_tap_tempo": self.set_mod_tap_tempo,
            "next_snapshot": self.preset_incr_and_change,
            "previous_snapshot": self.preset_decr_and_change,
            "toggle_bypass": self.system_toggle_bypass,
            "toggle_tap_tempo_enable": self.toggle_tap_tempo_enable,
            "toggle_tuner_enable": self.toggle_tuner_enable,
            "toggle_metronome_enable": self.metronome.toggle,
            "toggle_recording": self.toggle_recording,
            "next_pedalboard": self.next_pedalboard,
            "previous_pedalboard": self.previous_pedalboard,
        }

        # External MIDI device synchronization
        self.external_midi = ExternalMidi.ExternalMidiManager()

        # Blend mode manager - multiple blend snapshots per pedalboard
        self.blend_modes: dict[str, Any] = {}  # {snapshot_name: BlendMode}
        self.active_blend_mode: Any | None = None  # Currently active blend mode
        self._blend_layer = ContextLayer(ref=ContextRef(kind=ContextKind.BLEND))

        # Footswitch longpress/chord resolver (rebuilt on pedalboard change)
        self.chord_helper = FootswitchChords()

        # First raw-CC longpress sends 127; alternates thereafter.
        self._longpress_cc_state: dict[LongpressCcKey, bool] = {}

    def cleanup(self):
        if self._tuner_muted:
            self.audiocard.set_output_muted(False)
            self._tuner_muted = False
        if self._lcd is not None:
            self._lcd.cleanup()
        if self._hardware is not None:
            self._hardware.cleanup()
        self.external_midi.close()
        self.metronome.stop()
        self.equalizer.stop()
        if self._input_meter is not None:
            self._input_meter.stop()
            self._input_meter = None
        self.ws_bridge.stop()
        logging.info("WebSocket bridge stopped")
        self.ethernet_manager.shutdown()
        self.bluetooth_manager.shutdown()

    def _rest_get(self, url: str) -> Response | None:
        try:
            return req.get(url)
        except Exception as e:
            logging.error("REST GET failed: %s %s" % (url, e))
            return None

    def _rest_get_with_retry(self, url: str) -> Response | None:
        """Poll a GET until mod-ui answers. Startup only — this blocks, so it must
        never run once the 10ms loop is live."""
        for attempt, delay in enumerate(STARTUP_REST_BACKOFF_S, start=1):
            resp = self._rest_get(url)
            if resp is not None and resp.status_code == 200:
                return resp
            logging.info("mod-ui not ready, retrying (%d/%d) in %ss...", attempt, len(STARTUP_REST_BACKOFF_S), delay)
            time.sleep(delay)
        return self._rest_get(url)

    def _rest_post(self, url: str, *, json=None, data=None) -> Response | None:
        try:
            return req.post(url, json=json, data=data)
        except Exception as e:
            logging.error("REST POST failed: %s %s" % (url, e))
            return None

    def add_hardware(self, hardware):
        self._hardware = hardware
        hardware.external_midi = self.external_midi
        self._controller_manager = ControllerManager(hardware, Path(self.data_dir) / PATCH_NAMES_DIR)
        self.bind_volume_encoder()
        hardware.register_sink(self)

    def bind_volume_encoder(self):
        """Bind the volume-typed encoder to an audio Parameter so it has the
        right range and quantization. Routing of value changes to the audio
        card happens in `handle()`, not via a callback."""
        if self.hardware is None:
            return
        master = self.audiocard.MASTER
        if master is None:  # card exposes no master mixer control (e.g. hifiberry)
            return
        for enc in self.hardware.encoders:
            if enc.type != ControlType.VOLUME or not isinstance(enc, EncoderController):
                continue
            value = self.audiocard.get_volume_parameter(master)
            info = PortInfo(
                name="Output Volume",
                symbol=Symbol(master),
                ranges={"minimum": -25.75, "maximum": 6.0},
            )
            volume_param = Parameter(info, value, None)
            volume_param.unit_symbol = "dB"
            enc.bind_to_parameter(volume_param)
            logging.info(f"Bound volume encoder to audio parameter: {volume_param.name}")
            break

    # ── InputSink: default dispatch for v3 controllers ───────────────

    def handle(self, event: ControllerEvent) -> bool:
        """Default sink. The LCD gets first crack (panels can intercept);
        blend mode gets second crack (resolved against the effective table, so
        a co-located pedalboard MIDI binding is shadowed visibly rather than
        silently starved); if neither consumes, dispatch by event type.
        Returns True if handled."""
        if self._lcd is not None and self._lcd.handle(event):
            return True
        if self._fire_blend_row(event):
            return True
        match event:
            case EncoderEvent():
                return self._handle_encoder(event)
            case AnalogEvent():
                return self._handle_analog(event)
            case SwitchEvent():
                return self._handle_switch(event)
        return False

    def _fire_blend_row(self, event: ControllerEvent) -> bool:
        """Resolve the effective table (pedalboard + blend layers) for this
        control; fire only if the winner is a BlendEffect. A pedalboard row
        winning (or no row at all) falls through to the legacy dispatch below,
        unchanged."""
        if not isinstance(event, (AnalogEvent, EncoderEvent)):
            return False
        c = event.controller
        if c.midi_CC is None:
            return False
        control = ControlRef(cls=ControlClass.ANALOG, id=f"{c.midi_channel}:{c.midi_CC}")
        stack = ContextStack(layers=[*self._controller_manager.effective_table.layers, self._blend_layer])
        decl = stack.resolve(control, EventKind.ROTATE)
        if decl is None or not isinstance(decl.effects[0], BlendEffect):
            return False
        input_controller = decl.effects[0].input_controller
        assert isinstance(input_controller, InputController)
        return input_controller.handle_event(event)

    def _rebuild_blend_layer(self) -> None:
        """Recompute the BLEND context layer from the currently active blend
        mode's live attachment. Called after activate()/deactivate()."""
        layer = ContextLayer(ref=ContextRef(kind=ContextKind.BLEND))
        active = self.active_blend_mode
        input_controller = active.input_controller if active is not None else None
        controlled = input_controller.controlled_input if input_controller is not None else None
        if controlled is not None and controlled.midi_CC is not None:
            layer.add(
                BindingDecl(
                    control=ControlRef(cls=ControlClass.ANALOG, id=f"{controlled.midi_channel}:{controlled.midi_CC}"),
                    event_kind=EventKind.ROTATE,
                    effects=(BlendEffect(input_controller=input_controller),),
                    context=layer.ref,
                )
            )
        self._blend_layer = layer

    def _handle_encoder(self, event: EncoderEvent) -> bool:
        c = event.controller
        assert isinstance(c, EncoderController)
        # NAV rotation is consumed by the panel stack in lcd.handle() upstream, so
        # anything reaching here is a tweak/volume encoder the panel didn't take.
        # Volume encoder bypasses the mod-host commit path — there is no
        # backing plugin parameter, just the audio card.
        delta = int(round(event.rotations * effective_multiplier(event.multiplier, c.parameter)))

        if c.type == ControlType.VOLUME and c.parameter is not None:
            new_value = ParameterSteps.for_parameter(c.parameter).move(delta)
            c.parameter.commit(new_value, self._sink_for(c.parameter))
            context = EditContext(c.parameter, lambda p, value: self.audio_parameter_commit(p.symbol, value))
            d = self.lcd.open_audio_parameter_dialog(context)
            if d is not None:
                d.update_value(c.parameter.value)
            return True

        # Resolve the binding row for badge shadow_state (side effect), even
        # though the effect type no longer branches the encoder-turn response.
        if c.midi_CC is not None:
            self.effective_table.resolve(
                ControlRef(cls=ControlClass.ANALOG, id=f"{c.midi_channel}:{c.midi_CC}"),
                EventKind.ROTATE,
            )
        if c.parameter is not None:
            # One transport per bound turn: the sink (CC to mod-host for a mapped
            # encoder, the WebSocket for :bpm) owns the send.
            new_value = ParameterSteps.for_parameter(c.parameter).move(delta)
            c.parameter.commit(new_value, self._sink_for(c.parameter))
            context = EditContext(
                c.parameter,
                self.parameter_value_commit,
                grid_range=(c.parameter.minimum, c.parameter.maximum),
            )
            self.lcd.display_parameter_value(context, c.parameter.value)
            return True

        # Unbound: no sink, no row. This fallback CC is the only way mod-ui sees
        # the encoder to MIDI-learn it. Emission is hardware-level, below the
        # table (see input/README.md).
        self._emit_midi(c, self._advance_encoder_fallback(c, delta))
        return True

    def encoder_fallback(self, controller: EncoderController) -> int:
        """The unbound MIDI-learn fallback CC for an encoder, seeded at midpoint
        so a fresh tweak reads 50%. Owned here, not on the encoder."""
        return self._encoder_fallback.get(_encoder_key(controller), ENCODER_FALLBACK_DEFAULT)

    def _advance_encoder_fallback(self, controller: EncoderController, delta: int) -> int:
        value = max(0, min(127, self.encoder_fallback(controller) + delta))
        self._encoder_fallback[_encoder_key(controller)] = value
        return value

    def _handle_analog(self, event: AnalogEvent) -> bool:
        control = event.controller
        assert isinstance(control, AnalogMidiControl)
        param = control.parameter
        if (
            param is None
            or self._current is None
            or self._current.control_for(param) is not control
            or self.hardware.is_external(control)
        ):
            # Unbound or externally-routed: the raw CC is the whole story — the
            # external port or MIDI-learn is the only transport.
            self._emit_midi(control, event.midi_value)
            return True
        steps = ParameterSteps.for_parameter(param)
        value = util.from_normalized(event.midi_value / 127.0, param.minimum, param.maximum, param.is_logarithmic)
        steps.set_value(value)
        param.commit(steps.value, self._sink_for(param))
        return True

    def _handle_switch(self, event: SwitchEvent) -> bool:
        controller = event.controller
        if isinstance(controller, EncoderController):
            # Encoder click/long-click was already offered to the selected widget
            # via lcd.handle() upstream. A longpress the panel didn't consume runs
            # the encoder's configured callback (e.g. tweak next/previous_snapshot),
            # resolved against the effective table — the longpress row built by
            # ControllerManager._bind_encoder_longpress.
            if event.kind == SwitchEventKind.LONGPRESS and controller.midi_CC is not None:
                key = f"{controller.midi_channel}:{controller.midi_CC}"
                winner = self.effective_table.resolve(ControlRef(cls=ControlClass.ANALOG, id=key), EventKind.LONGPRESS)
                if winner is not None:
                    self._fire_row(winner, event)
            return True
        if isinstance(controller, Footswitch):
            return self._handle_footswitch(controller, event.kind, event.timestamp)
        return False

    def _handle_footswitch(self, fs: Footswitch, kind: SwitchEventKind, timestamp: float) -> bool:
        """Table-resolved footswitch dispatch. The short-press action and the
        relay longpress are both binding rows; a longpress with no row is the
        chord-helper exception (see pistomp/input/README.md). Replaces the base
        Handler._handle_footswitch imperative if-chain."""
        if kind == SwitchEventKind.LONGPRESS:
            key = fs.dispatch_key
            winner = self.effective_table.resolve(ControlRef(cls=ControlClass.FOOTSWITCH, id=key), EventKind.LONGPRESS)
            if winner is not None:
                self._fire_row(winner, SwitchEvent(controller=fs, kind=kind, timestamp=timestamp))
                return True
            # No LONGPRESS row — chord longpress (the exception, stays as code)
            self._fire_longpress_groups(fs)
            return True

        # Short press
        key = fs.dispatch_key
        winner = self.effective_table.resolve(ControlRef(cls=ControlClass.FOOTSWITCH, id=key), EventKind.PRESS)
        if winner is not None:
            self._fire_row(winner, SwitchEvent(controller=fs, kind=kind, timestamp=timestamp))
            return True
        # No row — unbound footswitch, nothing to do
        return True

    def _fire_row(self, decl: BindingDecl, event: ControllerEvent) -> bool:
        """Handler-level effect firing. The panel-local path is dispatch.fire
        (EncoderEvent only, PanelOps); this is the handler-level analogue that
        owns SwitchEvent-threaded effects and the relay/taptempo/preset/CC
        side effects that reach Hardware state not exposed to pistomp/input."""
        fs = event.controller if isinstance(event.controller, Footswitch) else None
        for effect in decl.effects:
            match effect:
                case CallbackEffect(name=name):
                    cb = self.get_callback(name)
                    if cb:
                        cb()
                case PresetEffect(direction=direction):
                    if direction == "UP":
                        self.preset_incr_and_change()
                    elif direction == "DOWN":
                        self.preset_decr_and_change()
                    else:
                        self.preset_set_and_change(int(direction))
                case TapTempoEffect():
                    if fs is not None and fs.taptempo is not None and fs.taptempo.is_enabled():
                        fs.taptempo.stamp(event.timestamp if isinstance(event, SwitchEvent) else 0.0)
                case MidiCcEffect(cc_ref=cc_ref, toggle=toggle):
                    if not isinstance(cc_ref, str):
                        continue
                    controller = self.hardware.controllers.get(cc_ref)
                    if isinstance(controller, Footswitch):
                        if toggle:
                            controller.toggled = not controller.toggled
                            controller.set_led(controller.toggled)
                            self._emit_midi(controller, 127 if controller.toggled else 0)
                        if controller.parameter is not None:
                            controller.parameter.preview(controller.value_for(controller.toggled))
                        self.update_lcd_fs(footswitch=controller)
                case ParamEffect():
                    # Footswitch PRESS with a bound plugin param. "on" polarity
                    # differs by param: :bypass "on" is not-bypassed (0), a plain
                    # toggle "on" is the max end — value_for encodes both, the
                    # inverse of Footswitch.set_value. The MIDI CC carries the
                    # change to mod-host.
                    if fs is not None:
                        new_toggled = not fs.toggled
                        fs.toggled = new_toggled
                        fs.set_led(new_toggled)
                        if fs.midi_CC is not None:
                            self._emit_midi(fs, 127 if new_toggled else 0)
                        if fs.parameter is not None:
                            fs.parameter.preview(fs.value_for(new_toggled))
                        self.update_lcd_fs(footswitch=fs)
                case RelayEffect():
                    if fs is not None:
                        new_toggled = not fs.toggled
                        fs.toggled = new_toggled
                        fs.toggle_relays(new_toggled)
                        fs.set_led(new_toggled)
                        self.update_lcd_fs()
                case RawMidiCcEffect(channel=ch, cc=cc):
                    key = LongpressCcKey(channel=ch, cc=cc)
                    on = self._longpress_cc_state[key] = not self._longpress_cc_state.get(key, False)
                    self._emit_raw_cc(ch, cc, 127 if on else 0)
                case PedalboardEffect(direction=direction):
                    if direction == "DOWN":
                        self.previous_pedalboard()
                    else:
                        self.next_pedalboard()
        return decl.consume

    def _emit_raw_cc(self, channel: int, cc: int, value: int) -> None:
        """Send a CC with no owning controller, bypassing _emit_midi's
        controller.midi_CC guard; virtual out only."""
        self.hardware.midiout.send_message([channel | CONTROL_CHANGE, cc, int(value)])

    def _emit_midi(self, controller, midi_value: int) -> None:
        """Send a CC. Tries the external port if routed; falls back to virtual."""
        if controller.midi_CC is None:
            return
        cc = [controller.midi_channel | CONTROL_CHANGE, controller.midi_CC, int(midi_value)]
        port_name = self.hardware.external_port_name(controller)
        if port_name is not None and self.external_midi is not None:
            if self.external_midi.send_raw(port_name, cc):
                return
        self.hardware.midiout.send_message(cc)

    def add_lcd(self, lcd):
        self._lcd = lcd

    @property
    def lcd(self):
        assert self._lcd is not None, "LCD has not been initialized"
        return self._lcd

    def open_parameter_dialog(self, parameter: Parameter | EditContext) -> None:
        context = parameter if isinstance(parameter, EditContext) else EditContext(parameter, self.parameter_ui_value_commit)
        self.lcd.open_parameter_editor(context)

    def open_parameter_submenu(self, plugin: Plugin, rows: tuple[tuple[str, Symbol], ...], title: str) -> None:
        self.lcd.draw_symbol_menu(plugin, rows, title)

    def open_file_picker(self, plugin: Plugin, prop: FileProperty) -> None:
        self.lcd.draw_file_picker(plugin, prop)

    def list_user_files(self, file_types: tuple[str, ...], on_done: OnListed) -> None:
        self._user_files.request(file_types, on_done)

    def load_plugin_file(self, plugin: Plugin, property_uri: str, path: str) -> bool:
        if self._is_pedalboard_loading:
            return False
        if not self._file_loads.request(plugin, property_uri, path):
            return False
        # mod-ui echoes a patch_set to every socket but the sender's.
        plugin.set_file_path(property_uri, path)
        return True

    def _report_failed_file_loads(self) -> None:
        for instance_id, property_uri, path in self._file_loads.poll():
            plugin = self.current.pedalboard.find_plugin(instance_id)
            if plugin is not None:
                plugin.set_file_path(property_uri, "")
                self.lcd.draw_file_load_error(path)

    def open_audio_parameter_dialog(self, parameter: Parameter, commit_callback: Callable[[str, float], None]) -> None:
        context = EditContext(parameter, lambda p, value: commit_callback(p.symbol, value))
        self.lcd.open_audio_parameter_dialog(context)

    def poll_controls(self):
        if self.hardware:
            self.hardware.poll_controls()
        self.chord_helper.poll()

    def poll_indicators(self):
        if self._input_meter is not None:
            self.hardware.show_input_peaks(self._input_meter.read(), time.monotonic())
        if self._lcd is not None:
            self.lcd.refresh_footswitch_leds()

    def _apply_recording_state(self, recording: bool) -> None:
        self.recording = recording
        if self._hardware is None:
            return
        now = time.monotonic()
        for fs in self.hardware.footswitches:
            if fs.recording_overlay is not None:
                fs.recording_overlay.set_state(recording, now)
        if self._lcd is not None:
            self.lcd.update_footswitches()
            self.lcd.refresh_footswitch_leds()

    def poll_wifi(self):
        self.wifi_manager.poll()
        if self._lcd is not None and self.lcd.wifi_menu is not None:
            self.lcd.wifi_menu.tick()

    def poll_bluetooth(self):
        lcd = self._lcd
        if lcd is None:
            self.bluetooth_manager.poll(visible=False)
            return
        self.bluetooth_manager.poll(visible=lcd.wifi_menu.showing or lcd.bluetooth_menu.showing)
        lcd.bluetooth_menu.tick()

    def poll_ethernet(self):
        if self._lcd is None:
            return
        self.ethernet_manager.watch_link(self.lcd.ethernet_menu.showing)
        if self.ethernet_manager.drain_changed():
            # Carrier or service-active flipped: rebuild the wifi root menu so the
            # wired row appears/disappears, and re-render the ethernet sub-screen
            # (or pop it + surface the disconnect dialog).
            if self.lcd.wifi_menu is not None:
                self.lcd.wifi_menu.notify_status_change()
            self.lcd.ethernet_menu.notify_change()
        else:
            # Periodic tick: refresh xrun counters while the sub-screen is open.
            self.lcd.ethernet_menu.tick()

    def _on_wifi_status_change(self, status):
        self.wifi_status = status
        if self._lcd is not None:
            self.lcd.update_wifi(status)
            if self.lcd.wifi_menu is not None:
                self.lcd.wifi_menu.notify_status_change()

    def _on_bluetooth_status_change(self, status):
        self.bluetooth_status = status
        if self._lcd is not None:
            # The wifi root menu carries the Bluetooth row, so it repaints too.
            if self.lcd.wifi_menu is not None:
                self.lcd.wifi_menu.notify_status_change()
            if self.lcd.bluetooth_menu is not None:
                self.lcd.bluetooth_menu.notify_status_change()

    def poll_system_info(self):
        # Get the system state from the systemd service
        try:
            output = subprocess.check_output(["systemctl", "show", "-p", "SystemState"])
            if output:
                # Parse the output to extract the SystemState value
                # Output format is typically: SystemState=running
                system_state_line = output.decode().strip()
                if "=" in system_state_line:
                    self.SystemState = system_state_line.split("=", 1)[1]
                else:
                    self.SystemState = system_state_line
                logging.debug("System State: %s" % self.SystemState)
        except subprocess.CalledProcessError as e:
            logging.error("Failed to get system state: %s" % e)
            self.SystemState = "unknown"
        except Exception as e:
            logging.error("Unexpected error getting system state: %s" % e)
            self.SystemState = "unknown"

        # Check for throttling
        try:
            output = subprocess.check_output(["vcgencmd", "get_throttled"])
            if output:
                # Parse the output to extract the throttled value
                # Output format is typically: throttled=0x0
                throttled_line = output.decode().strip()
                if "=" in throttled_line:
                    throttled_value = throttled_line.split("=", 1)[1]
                    self.throttled = throttled_value
                else:
                    self.throttled = throttled_line
                logging.debug("Throttled status: %s" % self.throttled)
        except subprocess.CalledProcessError as e:
            logging.error("Failed to get throttled status: %s" % e)
            self.throttled = "unknown"
        except Exception as e:
            logging.error("Unexpected error getting throttled status: %s" % e)
            self.throttled = "unknown"

        # Check temperature
        try:
            output = subprocess.check_output(["vcgencmd", "measure_temp"])
            if output:
                # Parse the output to extract the temperature value
                # Output format is typically: temp=45.2'C
                temp_line = output.decode().strip()
                if "=" in temp_line:
                    temp_value = temp_line.split("=", 1)[1]
                    self.temperature = temp_value
                else:
                    self.temperature = temp_line
                logging.debug("Temperature: %s" % self.temperature)
        except subprocess.CalledProcessError as e:
            logging.error("Failed to get temperature: %s" % e)
            self.temperature = "unknown"
        except Exception as e:
            logging.error("Unexpected error getting temperature: %s" % e)
            self.temperature = "unknown"

    def poll_lcd_updates(self):
        self._user_files.poll()
        self._report_failed_file_loads()
        if self.equalizer_plugin.is_bypassed() == self.equalizer.enabled:  # its program died
            self.equalizer_plugin.set_bypass(not self.equalizer.enabled)
        if self._lcd is not None:
            self._lcd.update_wifi(self.wifi_status)
            self._lcd.poll_updates()

    @property
    def lcd_poll_divisor(self) -> int:
        if self._lcd is None:
            return 8
        return self._lcd.poll_divisor

    def _poll_ws_reconnect(self) -> None:
        if self._is_pedalboard_loading:
            return

        if self.ws_bridge.get_reconnects_since_last_call() == 0:
            return

        if self.active_blend_mode is not None:
            self.active_blend_mode.sync_current_position()

    def _handle_blend_mode_snapshot_change(self, new_snapshot_index: int):
        """
        Handle blend mode activation/deactivation when snapshot changes.

        Args:
            new_snapshot_index: Index of the new snapshot being loaded
        """
        if not self.blend_modes or self._current is None:
            return

        new_snapshot_name = self.current.presets.get(new_snapshot_index)
        logging.debug(
            f"Snapshot change: index={new_snapshot_index}, name='{new_snapshot_name}', "
            f"active_blend={self.active_blend_mode.config.get('name') if self.active_blend_mode else None}"
        )

        # Deactivate current blend mode if switching away
        active = self.active_blend_mode
        if active:
            old_name = active.config.get("name")
            if old_name != new_snapshot_name:
                logging.info(f"Deactivating blend mode '{old_name}' (switching to '{new_snapshot_name}')")
                active.deactivate()
                self.active_blend_mode = None
                self._rebuild_blend_layer()
                self.lcd.draw_analog_assignments(self.current.analog_controllers)
            else:
                logging.debug(f"Staying on blend mode '{old_name}'")

        # Activate new blend mode if switching to a blend snapshot
        if new_snapshot_name in self.blend_modes:
            logging.info(f"Activating blend mode '{new_snapshot_name}'")
            new_active = self.blend_modes[new_snapshot_name]
            self.active_blend_mode = new_active
            try:
                # Check for snapshot changes immediately before activating
                # to ensure we have the latest stop data (user may have just saved a snapshot)
                new_active.check_for_snapshot_changes()
                new_active.activate()
                self._rebuild_blend_layer()
                self.lcd.draw_analog_assignments(self.current.analog_controllers)
            except Exception as e:
                logging.error(f"Failed to activate blend mode '{new_snapshot_name}': {e}")
                self.active_blend_mode = None
                self._rebuild_blend_layer()
        else:
            logging.debug(f"Snapshot '{new_snapshot_name}' is not a blend snapshot")

    def _handle_ws_message(self, msg: WebSocketMessage):
        """Handle incoming WebSocket message from MOD-UI."""
        if isinstance(msg, LoadingStartMessage):
            self._is_pedalboard_loading = True
            self._file_loads.clear()
            self._pending_dump_bypass.clear()
            self._pending_dump_patch.clear()
            cleared = self.ws_bridge.clear_queue()
            if cleared:
                logging.debug(f"Cleared {cleared} stale outbound messages on loading_start")

        elif isinstance(msg, LoadingEndMessage):
            # Sometimes mod-ui sends us -1 for preset index, but shows 0 anyway ("Default")
            self.next_pedalboard_preset_index = max(0, msg.snapshot_id)
            self._is_pedalboard_loading = False
            self.edit_actions.title = msg.title or None
            if self._rebuild_on_load:
                self._rebuild_on_load = False
                self.set_current_pedalboard(self.reload_pedalboard(self.current.pedalboard.bundle))
                self._return_to_reverted_snapshot()

        elif isinstance(msg, (PedalboardEditedMessage, SnapshotEditedMessage)):
            self.edited = self.edited.after(msg)
            if self._lcd is not None:
                self.lcd.draw_edited(self.edited)

        elif isinstance(msg, PedalSnapshotMessage):
            self._file_loads.drop_queued()
            if self.next_pedalboard_preset_index is not None:
                # Check if we're still on the same pedalboard (stale flag from previous load)
                mod_bundle = read_pedalboard_bundle(self.last_json_monitor.path)
                if mod_bundle and self._current is not None and mod_bundle == self._current.pedalboard.bundle:
                    # Same pedalboard - this is a new snapshot on current board, not a pre-switch
                    logging.debug(
                        f"WebSocket: Snapshot changed to {msg.snapshot_id} ({msg.snapshot_name}) - clearing stale pre-switch flag"
                    )
                    self.next_pedalboard_preset_index = None

                    if msg.snapshot_id not in self.current.presets:
                        self.current.presets[msg.snapshot_id] = msg.snapshot_name

                    self.current.preset_index = msg.snapshot_id
                    self._handle_blend_mode_snapshot_change(msg.snapshot_id)
                    self.lcd.draw_title()
                else:
                    # Different pedalboard pending - this is a legitimate pre-switch update
                    logging.debug(f"WebSocket: Pre-switch snapshot changed to {msg.snapshot_id}")
                    self.next_pedalboard_preset_index = msg.snapshot_id
            else:
                assert self._current is not None, "Received snapshot message but no current pedalboard is set"
                logging.debug(f"WebSocket: Snapshot changed to {msg.snapshot_id} ({msg.snapshot_name})")

                if msg.snapshot_id not in self.current.presets:
                    self.current.presets[msg.snapshot_id] = msg.snapshot_name

                self.current.preset_index = msg.snapshot_id
                self._handle_blend_mode_snapshot_change(msg.snapshot_id)
                self.lcd.draw_title()

        elif isinstance(msg, AddPluginMessage):
            # Buffer bypass for the connect-dump race (dump may drain before
            # last.json reload sets current).
            self._pending_dump_bypass[msg.instance] = msg.bypassed
            if self._current is not None:
                known = next(
                    (p for p in self.current.pedalboard.plugins if p.instance_id == msg.instance),
                    None,
                )
                if known:
                    if msg.instance_number is not None:
                        known.instance_number = msg.instance_number
                    logging.debug(f"WebSocket: Plugin {msg.instance} bypass -> {msg.bypassed}")
                    known.set_bypass(msg.bypassed)
                elif not self._is_pedalboard_loading:
                    # During a dump every plugin arrives as unknown; suppress
                    # REST + redraw and let the board reload handle them.
                    self._handle_dynamic_plugin_add(msg)

        elif isinstance(msg, PluginBypassMessage):
            if self._current is not None:
                for plugin in self.current.pedalboard.plugins:
                    if plugin.instance_id == msg.instance:
                        logging.debug(f"WebSocket: Plugin {msg.instance} bypass -> {msg.bypassed}")
                        plugin.set_bypass(msg.bypassed)
                        break

        elif isinstance(msg, RemovePluginMessage):
            if self._is_pedalboard_loading:
                logging.debug(f"WebSocket: remove {msg.instance} during load — suppressed")
            elif self._current is not None:
                before = len(self.current.pedalboard.plugins)
                self.current.pedalboard.plugins = [
                    p for p in self.current.pedalboard.plugins if p.instance_id != msg.instance
                ]
                if len(self.current.pedalboard.plugins) < before:
                    # Also purge any connections that referenced the removed plugin
                    iid = msg.instance
                    self.current.pedalboard.connections = [
                        c for c in self.current.pedalboard.connections if c.src.id != iid and c.dst.id != iid
                    ]
                    # Strip the removed instance from blend diff maps so the
                    # parameter_setter stops sending WS messages for it.
                    for blend in self.blend_modes.values():
                        for diff_map in blend.segment_diff_maps:
                            diff_map.pop(iid, None)
                    logging.info(f"WebSocket: Plugin {msg.instance} removed")
                    self._file_loads.forget(iid)
                    self.lcd.pstack.dismiss_panels_of(iid)
                    self.bind_current_pedalboard()
                    self.lcd.draw_main_panel()
                else:
                    logging.debug(f"WebSocket: remove {msg.instance} — not found in model")

        elif isinstance(msg, ConnectMessage):
            if self._is_pedalboard_loading:
                logging.debug(f"WebSocket: connect {msg.port_from} -> {msg.port_to} during load — suppressed")
            elif self._current is not None:
                self.current.pedalboard.add_connection(msg.port_from, msg.port_to)
                logging.info(f"WebSocket: Connected {msg.port_from} -> {msg.port_to}")
                self.lcd.draw_main_panel()

        elif isinstance(msg, DisconnectMessage):
            if self._is_pedalboard_loading:
                logging.debug(f"WebSocket: disconnect {msg.port_from} -> {msg.port_to} during load — suppressed")
            elif self._current is not None:
                self.current.pedalboard.remove_connection(msg.port_from, msg.port_to)
                logging.info(f"WebSocket: Disconnected {msg.port_from} -> {msg.port_to}")
                self.lcd.draw_main_panel()

        elif isinstance(msg, RecordingStateMessage):
            self._apply_recording_state(msg.recording)

        elif isinstance(msg, RecordingErrorMessage):
            logging.warning("mod-ui refused recording command: %s", msg.reason)

        elif isinstance(msg, TransportMessage):
            self.sync_mode = SyncMode.parse(msg.sync_mode)
            # Reflect the three transport values onto the pseudo-plugin so the
            # labels track even when the change originates elsewhere (Link,
            # MIDI slave, another HMI). :rolling's enum flips Playing/Stopped.
            if self._current is not None:
                # A remote reconcile: adopt mod-ui's values, publish nothing.
                # set_param_value routes through reconcile, not commit, so :bpm's
                # sink never fires back at the sender.
                tp = self.current.pedalboard.transport_plugin
                tp.set_param_value(BPB_SYMBOL, msg.beats_per_bar)
                tp.set_param_value(BPM_SYMBOL, msg.bpm)
            if self.hardware and self.hardware.taptempo:
                self.hardware.taptempo.set_bpm(msg.bpm)
                if self.hardware.taptempo.is_enabled():
                    fs = next((f for f in self.hardware.footswitches if f.taptempo is self.hardware.taptempo), None)
                    self.update_lcd_fs(footswitch=fs)
            self._adopt_rolling(msg.rolling)

        elif isinstance(msg, ParamSetMessage):
            # Mirror mod-ui's live value: refresh the cache (so a later edit opens
            # at the current value) and sync any bound control. The connect-dump
            # delivers the real mod-ui state here — :bypass aside, nothing else
            # repaints a non-bypass footswitch. An open panel learns of the
            # change through its parameter subscription; no message arm needs to
            # know panels exist.
            if self._current is not None:
                plugin = self.current.pedalboard.find_plugin(msg.instance)
                if plugin is not None:
                    plugin.set_param_value(msg.symbol, msg.value)

        elif isinstance(msg, MidiMapMessage):
            # MIDI learn in mod-ui assigned a hardware control to a parameter.
            self._apply_midi_binding(msg.instance, msg.symbol, msg.binding, msg.binding_range)

        elif isinstance(msg, PatchSetMessage):
            self._handle_patch_set(msg)

    @staticmethod
    def _apply_patch(plugin: Plugin, msg: PatchSetMessage) -> bool:
        """Take one property change from mod-ui. True if the main panel must be
        redrawn; a file path notifies its own observers."""
        if msg.value_type == "p":
            plugin.reconcile_file_path(msg.param_uri, msg.value)
            return False
        extra = patch_extra_data(plugin.uri, msg.param_uri, msg.value)
        if extra is None or extra == plugin.customization.extra_data:
            return False
        plugin.customization = replace(plugin.customization, extra_data=extra)
        return True

    def _handle_patch_set(self, msg: PatchSetMessage) -> None:
        """A plugin's writable property changed. For a freshly added plugin this is
        the only source of them — it has no effect-N bundle on disk until the board
        is saved."""
        if msg.value_type == "p" and self._file_loads.on_report(msg.instance, msg.param_uri, msg.value):
            return
        # Buffer for the connect-dump race, same as bypass: the dump can drain
        # before last.json reload sets current.
        self._pending_dump_patch[(msg.instance, msg.param_uri)] = msg
        if self._current is None:
            return
        plugin = next(
            (p for p in self.current.pedalboard.plugins if p.instance_id == msg.instance),
            None,
        )
        if plugin is not None and self._apply_patch(plugin, msg):
            self.lcd.draw_main_panel()

    def _handle_dynamic_plugin_add(self, msg: AddPluginMessage) -> None:
        """Handle an `add` WS message for a plugin not yet in the pedalboard model."""
        assert self._current is not None
        info = self.current.pedalboard.get_plugin_data(msg.uri)
        plugin = self.current.pedalboard._build_plugin(
            msg.instance, msg.uri, msg.x, msg.y, info, msg.instance_number
        )
        if plugin is None:
            logging.warning(f"Dynamic plugin add: no metadata for URI {msg.uri}, skipping")
            return
        plugin.set_bypass(msg.bypassed)
        # Insert maintaining canvas-X sort order
        keys = [p.canvas_x for p in self.current.pedalboard.plugins]
        idx = bisect.bisect_left(keys, plugin.canvas_x)
        self.current.pedalboard.plugins.insert(idx, plugin)
        logging.info(f"WebSocket: Plugin {msg.instance} ({msg.uri}) dynamically added")
        self.bind_current_pedalboard()
        self.lcd.draw_main_panel()

    def _has_pending_echoes(self, msg: ParamSetMessage) -> bool:
        if self._current is None:
            return False
        plugin = self._current.pedalboard.find_plugin(msg.instance)
        param = plugin.parameters.get(msg.symbol) if plugin is not None else None
        return param is not None and param.has_pending_echoes

    def poll_ws_messages(self):
        """Drain inbound WS messages on the main thread without advancing file watches."""
        self.edit_actions.poll()
        raw = self.ws_bridge.get_received_messages()
        parsed: list[WebSocketMessage] = []
        for msg in raw:
            try:
                parsed.append(parse_message(msg))
            except Exception as e:
                logging.error(f"Error parsing WebSocket message '{msg}': {e}")
        for msg in coalesce_param_sets(parsed, self._has_pending_echoes):
            try:
                self._handle_ws_message(msg)
            except Exception as e:
                logging.error(f"Error handling WebSocket message '{msg}': {e}")

    def poll_modui_changes(self):
        """Poll for changes from MOD-UI: websockets and file watching"""
        # Drain WS first so loading_end/snapshot lands before the file-watch
        # reads next_pedalboard_preset_index this tick. No-op if already drained.
        self.poll_ws_messages()
        self._poll_ws_reconnect()

        # unzip rewrites last.json/banks.json/snapshots.json
        # don't poll again until we restart the service
        if self._restoring:
            return

        # Check for pedalboard change via last.json
        if self.last_json_monitor.check_for_change():
            self.lcd.draw_info_message("Loading...")
            mod_bundle = read_pedalboard_bundle(self.last_json_monitor.path)
            if mod_bundle and self._current is not None and mod_bundle != self._current.pedalboard.bundle:
                logging.info(f"Pedalboard changed via MOD from: {self.current.pedalboard.bundle} to: {mod_bundle}")

                if mod_bundle not in self.pedalboards:
                    self.load_pedalboards()
                if mod_bundle not in self.pedalboards:
                    # MOD-UI owns this relationship; if its own list still lacks
                    # the bundle we have nothing to load and no business picking
                    # a substitute mid-session. Keep the board we have.
                    logging.warning("last.json names a pedalboard MOD-UI does not list: %s", mod_bundle)
                    self.lcd.link_data(self.pedalboard_list, self.current, self.hardware.footswitches)
                    self.lcd.draw_main_panel()
                    return

                pb = self.reload_pedalboard(mod_bundle)
                self.set_current_pedalboard(pb)

                # Stamp as known-good — only pi-stomp knows the full stack is healthy
                try:
                    subprocess.Popen(["pistomp-stamp", "stamp", mod_bundle])
                except Exception:
                    logging.debug("pistomp-stamp failed", exc_info=True)
            elif mod_bundle and self._current is not None and self.next_pedalboard_preset_index is not None:
                # Same pedalboard reloaded with a pending snapshot - apply it now
                logging.info(f"Applying pending snapshot {self.next_pedalboard_preset_index} to current pedalboard")
                self.current.preset_index = self.next_pedalboard_preset_index
                self._handle_blend_mode_snapshot_change(self.next_pedalboard_preset_index)
                self.next_pedalboard_preset_index = None
                self.lcd.draw_title()
            else:
                self.lcd.draw_info_message("")

        # Look for a change in banks file
        if self.banks_monitor.check_for_change():
            logging.info("Reloading banks file: %s" % self.banks_file)
            self.load_banks()

        # Check for snapshot file modifications (blend mode stop edits)
        # Check ALL blend modes, not just active one (user might be editing a stop snapshot)
        for blend_mode in self.blend_modes.values():
            try:
                blend_mode.check_for_snapshot_changes()
            except Exception as e:
                logging.error(f"Blend mode snapshot check failed: {e}")
                # If it's the active one, deactivate it
                if blend_mode == self.active_blend_mode:
                    blend_mode.cleanup()
                    self.active_blend_mode = None

    #
    # Bank Stuff
    #
    def load_banks(self):
        self.current_bank = self.settings.get_setting(Token.BANK)
        if Path(self.banks_file).exists():
            with open(self.banks_file, "r") as file:
                self.banks = {}
                j = json.load(file)
                for bd in j:
                    bank = util.DICT_GET(bd, "title")
                    pbs = util.DICT_GET(bd, "pedalboards") or {}
                    b = self.banks[bank] = []
                    for p in pbs:
                        title = util.DICT_GET(p, "title")
                        b.append(title)

    def get_banks(self):
        return self.banks

    def get_bank(self):
        return self.current_bank

    def set_bank(self, bank_name):
        self.current_bank = bank_name
        self.settings.set_setting(Token.BANK, bank_name)

    #
    # Pedalboard Stuff
    #
    def load_pedalboards(self):
        url = self.root_uri + "pedalboard/list"

        resp = self._rest_get_with_retry(url)
        if resp is None or resp.status_code != 200:
            logging.error("Cannot connect to mod-host")
            sys.exit()

        pbs = json.loads(resp.text)
        self.pedalboards = {}
        self.pedalboard_list = []
        for pb in pbs:
            bundle = pb[Token.BUNDLE]
            title = pb[Token.TITLE]
            # Left unhydrated: only the current board's graph is ever read, and
            # hydrating all of them here cost ~10s of startup.
            pedalboard = Pedalboard.Pedalboard(title, bundle, root_uri=self.root_uri, customizer=plugin_lookup)
            self.pedalboards[bundle] = pedalboard
            self.pedalboard_list.append(pedalboard)

    def reload_pedalboard(self, bundle):
        # find the current pedalboard object associated with that bundle
        old = self.pedalboards[bundle]
        title = old.title

        # create a new one
        pedalboard = Pedalboard.Pedalboard(title, bundle, root_uri=self.root_uri, customizer=plugin_lookup)
        pedalboard.hydrate(self.plugin_dict)
        self.pedalboards[bundle] = pedalboard

        # replace the pedalboard in pedalboard_list with the new one
        try:
            index = self.pedalboard_list.index(old)
        except Exception:
            logging.error("Cannot locate pedalboard: %s", title)
        else:
            self.pedalboard_list[index] = pedalboard
        del old

        return pedalboard

    def get_current_pedalboard_bundle_path(self):
        return read_pedalboard_bundle(self.last_json_monitor.path)

    def set_current_pedalboard(self, pedalboard):
        pedalboard.hydrate(self.plugin_dict)

        # Pop non-persisting panels above the first persister (e.g. a parameter
        # dialog or plugin panel is dismissed; the tuner survives).
        pstack = self.lcd.pstack
        notices: list[str] = []
        while pstack.current is not None:
            top = pstack.current
            if top.should_persist_on_board_change():
                break
            notice = top.board_change_notice()
            if notice is not None:
                notices.append(notice)
            pstack.pop_panel(top)

        # Cleanup all previous blend modes if active
        for blend_mode in self.blend_modes.values():
            blend_mode.cleanup()
        self.blend_modes = {}
        self.active_blend_mode = None

        # Redraw analog assignments to revert any BlendMode icon substitution
        if self._current is not None and self._current.analog_controllers:
            self.lcd.draw_analog_assignments(self.current.analog_controllers)

        if self._current is not None:
            self._current.close()

        # Delete previous "current"
        del self._current

        # Create a new "current"
        self._current = Current(pedalboard)

        if self.next_pedalboard_preset_index is not None:
            self.current.preset_index = self.next_pedalboard_preset_index
            self.next_pedalboard_preset_index = None

        # Flush any buffered connect-dump bypass values from the same-tick race
        # (dump drained before last.json reload switched the board).
        if self._pending_dump_bypass:
            for plugin in pedalboard.plugins:
                if plugin.instance_id in self._pending_dump_bypass:
                    plugin.set_bypass(self._pending_dump_bypass[plugin.instance_id])
            self._pending_dump_bypass.clear()

        # Same race, same scoping: only instances present on the board being
        # made current are applied; anything else is dropped with the buffer.
        if self._pending_dump_patch:
            for plugin in pedalboard.plugins:
                for msg in self._pending_dump_patch.values():
                    if msg.instance == plugin.instance_id:
                        self._apply_patch(plugin, msg)
            self._pending_dump_patch.clear()

        had_recording_modal = any(fs.recording_overlay is not None for fs in self.hardware.footswitches)
        pedalboard_config = config.resolve(self.hardware.default_cfg, pedalboard.bundle)
        self.hardware.reinit(pedalboard_config)
        has_recording_modal = any(fs.recording_overlay is not None for fs in self.hardware.footswitches)
        if self.recording and had_recording_modal and not has_recording_modal:
            self.ws_bridge.send_recording_stop()
        now = time.monotonic()
        for fs in self.hardware.footswitches:
            if fs.recording_overlay is not None:
                fs.recording_overlay.set_state(self.recording, now)

        # Initialize the data and draw on LCD
        self.bind_current_pedalboard()
        self.bind_volume_encoder()
        self.load_current_presets()
        self.lcd.link_data(self.pedalboard_list, self.current, self.hardware.footswitches)
        self.lcd.draw_main_panel()
        self.lcd.update_wifi(self.wifi_status)

        # Send external MIDI messages for this pedalboard
        # Config was already updated by hardware.reinit(cfg) above
        try:
            self.external_midi.send_messages_for_pedalboard()
        except Exception as e:
            logging.warning(f"Failed to send external MIDI messages: {e}")

        # Prepare blend modes if configured (snapshot-based activation)
        try:
            blend_configs = pedalboard_config.blend_snapshots
            bundle_path = Path(self.current.pedalboard.bundle)

            # Sync all blend snapshots (create/recreate based on config)
            SnapshotManager.sync_blend_snapshots(bundle_path, blend_configs, self.root_uri)

            # Create and prepare BlendMode instances for each blend snapshot
            from blend.manager import BlendMode

            for blend_cfg in blend_configs:
                snapshot_name = blend_cfg.get("name")
                if not snapshot_name:
                    continue

                blend_mode = BlendMode(self, blend_cfg)
                blend_mode.prepare()  # One-time setup: compute diff maps, create controllers
                self.blend_modes[snapshot_name] = blend_mode
                logging.info(f"Prepared blend mode: '{snapshot_name}'")

        except Exception as e:
            logging.error(f"Failed to prepare blend modes: {e}")
            self.blend_modes = {}
            self.active_blend_mode = None

        # Caught up with mod-ui.
        self._is_pedalboard_loading = False
        self.hardware.sync_analog_controls()

        for notice in notices:
            self.lcd.draw_message_dialog(notice, title="Board changed")

    def bind_current_pedalboard(self):
        # "current" being the pedalboard mod-host says is current
        # The pedalboard data has already been loaded, but this will overlay
        # any real time settings
        self._controller_manager.bind(self.current)

    def _sink_for(self, param: Parameter) -> ParamSink | None:
        """Where a changed value is sent. None means send nothing: the screen
        shows the value, and only mod-ui changes it — bpb/rolling when unmapped
        (mod-ui rejects param_set on them) and an external control, whose own
        port owns the CC. Both bail below the encoder arm and above the
        footswitch one, so a bound encoder still rides its CC and an external
        footswitch does not."""
        if param.instance_id == Pedalboard.TRANSPORT_INSTANCE_ID and param.symbol == BPM_SYMBOL:
            return self._publish_bpm
        if param.instance_id is None:
            return self._publish_audio
        if param.instance_id == EQUALIZER_INSTANCE_ID:
            return self._publish_equalizer
        control = self._current.control_for(param) if self._current is not None else None
        if isinstance(control, EncoderController) and control.midi_CC is not None:
            if param.instance_id == ExternalMidi.EXTERNAL_INSTANCE_ID:
                return functools.partial(self._publish_external_cc, control)
            return functools.partial(self._publish_cc, control)
        if param.instance_id in (ExternalMidi.EXTERNAL_INSTANCE_ID, Pedalboard.TRANSPORT_INSTANCE_ID):
            return None
        if isinstance(control, AnalogMidiControl) and control.midi_CC is not None:
            return functools.partial(self._publish_cc, control)
        if isinstance(control, Footswitch) and control.midi_CC is not None:
            return functools.partial(self._publish_switch_cc, control)
        return self._publish_plugin_param

    def _ui_sink_for(self, param: Parameter) -> ParamSink | None:
        if param.instance_id == Pedalboard.TRANSPORT_INSTANCE_ID:
            return self._sink_for(param)
        if param.instance_id is None:
            return self._publish_audio
        if param.instance_id in (ExternalMidi.EXTERNAL_INSTANCE_ID, EQUALIZER_INSTANCE_ID):
            return self._sink_for(param)
        return self._publish_plugin_param

    def _publish_bpm(self, param: Parameter) -> bool:
        """Publish the BPM to the transport."""
        return self.set_mod_tap_tempo(param.value)

    def _publish_equalizer(self, param: Parameter) -> bool:
        if param.symbol == BYPASS_SYMBOL:
            self.equalizer.set_enabled(not param.value)
        else:
            self.equalizer.set_value(param.symbol, param.value)
        return True

    def _publish_audio(self, param: Parameter) -> bool:
        """A local ALSA write. No remote echo, so the send always lands."""
        self.audio_parameter_commit(param.symbol, param.value)
        return True

    def _publish_cc(self, controller: Controller, param: Parameter) -> bool:
        """Publish the parameter (to MOD-UI or anything else) via MIDI CC."""
        if self._is_pedalboard_loading:
            return False
        cc = controller.to_midi(param.value)
        self._emit_midi(controller, cc)
        param.expect_echo(self._echoed_value(param, cc))
        return True

    @staticmethod
    def _echoed_value(param: Parameter, cc: int) -> float:
        """The value mod-host maps this CC back onto (effects.c ComputeValueFromMidi)."""
        value = util.from_normalized(cc / 127.0, param.minimum, param.maximum, param.is_logarithmic)
        if param.type == Type.INTEGER:
            value = round(value)
        return float(value)

    def _publish_external_cc(self, controller: Controller, param: Parameter) -> bool:
        """An external parameter's value is the CC value: scaling it as
        _publish_cc does would stretch a narrowed range back over 0-127."""
        if self._is_pedalboard_loading:
            return False
        self._emit_midi(controller, round(param.value))
        return True

    def _publish_switch_cc(self, fs: Footswitch, param: Parameter) -> bool:
        """A switch's CC has two codes, so it carries only the two ends of the
        binding range. An edit that lands between them takes the WebSocket, or
        mod-host would answer the screen with an endpoint. Decided here, not in
        _sink_for, which runs before the commit writes the value."""
        if self._is_pedalboard_loading:
            return False
        cc = fs.cc_for(param.value)
        if cc is None:
            return self._publish_plugin_param(param)
        self._emit_midi(fs, cc)
        return True

    def _publish_plugin_param(self, param: Parameter) -> bool:
        if self._is_pedalboard_loading or param.instance_id is None:
            return False
        return self.ws_bridge.send_parameter(param.instance_id, param.symbol, param.value)

    def _rebind_pedalboard(self) -> None:
        self._controller_manager.bind(self._current)
        self.lcd.draw_main_panel()
        if self._current is not None:
            self.lcd.draw_analog_assignments(self.current.analog_controllers)

    def pedalboard_change(self, pedalboard: Pedalboard.Pedalboard) -> None:
        logging.info("Pedalboard change")
        self.lcd.draw_info_message("Loading...")

        resp1 = self._rest_get(self.root_uri + "reset")
        if resp1 is None or resp1.status_code != 200:
            logging.error("Bad Reset request")

        uri = self.root_uri + "pedalboard/load_bundle/"
        data = {"bundlepath": pedalboard.bundle}
        resp2 = self._rest_post(uri, data=data)
        if resp2 is None or resp2.status_code != 200:
            logging.error("Bad Rest request: %s %s" % (uri, data))
            self._rebuild_on_load = False
            return

        # Same bundle, so last.json names no new board, but our model may hold plugins the file lacks.
        self._rebuild_on_load = self._current is not None and pedalboard.bundle == self.current.pedalboard.bundle

    def pedalboards_in_bank(self) -> list[Pedalboard.Pedalboard] | None:
        """Ordered Pedalboards for the current bank, or None if no bank is set
        (caller falls back to pedalboard_list). Same O(N²) title→bundle lookup
        the pedalboard menu does."""
        bank_pbs = self.banks.get(self.current_bank) if self.current_bank else None
        if bank_pbs is None:
            return None
        result = []
        for title in bank_pbs:
            for p in self.pedalboard_list:
                if p.title == title:
                    result.append(p)
                    break
        return result

    def _next_pedalboard_index(self, incr: bool) -> int | None:
        pbs = self.pedalboards_in_bank()
        if pbs is None:
            pbs = self.pedalboard_list
        if not pbs:
            return None
        current = self.current.pedalboard
        try:
            idx = next(i for i, p in enumerate(pbs) if p.bundle == current.bundle)
        except StopIteration:
            return 0 if incr else len(pbs) - 1
        return (idx + 1) % len(pbs) if incr else (idx - 1) % len(pbs)

    def _pedalboard_nav(self, incr: bool) -> None:
        pbs = self.pedalboards_in_bank() or self.pedalboard_list
        idx = self._next_pedalboard_index(incr)
        if idx is not None:
            self.pedalboard_change(pbs[idx])

    def next_pedalboard(self) -> None:
        self._pedalboard_nav(True)

    def previous_pedalboard(self) -> None:
        self._pedalboard_nav(False)

    #
    # Preset Stuff
    #
    def next_preset_index(self, dict, current, incr):
        # This essentially applies modulo to a set of potentially discontinuous keys
        # a missing key occurs when a preset is deleted
        indices = list(dict.keys())
        if current not in indices:
            return -1
        cur = indices.index(current)
        if incr:
            if cur < len(indices) - 1:
                return indices[cur + 1]
            return min(indices)
        else:
            if cur > 0:
                return indices[cur - 1]
            return max(indices)

    def load_current_presets(self) -> None:
        url = self.root_uri + "snapshot/list"
        resp = self._rest_get(url)
        if resp is None or resp.status_code != 200:
            return

        if not self._current:
            logging.error("Cannot load presets since current pedalboard is not set")
            return

        dict = json.loads(resp.text)
        for key, name in dict.items():
            if key.isdigit():
                index = int(key)
                self.current.presets[index] = name

        # Get current snapshot (preset) info
        url = self.root_uri + "snapshot/name?id=current"  # this will fail (500) for non pi-stomp versions of mod-ui
        resp = self._rest_get(url)
        if resp is None:
            return

        if resp.status_code == 200 and resp.text is not None:
            current_snapshot_name = cast(str, util.DICT_GET(json.loads(resp.text), "name"))
            for i, n in self.current.presets.items():
                if n == current_snapshot_name:
                    self.current.preset_index = i
                    break

    def preset_change(self, index):
        if not self._current:
            logging.error("Cannot change preset since current pedalboard is not set")
            return

        logging.info("preset change: %d" % index)

        if index < 0 or index >= len(self.current.presets):
            self.lcd.draw_message_dialog("Snapshot id %d does not exist for this pedalboard" % index)
            return

        # Handle blend mode snapshot-based activation
        self._handle_blend_mode_snapshot_change(index)

        self.lcd.draw_info_message("Loading...")
        url = self.root_uri + "snapshot/load?id=%d" % index
        resp = self._rest_get(url)
        if resp is None or resp.status_code != 200:
            logging.error("Bad Rest request: %s" % url)
        self.current.preset_index = index

        # Update name on lcd, and relight any footswitch mapped to a snapshot
        self.lcd.draw_title()
        self.lcd.update_footswitches()
        # Bypass/param changes from the snapshot arrive via the WS drain (source of truth).

    def preset_incr_and_change(self, *argv):
        assert self._current is not None, "Current pedalboard is not set"
        index = self.next_preset_index(self.current.presets, self.current.preset_index, True)
        self.preset_change(index)

    def preset_decr_and_change(self, *argv):
        assert self._current is not None, "Current pedalboard is not set"
        index = self.next_preset_index(self.current.presets, self.current.preset_index, False)
        self.preset_change(index)

    def preset_set_and_change(self, index):
        self.preset_change(index)

    #
    # Plugin Stuff
    #
    def toggle_plugin_bypass(self, plugin: Plugin) -> None:
        logging.debug("toggle_plugin_bypass")
        param = plugin.parameters.get(BYPASS_SYMBOL)
        if param is not None:
            plugin.toggle_bypass(self._ui_sink_for(param))

    def update_lcd_fs(self, footswitch=None):
        self.lcd.update_footswitch(footswitch)

    def get_num_footswitches(self):
        return len(self.hardware.footswitches)

    @property
    def effective_table(self) -> ContextStack:
        """The pedalboard-layer binding table (see common/contexts.py and
        pistomp/input/README.md) — the single source of binding truth badges
        render from."""
        return self._controller_manager.effective_table

    @property
    def binding_revision(self) -> int:
        return self._controller_manager.binding_revision

    #
    # Parameter Stuff
    #
    def parameter_ui_value_commit(self, param: Parameter, value: float) -> None:
        param.commit(value, self._ui_sink_for(param))

    def parameter_value_commit(self, param: Parameter, value: float) -> None:
        param.commit(value, self._sink_for(param))

    @property
    def wifi_ip(self) -> str | None:
        ip = self.wifi_status.get("ip4_address", "")
        return ip.split("/")[0] if ip else None

    @property
    def ethernet_ip(self) -> str | None:
        ip = self.ethernet_manager.read_ipv4()
        if ip:
            return ip.split("/")[0]
        return None

    #
    # System Menu
    #
    def system_info_load(self):
        # see util/expand-git.sh
        expanded = Path(self.homedir + "/.git/EXPANDED").exists()
        if expanded:
            try:
                output = subprocess.check_output(
                    [
                        "git",
                        "--git-dir",
                        self.homedir + "/.git",
                        "--work-tree",
                        self.homedir,
                        "describe",
                        "--dirty=*",
                        "--always",
                    ]
                )
                if output:
                    self.software_version = output.decode().strip()
                    logging.info("pi-Stomp Software Version: %s" % self.software_version)
            except subprocess.CalledProcessError:
                logging.error("Cannot obtain git software version info")
        else:
            try:
                output = subprocess.check_output(["dpkg-query", "--showformat=${Version}", "--show", "pi-stomp"])
                self.software_version = output.decode().strip()
                logging.info("pi-Stomp Software Version (pkg): %s" % self.software_version)
                # dpkg equivalent of `git describe --dirty=*`
                self._drift_check.start()
            except subprocess.CalledProcessError:
                logging.error("Cannot obtain software version info")

        try:
            if Path(self.build_file).exists():
                self.build_version = ""
                with open(self.build_file, "r") as file:
                    j = json.load(file)
                    build_tag = util.DICT_GET(j, "build-tag")
                    build_date = util.DICT_GET(j, "build-date")
                    self.build_version = "{}-{}".format(build_tag, build_date)
            else:
                logging.warning("Build file does not exist: %s" % self.build_file)
        except Exception:
            logging.error("Cannot read build file: %s" % self.build_file)

        self._retire_codec_eq()
        if self.hardware.relay is not None:
            enabled = not self.hardware.relay.get()
            self.lcd.update_bypass(enabled, enabled)
            # We assume here that if hardware has a physical relay there's no reason to do audiocard bypass (below)
        else:
            self.bypass_left = self.audiocard.get_bypass_left()
            self.bypass_right = self.audiocard.get_bypass_right()
            self.lcd.update_bypass(self.bypass_left, self.bypass_right)

    def maybe_show_welcome(self):
        if self.settings.get_setting(Token.WELCOME_SEEN):
            return
        from ui.welcome import WelcomePanel

        self.lcd.pstack.push_panel(WelcomePanel(self))

    def get_software_version(self) -> str:
        """Software version with optional '*' suffix when on-disk files have
        drifted from the installed .deb. Blocks on the background `dpkg --verify`
        if it hasn't finished — fine, because opening the System Info menu is
        never the user's first move, and a few seconds there is invisible
        compared to the same wait on every boot."""
        self._drift_check.join()
        base = self.software_version or ""
        return base + ("*" if self._drift_check.drifted else "")

    @cached_property
    def recovery_available(self) -> bool:
        return (
            subprocess.call(
                ["systemctl", "cat", "pistomp-recovery"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            == 0
        )

    def system_menu_shutdown(self, arg):
        logging.info("System Shutdown")
        self.lcd.draw_final_message("Shutting down...")
        os.system("sudo systemctl --no-wall --no-block poweroff")

    def system_menu_reboot(self, arg):
        logging.info("System Reboot")
        self.lcd.draw_final_message("Rebooting...")
        os.system("sudo systemctl --no-wall --no-block reboot")

    def system_menu_recovery_mode(self, arg):
        self.lcd.draw_final_message("Starting...", title="Recovery")
        logging.info("Entering recovery mode")
        os.system("sudo systemctl --no-block start pistomp-recovery")

    def usb_drives(self) -> list[usb.UsbDrive]:
        return usb.discover(self.backup_file)

    @property
    def usb_restore_available(self) -> bool:
        return any(d.archive for d in self.usb_drives())

    @staticmethod
    def _human_size(num_bytes: int) -> str:
        value = float(num_bytes)
        for unit in ("B", "KB", "MB", "GB"):
            if value < 1000 or unit == "GB":
                return f"{value:.0f}{unit}" if unit == "B" else f"{value:.1f}{unit}"
            value /= 1000
        return f"{value:.1f}GB"

    def _drive_detail(self, drive: usb.UsbDrive) -> str:
        """Drive name plus free space — the thing that decides whether a backup fits."""
        try:
            usage = shutil.disk_usage(drive.mount)
        except OSError:
            return drive.name
        return f"{drive.name} · {self._human_size(usage.free)} free of {self._human_size(usage.total)}"

    def _archive_detail(self, drive: usb.UsbDrive) -> str:
        """Drive name plus the archive's size and age — restore overwrites data/,
        so which vintage is about to land matters more than free space."""
        if drive.archive is None:
            return drive.name
        try:
            st = os.stat(drive.archive)
        except OSError:
            return drive.name
        when = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%d %b %H:%M")
        return f"{drive.name} · {self._human_size(st.st_size)} from {when}"

    def _drive_label(self, drive: usb.UsbDrive) -> str:
        try:
            size = self._human_size(shutil.disk_usage(drive.mount).total)
        except OSError:
            return drive.name
        return f"{drive.name} ({size})"

    def _choose_usb_drive(self, choices: list[tuple[usb.UsbDrive, str | None]], empty_message: str, action):
        # `choices` pairs each drive with the reason it cannot be used, or None.
        # An unusable drive stays in the menu, dim, with its reason. A drive the
        # user cannot see is a drive the user thinks we did not detect.
        usable = [drive for drive, reason in choices if reason is None]
        if not usable:
            logging.info(empty_message)
            self.lcd.draw_message_dialog(empty_message)
        elif len(usable) == 1:
            action(usable[0])
        else:
            items = [
                (
                    row_label(
                        self._drive_label(drive) if reason is None else f"{drive.name} ({reason})",
                        enabled=reason is None,
                    ),
                    action,
                    drive,
                )
                for drive, reason in choices
            ]
            self.lcd.draw_selection_menu(items, "Choose USB drive", auto_dismiss=True, dismiss_option=True)

    def user_backup_data(self, arg):
        choices = [(d, None if d.writable else "read-only") for d in self.usb_drives()]
        self._choose_usb_drive(choices, "No writable USB drive", self._do_backup_data)

    def _do_backup_data(self, drive: usb.UsbDrive):
        from modalapi.archive import ArchiveJob
        from ui.archive_panel import ArchiveProgressPanel

        logging.info("Data backup...")
        try:
            backup_dir = usb.ensure_backup_dir(drive)
        except OSError as e:
            logging.error(f"Cannot write to {drive.mount}: {e}")
            self.lcd.draw_message_dialog(f"{drive.name} is not writable")
            return
        cmd = os.path.join(self.homedir, "util", "data-backup.sh")
        job = ArchiveJob.backup(cmd, os.path.join(backup_dir, self.backup_file), self.data_dir)
        self.lcd.pstack.push_panel(
            ArchiveProgressPanel(
                title="Backing up",
                noun="Backup",
                subtitle=self._drive_detail(drive),
                job=job,
                on_dismiss=self._dismiss_archive_panel,
                cancellable=True,
            )
        )

    def user_restore_data(self, arg, on_success=None):
        choices = [(d, None if d.archive else "no backup") for d in self.usb_drives()]
        self._choose_usb_drive(
            choices, "No backup found on USB", lambda d: self._do_restore_data(d, on_success=on_success)
        )

    def _do_restore_data(self, drive: usb.UsbDrive, on_success=None):
        from modalapi.archive import ArchiveJob
        from ui.archive_panel import ArchiveProgressPanel

        assert drive.archive is not None
        logging.info("Restoring data backup...")
        cmd = os.path.join(self.homedir, "util", "data-restore.sh")
        job = ArchiveJob.restore(cmd, self.username, drive.archive, self.data_dir)
        self._restoring = True
        self.lcd.pstack.push_panel(
            ArchiveProgressPanel(
                title="Restoring",
                noun="Restore",
                subtitle=self._archive_detail(drive),
                job=job,
                on_dismiss=lambda: self._dismiss_restore_panel(on_success),
                cancellable=False,
                done_label="Restart to continue",
            )
        )

    def _dismiss_archive_panel(self) -> None:
        from ui.archive_panel import ArchiveProgressPanel

        panel = self.lcd.pstack.find_panel_type(ArchiveProgressPanel)
        if panel is not None:
            self.lcd.pstack.pop_panel(panel)
        self.lcd.draw_main_panel()

    def _dismiss_restore_panel(self, on_success=None) -> None:
        from modalapi.archive import JobState
        from ui.archive_panel import ArchiveProgressPanel

        panel = self.lcd.pstack.find_panel_type(ArchiveProgressPanel)
        restored = panel is not None and panel.job_state is JobState.DONE
        self._dismiss_archive_panel()
        if not restored:
            return
        if on_success is not None:
            on_success()
        self.restart_ui_stack()

    def system_menu_save_current_pb(self, _arg: None):
        if self._current is None:
            logging.error("No current pedalboard set, cannot save")
            self.lcd.draw_message_dialog("No current pedalboard set, cannot save")
            return

        self.save_edits()

    def save_edits(self, then: Action | None = None) -> None:
        self.edit_actions.save(self.current.pedalboard.title, then)

    def revert_edits(self) -> None:
        # The reload returns to the snapshot saved as current; the player may be on another.
        self._revert_snapshot_name = self.current.presets.get(self.current.preset_index)
        self.pedalboard_change(self.current.pedalboard)
        if not self._rebuild_on_load:
            self._revert_snapshot_name = None

    def _return_to_reverted_snapshot(self) -> None:
        name, self._revert_snapshot_name = self._revert_snapshot_name, None
        if name is None:
            return
        index = next((i for i, n in self.current.presets.items() if n == name), None)
        if index is not None and index != self.current.preset_index:
            self.preset_change(index)

    def system_menu_update_sample_pedalboards(self):
        logging.debug("update_sample_pedalboards")
        cmd = os.path.join(self.homedir, "util", "update-sample-pedalboards.sh")
        try:
            output = subprocess.check_output(["sudo", "-u", self.username, cmd])
            return output.decode("utf-8")
        except subprocess.CalledProcessError as e:
            logging.error("update sample pedalboards:" + str(e.output))
            return e.output.decode("utf-8")

    def system_menu_reload(self, arg):
        logging.info("Exiting main process, systemctl should restart if enabled")
        sys.exit(0)

    def restart_ui_stack(self) -> None:
        logging.info("Restarting mod-ui + deps")
        try:
            subprocess.Popen(
                ["sudo", "systemctl", "--no-block", "restart", "mod-ui"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as e:
            logging.error("restart_ui_stack: %s", e)

    def system_menu_restart_sound(self, arg):
        logging.info("Restart sound engine (jack)")
        self.lcd.draw_final_message("Restarting sound engine...")
        os.system("sudo systemctl restart jack")

        # TODO self.system_info_update_eq()

        # TODO self.system_info_update_eq()

    def system_toggle_bypass(self, arg=None):
        if self.hardware.relay is not None:
            enabled = self.hardware.relay.get()
            self.hardware.relay.update(not enabled)
            self.lcd.update_bypass(enabled, enabled)
            # We assume here that if hardware has a physical relay there's no reason to do audiocard bypass (below)
            return

        bypass_preference = self.settings.get_setting(Token.BYPASS)
        if bypass_preference is None or bypass_preference == Token.LEFT or bypass_preference == Token.LEFT_RIGHT:
            self.bypass_left = not self.bypass_left
            self.audiocard.set_bypass_left(self.bypass_left)
        if bypass_preference is None or bypass_preference == Token.RIGHT or bypass_preference == Token.LEFT_RIGHT:
            self.bypass_right = not self.bypass_right
            self.audiocard.set_bypass_right(self.bypass_right)
        self.lcd.update_bypass(self.bypass_left, self.bypass_right)

    def change_bypass_preference(self, pref):
        self.settings.set_setting(Token.BYPASS, pref)

    def start_audio_services(self) -> None:
        """Start background audio subprocesses. Call once after full handler init."""
        self.equalizer.start()
        self.metronome.start()
        if self.hardware.input_leds is not None:
            self._input_meter = InputMeterClient()
            self._input_meter.start()

    def _retire_codec_eq(self) -> None:
        """Switch off the sound card's own EQ, once. Nothing shows it any more, so left on it would color the sound unseen."""
        if self.audiocard.DAC_EQ is None or self.settings.get_setting(Token.CODEC_EQ_RETIRED):
            return
        if self.audiocard.set_switch_parameter(self.audiocard.DAC_EQ, False):
            self.settings.set_setting(Token.CODEC_EQ_RETIRED, True)

    def save_equalizer(self) -> None:
        self.equalizer.store_values()
        remember_as_saved(self.equalizer_plugin)

    def _on_metronome_change(self) -> None:
        # Without a rolling transport it would be on and silent. Another clock decides for itself.
        if self.metronome.enabled and not self.transport_rolling and self.sync_mode is SyncMode.INTERNAL:
            self.set_transport_rolling(True)
        if self._lcd is not None:
            self._lcd.update_audio_midi_tile()

    def audio_parameter_commit(self, symbol, value):
        self.audiocard.set_volume_parameter(symbol, value)

        # special case since VU meters need to recalibrate based on the input gain setting
        if symbol == self.audiocard.CAPTURE_VOLUME:
            self.hardware.recalibrateVU_gain(value)

    def get_callback(self, callback_name):
        return util.DICT_GET(self.callbacks, callback_name)

    def set_mod_tap_tempo(self, bpm: float | None) -> bool:
        # Returns whether the value left, so a failed send rolls the LCD back.
        if bpm is None or self._is_pedalboard_loading:
            return False
        return self.ws_bridge.send_bpm(bpm)

    def set_sync_mode(self, mode: SyncMode) -> None:
        """Optimistically switch the clock source; mod-ui's transport echo
        reconciles. POSTed off the UI thread so the 10ms loop never blocks
        on HTTP (AGENTS.md)."""
        # Optimistic mirror so the UI updates immediately; if mod-ui rejects
        # the switch the next transport echo reverts this.
        self.sync_mode = mode
        self._sync_setter.submit(mode)

    def set_transport_rolling(self, rolling: bool) -> None:
        """Start or stop the transport. Every clock source allows it; under MIDI Clock it holds until the next MIDI
        Start or Stop."""
        if self._is_pedalboard_loading or not self.ws_bridge.send_rolling(rolling):
            return
        self._adopt_rolling(rolling)  # mod-ui doesn't echo to the sender

    def _adopt_rolling(self, rolling: bool) -> None:
        changed = rolling != self.transport_rolling
        self.transport_rolling = rolling
        if self._current is not None:
            self.current.pedalboard.transport_plugin.set_param_value(ROLLING_SYMBOL, 1.0 if rolling else 0.0)
        if changed and self._lcd is not None:
            self.lcd.update_audio_midi_tile()

    def get_bpm(self):
        url = self.root_uri + "get_bpm"
        resp = self._rest_get(url)
        if resp is None or resp.status_code != 200:
            return 0.0
        return float(resp.text)

    def toggle_tap_tempo_enable(self, *argv):
        self.hardware.toggle_tap_tempo_enable(self.get_bpm())
        self.lcd.update_footswitches()

    def toggle_recording(self, *argv):
        if self.recording:
            sent = self.ws_bridge.send_recording_stop()
        else:
            sent = self.ws_bridge.send_recording_start()
        if not sent:
            logging.warning("Recording toggle ignored: mod-ui WebSocket is not connected")

    def set_tuner_backend_factory(self, factory: Callable[[int], TunerBackend]) -> None:
        """Replace the JACK tuner, given the input port to listen to (for tests and the emulator)."""
        self._tuner_backend_factory = factory

    @staticmethod
    def _jack_tuner(port: int) -> TunerBackend:
        client = TunerClient()
        client.start(f"system:capture_{port}")
        return client

    @property
    def _tuner_panel(self) -> TunerPanel | None:
        return self.lcd.pstack.find_panel_type(TunerPanel)

    def toggle_tuner_enable(self, *argv) -> None:
        if self._tuner_panel is None:
            muted = bool(self.settings.get_setting(Token.TUNER_MUTE))
            input_port = int(self.settings.get_setting(Token.TUNER_INPUT) or 1)
            if muted:
                self.audiocard.set_output_muted(True)
                self._tuner_muted = True
            panel = TunerPanel(
                self._tuner_backend_factory,
                input_port,
                on_dismiss=self.toggle_tuner_enable,
                on_mute_toggle=self._toggle_tuner_mute,
                on_input_toggle=self._toggle_tuner_input,
                muted=muted,
            )
            self.lcd.pstack.push_panel(panel)
        else:
            self._dismiss_tuner()

    def _dismiss_tuner(self) -> None:
        if self._tuner_muted:
            self.audiocard.set_output_muted(False)
            self._tuner_muted = False
        panel = self._tuner_panel
        if panel is not None:
            self.lcd.pstack.pop_panel(panel)

    def _toggle_tuner_mute(self) -> None:
        new_muted = not self._tuner_muted
        self.audiocard.set_output_muted(new_muted)
        self._tuner_muted = new_muted
        self.settings.set_setting(Token.TUNER_MUTE, new_muted)
        if self._tuner_panel is not None:
            self._tuner_panel.set_muted(new_muted)

    def _toggle_tuner_input(self) -> None:
        current_port = int(self.settings.get_setting(Token.TUNER_INPUT) or 1)
        new_port = 2 if current_port == 1 else 1
        self.settings.set_setting(Token.TUNER_INPUT, new_port)
        if self._tuner_panel is not None:
            self._tuner_panel.switch_input_port(new_port)

    # ── generic plugin panels ──────────────────────────────────────────────

    def show_fullscreen_panel(self, plugin, panel_cls) -> None:
        """Open a full-screen panel for *plugin* using the registered class."""
        if self.lcd.pstack.find_panel_type(PluginPanel) is not None:
            return  # already open
        badge_fn = functools.partial(self.lcd._badge_letter, plugin)
        panel = panel_cls(
            plugin=plugin,
            handler=self,
            on_dismiss=self.hide_fullscreen_panel,
            badge_fn=badge_fn,
        )
        self.lcd.pstack.push_panel(panel)

    def hide_fullscreen_panel(self) -> None:
        """Dismiss the current plugin panel and clean up."""
        panel = self.lcd.pstack.find_panel_type(PluginPanel)
        if panel is None:
            return
        self.lcd.pstack.pop_panel(panel)

    # ── NAM capture ───────────────────────────────────────────────────────────

    def _mount_nam_capture_panel(self) -> None:
        from pistomp.nam.engine import REAMP_WAV
        from pistomp.nam.panel import NamCapturePanel

        if not REAMP_WAV.exists():
            self.lcd.draw_message_dialog(
                f"{REAMP_WAV.name} is missing.\nDownload it from the NAM trainer into\n{'/'.join(REAMP_WAV.parent.parts[-3:])}",
                title="NAM Capture Unavailable",
            )
            return

        output_dir = os.path.join(
            os.environ.get("MOD_USER_FILES_DIR", os.path.expanduser("~/data/user-files")),
            "Audio Recordings",
        )
        panel = NamCapturePanel(output_dir=output_dir, on_dismiss=self._dismiss_nam_capture, handler=self)
        self.lcd.pstack.push_panel(panel)

    def _dismiss_nam_capture(self) -> None:
        from pistomp.nam.panel import NamCapturePanel

        # pop_panel → auto_destroy → panel.destroy() → engine.close()
        panel = self.lcd.pstack.find_panel_type(NamCapturePanel)
        if panel is not None:
            self.lcd.pstack.pop_panel(panel)
        self.lcd.draw_main_panel()

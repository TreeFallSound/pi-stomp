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

import logging
import sys
from collections.abc import Callable
from typing import TypeVar

from common.parameter import Parameter, PortInfo, Symbol, TTL_INTEGER
import pistomp.analogmidicontrol as AnalogMidiControl
import pistomp.config as config
import pistomp.encoder_controller as EncoderController
import pistomp.footswitch as Footswitch
import pistomp.taptempo as taptempo

from abc import ABC, abstractmethod
from modalapi.external_midi import ExternalMidiManager, EXTERNAL_INSTANCE_ID
from pistomp.input.sink import InputSink
from pistomp.inputled import InputLed
from pistomp.controller import ControlType, Controller, RoutingInfo
from pistomp.config.model import (
    AnalogBinding,
    ChordBinding,
    EncoderBinding,
    FootswitchBinding,
    LongpressMidiCC,
    LongpressSpec,
    PedalboardConfig,
    PresetStep,
    SnapshotName,
)
from pistomp.config.schema_v1 import ConfigDocument
from pistomp.footswitch_chords import chord_key
import pistomp.relay as Relay

_Binding = TypeVar("_Binding", FootswitchBinding, EncoderBinding, AnalogBinding)


class Hardware(ABC):
    def __init__(self, default_config, handler, midiout, refresh_callback):
        logging.info("Init hardware: " + type(self).__name__)
        self.handler = handler
        self.midiout = midiout
        self.refresh_callback = refresh_callback
        self.spi = None

        self.default_cfg: ConfigDocument = default_config
        self.config = config.resolve(default_config)
        self.base_config = self.config

        # Standard hardware objects (not required to exist)
        self.relay: Relay.Relay | None = None
        self.analog_controls: list[AnalogMidiControl.AnalogMidiControl] = []
        self.encoders = []
        self.controllers: dict[str, Controller] = {}
        self.footswitches: list[Footswitch.Footswitch] = []
        self.input_leds: tuple[InputLed, InputLed] | None = None
        self.debounce_map = None
        self.ledstrip = None
        self.taptempo = taptempo.TapTempo(None)
        self.external_midi: ExternalMidiManager | None = None
        self._sink: InputSink | None = None
        # control → destination; absent means internal (virtual/mod-host).
        # Rebuilt every reinit. Identity-keyed; controllers are stable across
        # reinit (mutated in place).
        self.external_routing: dict[Controller, RoutingInfo] = {}

    @property
    def version(self) -> float:
        return self.config.version

    @property
    def midi_channel(self) -> int:
        return self.config.midi_channel

    def register_sink(self, sink: InputSink) -> None:
        """Assign `sink` as the default dispatch target for every controller
        owned by this hardware. Called by Handler.add_hardware after this
        Hardware is fully constructed."""
        self._sink = sink
        for ac in self.analog_controls:
            if isinstance(ac, Controller):
                ac.sink = sink
        for enc in self.encoders:
            enc.sink = sink
        for fs in self.footswitches:
            fs.sink = sink

    def toggle_tap_tempo_enable(self, bpm: float = 0.0):
        if self.taptempo:
            self.taptempo.toggle_enable()
            if self.taptempo.is_enabled() and bpm > 0:
                self.taptempo.set_bpm(bpm)
                logging.debug("tap tempo mode enabled: %f", bpm)

    def init_spi(self):
        import spidev

        self.spi = spidev.SpiDev()
        self.spi.open(0, 1)  # Bus 0, CE1
        self.spi.max_speed_hz = 1_000_000

    def poll_controls(self):
        # This is intended to be called periodically from main working loop to poll the instantiated controls
        for c in self.analog_controls:
            if not c.disabled:
                c.refresh()
        for e in self.encoders:
            if e.disabled:
                continue
            e.read_rotary()
            e.poll()
        for s in self.footswitches:
            s.poll()

    def sync_analog_controls(self):
        """Send current values of analog controls with autosync enabled via MIDI."""
        for control in self.analog_controls:
            if isinstance(control, AnalogMidiControl.AnalogMidiControl) and not control.disabled and control.autosync:
                try:
                    control.send_current_value()
                except Exception as e:
                    logging.warning(f"Failed to sync analog control {control.midi_CC}: {e}")

    def longpress(self, fs: Footswitch.Footswitch) -> LongpressSpec | None:
        binding = self.__binding(self.config.footswitch, self.base_config.footswitch, fs.id)
        return binding.longpress if binding is not None else None

    @property
    def chords(self) -> dict[ChordBinding, list[Footswitch.Footswitch]]:
        """Leaves out a chord with a footswitch that does not exist."""
        by_id = {fs.id: fs for fs in self.footswitches}
        return {
            chord: [by_id[i] for i in chord.switches]
            for chord in self.config.chords
            if all(i in by_id for i in chord.switches)
        }

    def is_external(self, controller: Controller) -> bool:
        return controller in self.external_routing

    def external_port_name(self, controller: Controller) -> str | None:
        info = self.external_routing.get(controller)
        return info.port_name if info is not None else None

    def show_input_peaks(self, peaks: tuple[float, float] | None, now: float) -> None:
        if self.input_leds is None:
            return
        for led, peak in zip(self.input_leds, peaks or (None, None)):
            led.update(peak, now)

    def recalibrateVU_gain(self, input_gain):
        for led in self.input_leds or ():
            led.set_clip_level(self.handler.audiocard.clip_dbfs(input_gain))

    def reinit(self, config: PedalboardConfig, device: PedalboardConfig | None = None) -> None:
        """`device` is the config without a board, if it may have changed."""
        if device is not None and device != self.base_config:
            self.base_config = device
            self.__fit_analog_controls()
        self.config = config
        self.external_routing.clear()
        self.controllers.clear()
        self.handler.chord_helper.rebuild({chord_key(c.switches): members for c, members in self.chords.items()})

        if self.external_midi is not None:
            self.external_midi.set_config(config.external_midi)

        # Apply a binding to every control that the base config creates, or the
        # control keeps the state of the pedalboard before it.
        for fs in self.footswitches:
            binding = self.__binding(config.footswitch, self.base_config.footswitch, fs.id)
            if binding is not None:
                self.__apply_footswitch(fs, binding)

        for enc in self.encoders:
            if enc.type is ControlType.NAV:
                continue  # NAV takes no config; its id is a screen position
            binding = self.__binding(config.encoder, self.base_config.encoder, enc.id)
            if binding is not None:
                self.__apply_encoder(enc, binding)

        for ac in self.analog_controls:
            binding = self.__binding(config.analog_control, self.base_config.analog_control, ac.id)
            if binding is not None:
                self.__apply_analog_control(ac, binding)

        for port in self.__longpress_ports(config):
            if self.external_midi is not None:
                self.external_midi.open_port(port)

    @staticmethod
    def __longpress_ports(config: PedalboardConfig) -> set[str]:
        actions = (
            *(b.longpress for b in config.footswitches),
            *(b.longpress for b in config.encoders),
            *(c.action for c in config.chords),
        )
        return {a.midi_port for a in actions if isinstance(a, LongpressMidiCC) and a.midi_port is not None}

    @staticmethod
    def __binding(
        current: Callable[[int], _Binding | None], base: Callable[[int], _Binding | None], control_id: int | None
    ) -> _Binding | None:
        if control_id is None:
            return None
        binding = current(control_id)
        return binding if binding is not None else base(control_id)

    @abstractmethod
    def init_analog_controls(self): ...

    @abstractmethod
    def init_encoders(self): ...

    @abstractmethod
    def init_footswitches(self): ...

    @abstractmethod
    def init_relays(self): ...

    @abstractmethod
    def cleanup(self): ...

    def create_footswitches(self, config: PedalboardConfig) -> None:
        bindings = [b for b in config.footswitches if not b.disable]
        if not bindings:
            return

        uses_ledstrip = self.ledstrip is not None and any(b.ledstrip_position is not None for b in bindings)
        if uses_ledstrip:
            assert self.ledstrip is not None
            ledstrip_gpio = self.ledstrip.get_gpio()
            if ledstrip_gpio in [b.gpio_output for b in bindings]:
                logging.error(
                    "Config file error. A gpio_output cannot use the GPIO of the ledstrip at ledstrip_position"
                )
                sys.exit()

        for b in bindings:
            gpio_input = b.gpio_input
            if self.debounce_map and b.debounce_input in self.debounce_map:
                gpio_input = self.debounce_map[b.debounce_input]

            if b.adc_input is None and gpio_input is None:
                logging.error("Config file error. Footswitch %d has no adc_input, gpio_input or debounce_input", b.id)
                continue

            pixel = None
            if self.ledstrip is not None and b.ledstrip_position is not None:
                pixel = self.ledstrip.add_pixel(b.id, b.ledstrip_position)

            switch_taptempo = None
            if b.tap_tempo is not None:
                switch_taptempo = self.taptempo
                switch_taptempo.set_callback(self.handler.get_callback(b.tap_tempo))

            if b.adc_input is not None:
                fs = Footswitch.Footswitch(
                    b.id,
                    b.gpio_output,
                    pixel,
                    b.midi_CC,
                    b.midi_channel,
                    refresh_callback=self.refresh_callback,
                    adc_input=b.adc_input,
                    spi=self.spi,
                    taptempo=switch_taptempo,
                )
            else:
                fs = Footswitch.Footswitch(
                    b.id,
                    b.gpio_output,
                    pixel,
                    b.midi_CC,
                    b.midi_channel,
                    refresh_callback=self.refresh_callback,
                    gpio_input=gpio_input,
                    taptempo=switch_taptempo,
                )
            logging.debug("Created Footswitch %d, Midi Chan: %d, CC: %s", b.id, b.midi_channel, b.midi_CC)
            self.footswitches.append(fs)
            self.register_controller(fs)

    def __fit_analog_controls(self) -> None:
        """Only the device says what is fitted: an input with nothing on it sends noise."""
        fitted = {b.id for b in self.base_config.analog_controls if not b.disable}
        self.analog_controls = [c for c in self.analog_controls if c.id in fitted]
        self.create_analog_controls(self.base_config)

    def make_analog_control(self, b: AnalogBinding) -> AnalogMidiControl.AnalogMidiControl:
        return AnalogMidiControl.AnalogMidiControl(
            self.spi, b.adc_input, b.threshold, b.midi_CC, b.midi_channel, b.type, b.id, b.autosync
        )

    def create_analog_controls(self, config: PedalboardConfig) -> None:
        """Leaves those that exist as they are."""
        existing = {c.id for c in self.analog_controls}
        for b in config.analog_controls:
            if b.disable or b.id in existing:
                continue
            if b.adc_input is None:
                logging.error("Config file error. Analog control %d has no adc_input", b.id)
                continue

            control = self.make_analog_control(b)
            if self._sink is not None:
                control.sink = self._sink
            self.analog_controls.append(control)
            self.register_controller(control)
            logging.debug(
                "Created AnalogMidiControl Input: %d, Midi Chan: %d, CC: %s", b.adc_input, b.midi_channel, b.midi_CC
            )

    @abstractmethod
    def add_encoder(
        self, id, type, longpress_callback, midi_channel, midi_cc
    ) -> EncoderController.EncoderController | None:
        # This should be implemented by hardware subclasses that support tweak encoders (Tre at least)
        ...

    def create_encoders(self, config: PedalboardConfig) -> None:
        for b in config.encoders:
            if b.disable:
                continue
            try:
                control = self.add_encoder(b.id, b.type, b.longpress, b.midi_channel, b.midi_CC)
            except Exception:
                logging.exception("Failed to create encoder %d", b.id)
                continue
            # FIXME: add_encoder returns None for the emulator v2 stub that don't
            # implement config-driven encoders, forcing the return type to be optional.
            if control is not None:
                self.encoders.append(control)
                self.register_controller(control)
                logging.debug("Created Encoder: %d, Midi Chan: %d, CC: %s", b.id, b.midi_channel, b.midi_CC)

    def create_external_parameter(self, port_name, midi_channel, midi_cc, initial_value: int = 0):
        name = f"{port_name}:{midi_cc}"
        info = PortInfo(
            name=name,
            symbol=Symbol(f"external_{port_name}_{midi_cc}"),
            ranges={"minimum": 0, "maximum": 127},
            properties=[TTL_INTEGER],
        )
        return Parameter(info, initial_value, f"{midi_channel}:{midi_cc}", EXTERNAL_INSTANCE_ID)

    def __validate_midi_port(self, port_name):
        if self.external_midi is None:
            logging.warning(f"midi_port '{port_name}' set but external_midi not initialized, falling back to virtual")
            return None
        return port_name

    def register_controller(self, control: Controller) -> None:
        if control.disabled or control.midi_CC is None:
            return
        self.controllers["%d:%d" % (control.midi_channel, control.midi_CC)] = control

    def __route(self, control: Controller, midi_port: str | None) -> None:
        port = self.__validate_midi_port(midi_port) if midi_port else None
        if port is None or self.external_midi is None:
            self.external_routing.pop(control, None)
            return
        self.external_midi.open_port(port)
        self.external_routing[control] = RoutingInfo.external(port)

    def __apply_footswitch(self, fs: Footswitch.Footswitch, binding: FootswitchBinding) -> None:
        fs.toggled = False
        fs.disabled = binding.disable
        fs.set_display_label(None)
        fs.set_category(None)
        fs.clear_relays()
        fs.add_preset(direction=None, callback_arg=None)
        fs.set_lcd_color(binding.color)
        fs.taptempo = None
        if binding.tap_tempo is not None:
            fs.taptempo = self.taptempo
            self.taptempo.set_callback(self.handler.get_callback(binding.tap_tempo))
        fs.set_midi_channel(binding.midi_channel)
        fs.set_midi_CC(binding.midi_CC)

        if binding.uses_relay:
            if self.relay is not None:
                fs.add_relay(self.relay)
                fs.set_display_label("byps")
            else:
                logging.warning("Footswitch %s bypass config ignored, no relay hardware", binding.id)

        if binding.preset is not None:
            fs.set_midi_CC(None)
            if isinstance(binding.preset, PresetStep):
                fs.add_preset(direction=binding.preset.value)
                fs.set_display_label("Pre+" if binding.preset is PresetStep.UP else "Pre-")
            elif isinstance(binding.preset, SnapshotName):
                fs.add_preset(callback_arg=binding.preset.name)
                fs.set_display_label(binding.preset.name)
            else:
                fs.add_preset(direction=str(binding.preset), callback_arg=binding.preset)
                fs.set_display_label(str(binding.preset))

        self.register_controller(fs)
        self.__route(fs, binding.midi_port)

    def __apply_encoder(self, enc: Controller, binding: EncoderBinding) -> None:
        enc.type = binding.type
        enc.disabled = binding.disable
        enc.midi_channel = binding.midi_channel
        enc.midi_CC = binding.midi_CC
        if isinstance(enc, EncoderController.EncoderController):
            enc.set_longpress(binding.longpress)
        self.register_controller(enc)
        self.__route(enc, binding.midi_port)

    def __apply_analog_control(self, control: Controller, binding: AnalogBinding) -> None:
        control.disabled = binding.disable
        control.midi_channel = binding.midi_channel
        control.midi_CC = binding.midi_CC
        if isinstance(control, AnalogMidiControl.AnalogMidiControl):
            control.autosync = binding.autosync
        self.register_controller(control)
        self.__route(control, binding.midi_port)

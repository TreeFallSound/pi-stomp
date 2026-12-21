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
import time

from typing_extensions import override

import pistomp.controller as controller
import pistomp.adcswitch as adcswitch
import pistomp.gpioswitch as gpioswitch
import pistomp.switchstate as switchstate
from pistomp.input.event import SwitchEvent, SwitchEventKind
from common.parameter import BYPASS_SYMBOL
from common.color import ACCENT_DEFAULT_COLOR, DEFAULT_LED_COLOR, ColorRGB, accent_color_for
from pistomp.led import LedFrame, RecordingOverlay, scale_color


class Footswitch(controller.StatefulController):
    def __init__(
        self,
        id: int | None,
        led_pin,
        pixel,
        midi_CC,
        midi_channel,
        refresh_callback,
        gpio_input=None,
        adc_input=None,
        spi=None,
        taptempo=None,
    ):
        super(Footswitch, self).__init__(midi_channel, midi_CC)
        self.id = id
        self.display_label = None
        self.toggled = False
        self.led = None
        self.refresh_callback = refresh_callback
        self.relay_list = []
        self.preset_callback_arg = None
        self.preset_direction: str | None = None
        self.category = None
        self.pixel = pixel
        self.longpress_groups: list[str] = []
        self.disabled = False
        self.taptempo = taptempo
        self.recording_overlay: RecordingOverlay | None = None
        self._led_key: tuple[bool, ColorRGB | None, float] | None = None
        self._pixel_key: tuple[object, bool, ColorRGB] | None = None

        if adc_input and gpio_input:
            logging.error("Switch %s cannot have both adc_input and gpio_input", id)
            sys.exit()

        self.gpio_switch = None
        if gpio_input is not None:
            self.gpio_switch = gpioswitch.GpioSwitch(gpio_input, self._on_switch, longpress_callback=self._on_switch)

        self.adc_switch = None
        if adc_input is not None:
            self.adc_switch = adcswitch.AdcSwitch(
                spi, adc_input, self._on_switch, longpress_callback=self._on_switch
            )

        if led_pin is not None:
            try:
                import gpiozero as GPIO  # pyright: ignore[reportMissingImports]

                self.led = GPIO.LED(led_pin)
            except Exception as e:
                logging.error("Initializing LED for footswitch %d: %s" % (id, str(e)))

    def get_display_label(self):
        if self.taptempo and self.taptempo.is_enabled():
            return str(round(self.taptempo.get_bpm()))
        elif self.midi_CC is None and self.preset_callback_arg is None:
            return ""
        else:
            return self.display_label

    # Should this be in Controller ?
    def set_midi_CC(self, midi_CC):
        self.midi_CC = midi_CC

    # Should this be in Controller ?
    def set_midi_channel(self, midi_channel):
        self.midi_channel = midi_channel

    @property
    def dispatch_key(self) -> str:
        """The identity a footswitch binding row is keyed by, and the same key
        the dispatcher resolves against. "channel:CC" when the footswitch has a
        midi_CC (the identity ParamEffect PRESS rows use); "fs:<slot>" as a
        synthetic fallback for preset footswitches whose midi_CC was cleared by
        config."""
        if self.midi_CC is not None:
            return f"{self.midi_channel}:{self.midi_CC}"
        return f"fs:{self.id}"

    @override
    def unbind_from_parameter(self) -> None:
        super().unbind_from_parameter()
        self.display_label = None
        self.set_category(None)
        self.toggled = False

    @property
    def press_state(self) -> switchstate.Value:
        """Physical hold state, read off whichever detector this footswitch
        owns. Chord resolution needs it to tell a simultaneous stomp from a
        parked foot. A footswitch with neither detector (mocks, externals)
        reads RELEASED, so chords never resolve for it — see issue #222."""
        if self.disabled:
            return switchstate.Value.RELEASED
        if self.adc_switch is not None:
            return self.adc_switch.state
        if self.gpio_switch is not None:
            return self.gpio_switch.state
        return switchstate.Value.RELEASED

    @property
    def drives_display(self) -> bool:
        """True when unbound: no inbound echo will arrive, so the press updates
        indicators itself. When bound to a plugin :bypass, the WS broadcast does."""
        return self.parameter is None

    @property
    def _toggle_extents(self) -> tuple[float, float] | None:
        """The (off, on) values this switch alternates between. None for
        :bypass and unbound, whose polarity is inverted."""
        param = self.parameter
        if param is None or param.symbol == BYPASS_SYMBOL:
            return None
        lo = param.minimum if param.minimum is not None else 0
        hi = param.maximum if param.maximum is not None else 1
        return lo, hi

    def is_on(self, value: float) -> bool:
        extents = self._toggle_extents
        if extents is None:
            return value < 1
        lo, hi = extents
        return value >= (lo + hi) / 2

    @override
    def set_value(self, value: float):
        self.toggled = self.is_on(value)
        self.set_led(self.toggled)
        self.refresh_callback(footswitch=self)

    def cc_for(self, value: float) -> int | None:
        """This switch's CC code for *value*, or None where it has none: it
        reaches the two ends of the binding range and nothing between them."""
        if value == self.value_for(True):
            return 127
        if value == self.value_for(False):
            return 0
        return None

    def value_for(self, toggled: bool) -> float:
        extents = self._toggle_extents
        if extents is None:
            return 0 if toggled else 1
        lo, hi = extents
        return hi if toggled else lo

    def current_toggle_state(self) -> bool:
        return self.toggled

    def toggle_relays(self, enabled: bool):
        for r in self.relay_list:
            if enabled:
                r.enable()
            else:
                r.disable()

    def set_led(self, enabled):
        self.refresh_led(time.monotonic(), enabled)

    def base_led_frame(self, enabled: bool | None = None) -> LedFrame:
        lit = self.toggled if enabled is None else enabled
        if self.preset_callback_arg is not None:
            # Snapshot switches have always been white on the LCD and accent-default gray on the strip.
            brightness = ACCENT_DEFAULT_COLOR[0] / DEFAULT_LED_COLOR[0]
            return LedFrame(lit, DEFAULT_LED_COLOR, led_brightness=brightness)
        if self.parameter is not None:
            return LedFrame(lit, accent_color_for(self.category))
        return LedFrame(lit, None)

    def led_frame(self, now: float, enabled: bool | None = None) -> LedFrame:
        base = self.base_led_frame(enabled)
        if self.recording_overlay is not None:
            return self.recording_overlay.frame(base, now)
        return base

    def refresh_led(self, now: float, enabled: bool | None = None) -> None:
        frame = self.led_frame(now, enabled)
        tempo = self.taptempo.get_bpm() if self.taptempo and self.taptempo.is_enabled() else 0.0
        if self.led is not None:
            key = (frame.lit, frame.color, round(tempo, 1))
            if key != self._led_key:
                self._led_key = key
                if frame.color is not None or tempo <= 0:
                    self.led.on() if frame.lit else self.led.off()
                else:
                    period = 60.0 / tempo
                    self.led.blink(on_time=0.1, off_time=max(0.1, period - 0.1))
        if self.pixel is not None:
            color = frame.color if frame.color is not None else accent_color_for(self.category)
            color = scale_color(color, frame.led_brightness)
            key2 = (self.pixel, frame.lit, color)
            if key2 != self._pixel_key:
                self._pixel_key = key2
                self.pixel.set_color(color)
                self.pixel.set_enable(frame.lit)

    def set_category(self, category):
        self.category = category
        if self.pixel:
            self.refresh_led(time.monotonic())

    def poll(self):
        if self.disabled:
            return
        if self.adc_switch:
            self.adc_switch.refresh()
        elif self.gpio_switch:
            self.gpio_switch.poll()

    def _on_switch(self, state, timestamp=0.0):
        # Pure dispatch: map hardware state to a SwitchEvent and hand it to the
        # sink. All toggle / relay / MIDI / preset logic lives in the handler.
        if self.disabled:
            return
        kind = SwitchEventKind.LONGPRESS if state is switchstate.Value.LONGPRESSED else SwitchEventKind.PRESS
        self.sink.handle(SwitchEvent(controller=self, kind=kind, timestamp=timestamp))

    def set_display_label(self, label):
        self.display_label = label

    def add_relay(self, relay):
        self.relay_list.append(relay)
        self.set_value(not relay.init_state())

    def clear_relays(self):
        self.relay_list.clear()

    def add_preset(self, direction=None, callback_arg=None):
        self.preset_direction = direction
        self.preset_callback_arg = callback_arg


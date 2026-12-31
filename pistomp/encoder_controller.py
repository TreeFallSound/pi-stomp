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

from __future__ import annotations

import logging
import time
from typing import Optional
import pistomp.controller as controller
import pistomp.adcswitch as adcswitch
import pistomp.gpioswitch as gpioswitch
import pistomp.switchstate as switchstate
from pistomp.config.model import LongpressAction
from pistomp.controller import ControlType
from pistomp.encoder import Encoder
from pistomp.input.event import EncoderEvent, SwitchEvent, SwitchEventKind


def _clamp(value, min_value, max_value):
    return max(min_value, min(max_value, value))


# Unbound fallback CC seeds at midpoint so a fresh tweak reads 50%.
ENCODER_FALLBACK_DEFAULT = 64


def encoder_key(controller: "EncoderController") -> str:
    """Handler key for an encoder's unbound fallback CC. Same "channel:CC" shape
    the effective table and external-parameter binding use."""
    return f"{controller.midi_channel}:{controller.midi_CC}"


def encoder_longpress_key(controller: "EncoderController") -> str:
    """Handler key for an encoder's LONGPRESS row. A volume encoder has no CC."""
    return encoder_key(controller) if controller.midi_CC is not None else f"enc:{controller.id}"


class EncoderController(controller.Controller):
    """Rotary encoder Controller. Owns a hardware Encoder and an optional
    absorbed button. Dispatches events via self.sink.

    An encoder is a delta source: refresh() reports rotations at a speed
    multiplier and nothing more. It owns no copy of a value that belongs to
    something else — the owner (a parameter via the handler, blend, a menu
    selection) integrates the delta into whatever it owns. An unbound encoder
    still emits a CC so mod-ui can MIDI-learn it (input/README.md), but that
    fallback accumulator belongs to the handler (the emitter), not here.

    Button: if sw_pin is provided, owns a GpioSwitch that emits SwitchEvent
    via self.sink. If sw_adc_chan is provided, owns an AdcSwitch instead.
    ControllerManager turns its longpress into a table row.
    """

    # Speed amplification: at this per-detent interval, multiplier = 1×.
    REFERENCE_DT_MS = 80.0
    # Raw multiplier ceiling. High because the effective cap lives in
    # ParameterSteps.effective_multiplier (per-parameter, resolution-aware);
    # this only bounds the degenerate dt<=0 case and very fast spins on big
    # grids. Each consumer (blend, fallback CC, params) applies its own cap.
    MAX_MULTIPLIER = 1000.0
    MIN_MULTIPLIER = 1.0

    def __init__(
        self,
        d_pin: int | None,
        clk_pin: int | None,
        *,
        midi_channel: int = 0,
        midi_CC: Optional[int] = None,
        type: ControlType | None = None,
        id: Optional[int] = None,
        sw_pin: Optional[int] = None,
        sw_adc_chan: Optional[int] = None,
        spi: Optional[object] = None,
        longpress: str | LongpressAction | None = None,  # a string names a handler callback
        max_drain: int = Encoder.DEFAULT_MAX_DRAIN,
    ):
        controller.Controller.__init__(self, midi_channel, midi_CC)
        self._hw_encoder = Encoder(d_pin, clk_pin, max_drain=max_drain)
        self.type = type
        self.id = id

        self._last_detent_time: Optional[float] = None
        self._last_direction: int = 0

        # Absorbed button (GPIO or ADC)
        self._button: Optional[gpioswitch.GpioSwitch | adcswitch.AdcSwitch] = None
        self.longpress: str | LongpressAction | None = longpress
        if sw_pin is not None:
            self._button = gpioswitch.GpioSwitch(
                sw_pin,
                callback=self._on_button,
                longpress_callback=self._on_button_longpress,
            )
        elif sw_adc_chan is not None:
            self._button = adcswitch.AdcSwitch(
                spi,
                sw_adc_chan,
                callback=self._on_button,
                longpress_callback=self._on_button_longpress,
            )

        logging.debug(
            "EncoderController init: id=%s, midi_CC=%s, sw_pin=%s, sw_adc_chan=%s",
            id,
            midi_CC,
            sw_pin,
            sw_adc_chan,
        )

    # ── Poll ─────────────────────────────────────────────────────────────

    def read_rotary(self) -> None:
        """Called from hardware.poll_controls(). Reads direction from the hardware
        decoder and dispatches via refresh()."""
        d = self._hw_encoder.read_rotary()
        if d != 0:
            self.refresh(d)

    def poll(self) -> None:
        """Called from hardware.poll_controls(). Polls the absorbed button."""
        if self._button is not None:
            if isinstance(self._button, gpioswitch.GpioSwitch):
                self._button.poll()
            else:
                self._button.refresh()

    # ── Value ────────────────────────────────────────────────────────────

    def _compute_multiplier(self, rotations: int) -> float:
        now = time.monotonic()
        last = self._last_detent_time
        last_dir = self._last_direction
        direction = 1 if rotations > 0 else -1 if rotations < 0 else 0
        self._last_detent_time = now
        self._last_direction = direction

        if rotations == 0 or last is None or direction != last_dir:
            return self.MIN_MULTIPLIER
        dt = now - last
        if dt <= 0:
            return self.MAX_MULTIPLIER
        dt_per_detent_ms = (dt * 1000.0) / abs(rotations)
        return _clamp(self.REFERENCE_DT_MS / dt_per_detent_ms, self.MIN_MULTIPLIER, self.MAX_MULTIPLIER)

    def get_display_info(self) -> controller.AnalogDisplayInfo:
        info: controller.AnalogDisplayInfo = {"category": None}
        if self.type is not None:
            info["type"] = self.type
        if self.id is not None:
            info["id"] = self.id
        return info

    # ── Dispatch ─────────────────────────────────────────────────────────

    def refresh(self, rotations: int) -> None:
        """Handle a tick's worth of detents."""
        multiplier = self._compute_multiplier(rotations)
        self.sink.handle(EncoderEvent(controller=self, rotations=rotations, multiplier=multiplier))

    # ── Button ───────────────────────────────────────────────────────────

    def set_longpress(self, longpress: str | LongpressAction | None) -> None:
        """Called on pedalboard load to overlay per-pedalboard config."""
        self.longpress = longpress

    def _on_button(self, state, timestamp: float) -> None:
        if state == switchstate.Value.LONGPRESSED:
            return
        self.sink.handle(SwitchEvent(controller=self, kind=SwitchEventKind.PRESS, timestamp=timestamp))

    def _on_button_longpress(self, state, timestamp: float) -> None:
        self.sink.handle(SwitchEvent(controller=self, kind=SwitchEventKind.LONGPRESS, timestamp=timestamp))

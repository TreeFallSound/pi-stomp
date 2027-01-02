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

# This subclass defines hardware specific to pi-Stomp Core
# 3 Footswitches
# 1 Analog Pot
# 1 Expression Pedal
# 2 Encoders with switches
#
# A new version with different controls should have a new separate subclass

from pistomp.controller import ControlType
import pistomp.encoder_controller as EncoderController
import pistomp.hardware as hardware
import pistomp.relay as Relay

import pistomp.lcd320x240 as Lcd
from uilib.lcd_ili9341 import PanelGamma, has_system_splash

# Pins (Unless the hardware has been changed, these should not be altered)
TOP_ENC_PIN_D = 17
TOP_ENC_PIN_CLK = 4

# Brings the panel to gamma 2.0, which uilib/coverage.py assumes.
# Matched by eye on one v2; builders supply their own LCD.
LCD_GAMMA = PanelGamma(
    positive=bytes.fromhex("0f312b0c0e0844f12d0710030e0900"),
    negative=bytes.fromhex("000e140311073bc152080f0c31360f"),
)

RELAY_RESET_PIN = 16
RELAY_SET_PIN = 12

# Map of Debounce chip pin (user friendly) to GPIO (code friendly)
DEBOUNCE_MAP = {0: 27, 1: 23, 2: 22, 3: 24, 4: 25}


class Pistompcore(hardware.Hardware):
    __single = None

    def __init__(self, cfg, mod, midiout, refresh_callback):
        super(Pistompcore, self).__init__(cfg, mod, midiout, refresh_callback)
        if Pistompcore.__single:
            raise RuntimeError("Pistompcore already instantiated")
        Pistompcore.__single = self

        self.mod = mod
        self.debounce_map = DEBOUNCE_MAP

        self.init_spi()

        self.init_lcd()

        self.init_relays()

        self.init_encoders()

        self.init_footswitches()

        self.init_analog_controls()

    def init_lcd(self):
        # 66_666_667 = lowest request selecting CDIV=6; one Hz less gives 50 MHz.
        self.mod.add_lcd(
            Lcd.Lcd(
                self.mod.homedir,
                self.mod,
                flip=True,
                spi_speed_hz=66_666_667,
                reset=not has_system_splash(),
                gamma=LCD_GAMMA,
            )
        )

    def init_encoders(self):
        top_enc = EncoderController.EncoderController(
            TOP_ENC_PIN_D,
            TOP_ENC_PIN_CLK,
            type=ControlType.NAV,
            sw_pin=1,
        )
        self.encoders.append(top_enc)
        # XXX: user-added encoders via config are not supported here yet (see v3).

    def init_relays(self):
        self.relay = Relay.Relay(RELAY_SET_PIN, RELAY_RESET_PIN)
        self.relay.init_state()

    def init_analog_controls(self):
        if len(self.analog_controls) == 0:
            self.create_analog_controls(self.config)

    def init_footswitches(self):
        if len(self.footswitches) == 0:
            self.create_footswitches(self.config)

    def cleanup(self):
        pass

    def add_encoder(self, id, type, longpress_callback, midi_channel, midi_cc):
        # Pistompcore currently doesn't support configurable tweak encoders
        raise NotImplementedError("Pistompcore does not support add_encoder")

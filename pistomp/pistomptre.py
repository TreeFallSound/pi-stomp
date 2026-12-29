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

import pistomp.analogVU as AnalogVU
from pistomp.controller import ControlType
import common.util as Util
import pistomp.encoder_controller as EncoderController
import pistomp.hardware as hardware
import pistomp.ledstrip as Ledstrip

import pistomp.lcd320x240 as Lcd
from uilib.lcd_ili9341 import PanelGamma, has_system_splash

# This subclass defines hardware specific to pi-Stomp Tre
# 4 Encoders (one for Navigation, 3 for tweaking)
# 3 Encoder switches (one for Navigation, 2 for tweak pots)
# 1 Expression Input
# 2 Clipping indicator LEDS
#
# Unless the hardware has been changed, Pin and ADC assignments should not be altered
#
# A new version with different controls should have a new separate subclass

# Encoder Pins
NAV_PIN_D = 17
NAV_PIN_CLK = 4
ENC = {1: {'D': 12, 'CLK': 25, 'SW': 16},
       2: {'D': 24, 'CLK': 23, 'SW': 26},
       3: {'D': 22, 'CLK': 27, 'SW': None}}

# ADC channels
NAV_ADC_CHAN = 4  # 3.0.1
EXPRESSION = 5
CLIP_L = 6
CLIP_R = 7

# Brings the panel to gamma 2.0, which uilib/coverage.py assumes. Matched by eye on one v3.
LCD_GAMMA = PanelGamma(
    positive=bytes.fromhex("0f312b0c0e0850f1390710030e0900"),
    negative=bytes.fromhex("000e140311072fc146080f0c31360f"),
)


class Pistomptre(hardware.Hardware):
    __single = None

    def __init__(self, cfg, handler, midiout, refresh_callback):
        super(Pistomptre, self).__init__(cfg, handler, midiout, refresh_callback)
        if Pistomptre.__single:
            raise RuntimeError("Attempted to create multiple instances of singleton class Pistomptre", Pistomptre.__single)
        Pistomptre.__single = self

        self.handler = handler

        try:
            self.ledstrip = Ledstrip.Ledstrip()
        except Exception:
            self.ledstrip = None
            logging.error("Could not initialize LED Strip")

        self.init_spi()

        self.init_lcd()

        self.init_encoders()

        self.init_footswitches()

        self.init_analog_controls()

        self.init_vu()

    def init_lcd(self):
        # RP1's 200 MHz source can't reach 66.67 MHz (odd divisor); 50 is the ceiling.
        self.handler.add_lcd(Lcd.Lcd(self.handler.homedir, self.handler, flip=False,
                                     spi_speed_hz=50_000_000,
                                     reset=not has_system_splash(),
                                     gamma=LCD_GAMMA))

    def add_encoder(self, id, type, longpress_callback, midi_channel, midi_cc):
        enc_pins = Util.DICT_GET(ENC, id)
        if enc_pins is None:
            raise ValueError("Cannot create encoder object for id:", id)

        d_pin = Util.DICT_GET(enc_pins, 'D')
        clk_pin = Util.DICT_GET(enc_pins, 'CLK')
        sw_pin = Util.DICT_GET(enc_pins, 'SW')

        # Volume encoders have no MIDI CC; tweak encoders are KNOB-typed.
        if type == ControlType.VOLUME:
            enc_type, enc_cc = type, None
        else:
            enc_type, enc_cc = ControlType.KNOB, midi_cc

        return EncoderController.EncoderController(
            d_pin=d_pin, clk_pin=clk_pin,
            midi_channel=midi_channel, midi_CC=enc_cc,
            type=enc_type, id=id,
            sw_pin=sw_pin,
            longpress=longpress_callback,  # string name; handler resolves at dispatch
        )

    def init_encoders(self):
        enc = EncoderController.EncoderController(
            NAV_PIN_D, NAV_PIN_CLK, type=ControlType.NAV,
            sw_adc_chan=NAV_ADC_CHAN, spi=self.spi,
            max_drain=1,  # one detent per tick → visible selector scanning
        )
        self.encoders.append(enc)

        # Tweak encoders
        self.create_encoders(self.config)

    def init_relays(self):
        pass

    def init_analog_controls(self):
        # These are defined in the config file
        if len(self.analog_controls) == 0:
            self.create_analog_controls(self.config)
    def init_footswitches(self):
        # These are defined in the config file
        if len(self.footswitches) == 0:
            self.create_footswitches(self.config)

    def init_vu(self):
        if self.ledstrip is None:
            return

        # input gain setting on audio card is used to bias the VU meter thresholds
        input_gain = self.handler.audiocard.get_volume_parameter(self.handler.audiocard.CAPTURE_VOLUME)
        adc_baseline = self.handler.settings.get_setting('analogVU.adc_baseline')
        if adc_baseline is None:
            adc_baseline = 512
        indicator = AnalogVU.AnalogVU(self.spi, CLIP_L, 4, self.ledstrip, 5, input_gain, adc_baseline)
        self.indicators.append(indicator)
        indicator = AnalogVU.AnalogVU(self.spi, CLIP_R, 4, self.ledstrip, 4, input_gain, adc_baseline)
        self.indicators.append(indicator)

    def cleanup(self):
        if self.ledstrip is not None:
            self.ledstrip.cleanup()

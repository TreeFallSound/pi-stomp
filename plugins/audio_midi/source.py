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

from collections.abc import Callable
from typing import TYPE_CHECKING

from common.parameter import TTL_INTEGER, Parameter, PortInfo, Symbol
from pistomp.metronome.service import LEVEL_RANGE as METRONOME_LEVEL_RANGE

if TYPE_CHECKING:
    from pistomp.audiocard import Audiocard
    from pistomp.hardware import Hardware

# No mod-host instance to send to (`_send_param` is overridden), so this is
# diagnostic only.
INSTANCE_ID = "audio_midi"

# _OUT_VOL_RANGE mirrors modhandler.bind_volume_encoder.
_IN_GAIN_RANGE = (-19.75, 12.0)
_OUT_VOL_RANGE = (-25.75, 6.0)

METRONOME_LEVEL = Symbol("metronome_level")


def _make_param(
    name: str, symbol: Symbol, value: float, lo: float, hi: float, properties: list[str] | None = None
) -> Parameter:
    info: PortInfo = {
        "shortName": name,
        "symbol": str(symbol),
        "ranges": {"minimum": lo, "maximum": hi, "default": 0.0},
        "properties": properties or [],
    }
    p = Parameter(info, value, None, INSTANCE_ID)
    p.unit_symbol = "dB"
    return p


class AudioMidiParamSource:
    """Reactive bundle of the audiocard params the Audio & MIDI menu edits.

    Created fresh each time the menu opens (the audiocard values may have
    drifted via alsamixer, so we re-read on construction). ``set_param_value``
    is the single write path — it writes the audiocard and mirrors the value
    into the ``Parameter`` (which fires the reactive subscription → the open
    panel's ``_model_dirty`` → ``apply_state``).
    """

    def __init__(
        self,
        audiocard: "Audiocard",
        hardware: "Hardware | None",
        *,
        metronome_level_db: float,
        set_metronome_level: Callable[[float], None],
    ) -> None:
        self._audiocard = audiocard
        self._hardware = hardware
        self._set_metronome_level = set_metronome_level
        self.instance_id: str = INSTANCE_ID
        self.parameters: dict[Symbol, Parameter] = {}
        self._build()
        self.parameters[METRONOME_LEVEL] = _make_param(
            "Click Level", METRONOME_LEVEL, metronome_level_db, *METRONOME_LEVEL_RANGE, [TTL_INTEGER]
        )

    def _read(self, symbol: Symbol, lo: float, hi: float) -> float:
        v = self._audiocard.get_volume_parameter(str(symbol))
        return max(lo, min(hi, float(v)))

    def _build(self) -> None:
        ac = self._audiocard
        if ac.CAPTURE_VOLUME is not None:
            in_gain = self._read(Symbol(ac.CAPTURE_VOLUME), *_IN_GAIN_RANGE)
            self.parameters[Symbol(ac.CAPTURE_VOLUME)] = _make_param(
                "Input Gain", Symbol(ac.CAPTURE_VOLUME), in_gain, *_IN_GAIN_RANGE
            )
        if ac.MASTER is not None:
            out_vol = self._read(Symbol(ac.MASTER), *_OUT_VOL_RANGE)
            self.parameters[Symbol(ac.MASTER)] = _make_param(
                "Output Volume", Symbol(ac.MASTER), out_vol, *_OUT_VOL_RANGE
            )

    def set_param_value(self, symbol: Symbol, value: float) -> None:
        # Commit to the audiocard (the single hardware writer for these),
        # then mirror into the reactive Parameter so observers fire.
        if symbol == METRONOME_LEVEL:
            self._set_metronome_level(value)
        else:
            self._audiocard.set_volume_parameter(str(symbol), value)
        if self._audiocard.CAPTURE_VOLUME is not None and symbol == Symbol(self._audiocard.CAPTURE_VOLUME):
            if self._hardware is not None:
                # Recalibrate the VU meters, as in audio_parameter_commit.
                self._hardware.recalibrateVU_gain(value)
        p = self.parameters.get(symbol)
        if p is not None:
            p.reconcile(value)

    def subscribe(self, cb: Callable[[Parameter], None]) -> Callable[[], None]:
        unsubs = [p.subscribe(cb) for p in self.parameters.values()]
        def _unsub() -> None:
            for u in unsubs:
                u()
        return _unsub
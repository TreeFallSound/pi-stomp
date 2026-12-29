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

from common.parameter import Symbol
from plugins.compressor_base import CompressorPanel
from plugins.layouts.compressor_spec import (
    CompressorSpec,
    caps_mode_format,
    caps_threshold_format,
    db_format,
    unitless_format,
)
from plugins.layouts.compressor_laws import CapsCompressLaw

_THR = Symbol("threshold")
_STR = Symbol("strength")
_MAK = Symbol("gain")
_ATT = Symbol("attack")
_REL = Symbol("release")


def _caps_spec(in_sym: str, out_sym: str) -> CompressorSpec:
    return CompressorSpec(
        thr_sym=_THR,
        rat_sym=_STR,
        mak_sym=_MAK,
        kn_sym=None,
        att_sym=_ATT,
        rel_sym=_REL,
        law=CapsCompressLaw(_THR, _STR, _MAK),
        in_audio_sym=in_sym,
        out_audio_sym=out_sym,
        extras=(Symbol("measure"), Symbol("mode")),
        labels=((_STR, "Strength"),),
        formatters=(
            (_THR, caps_threshold_format()),
            (_STR, unitless_format()),
            (_MAK, db_format(plus_strip=True)),
            (_ATT, unitless_format()),
            (_REL, unitless_format()),
            (Symbol("mode"), caps_mode_format()),
        ),
    )


class CapsCompressPanel(CompressorPanel):
    SPEC = _caps_spec("in", "out")


class CapsCompressX2Panel(CompressorPanel):
    SPEC = _caps_spec("in_l", "out_l")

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
    calf_mono_knee_format,
    calf_stereo_link_format,
    linear_db_format,
    ms_format,
    ratio_format,
)
from plugins.layouts.compressor_laws import CalfCompressorLaw, CalfMonoCompressorLaw

_THR = Symbol("threshold")
_RAT = Symbol("ratio")
_MAK = Symbol("makeup")
_KN = Symbol("knee")
_ATT = Symbol("attack")
_REL = Symbol("release")
_MIX = Symbol("mix")


class CalfMonoCompressorPanel(CompressorPanel):
    SPEC = CompressorSpec(
        thr_sym=_THR,
        rat_sym=_RAT,
        mak_sym=_MAK,
        kn_sym=_KN,
        att_sym=_ATT,
        rel_sym=_REL,
        law=CalfMonoCompressorLaw(_THR, _RAT, _MAK, _KN, _MIX),
        in_audio_sym="in_l",
        out_audio_sym="out_l",
        extras=(_MIX,),
        formatters=(
            (_THR, linear_db_format()),
            (_RAT, ratio_format()),
            (_MAK, linear_db_format(plus_strip=True)),
            (_KN, calf_mono_knee_format()),
            (_ATT, ms_format()),
            (_REL, ms_format()),
        ),
    )


class CalfCompressorPanel(CompressorPanel):
    SPEC = CompressorSpec(
        thr_sym=_THR,
        rat_sym=_RAT,
        mak_sym=_MAK,
        kn_sym=_KN,
        att_sym=_ATT,
        rel_sym=_REL,
        law=CalfCompressorLaw(_THR, _RAT, _MAK, _KN, _MIX),
        # Stereo variant; the meter taps the left channel only.
        in_audio_sym="in_l",
        out_audio_sym="out_l",
        extras=(Symbol("detection"), Symbol("stereo_link"), _MIX),
        formatters=(
            (_THR, linear_db_format()),
            (_RAT, ratio_format()),
            (_MAK, linear_db_format(plus_strip=True)),
            (_KN, linear_db_format()),
            (_ATT, ms_format()),
            (_REL, ms_format()),
            (Symbol("stereo_link"), calf_stereo_link_format()),
        ),
    )

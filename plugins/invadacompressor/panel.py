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
from plugins.layouts.compressor_spec import CompressorSpec, db_format, ratio_format, seconds_ms_format
from plugins.layouts.compressor_laws import DecibelKneeLaw

_THR = Symbol("threshold")
_RAT = Symbol("ratio")
_MAK = Symbol("gain")
_ATT = Symbol("attack")
_REL = Symbol("release")


class InvadaCompressorPanel(CompressorPanel):
    SPEC = CompressorSpec(
        thr_sym=_THR,
        rat_sym=_RAT,
        mak_sym=_MAK,
        kn_sym=None,
        att_sym=_ATT,
        rel_sym=_REL,
        law=DecibelKneeLaw(_THR, _RAT, _MAK, None),
        in_audio_sym="in",
        out_audio_sym="out",
        extras=(Symbol("rms"), Symbol("noClip")),
        formatters=(
            (_THR, db_format()),
            (_RAT, ratio_format()),
            (_MAK, db_format(plus_strip=True)),
            (_ATT, seconds_ms_format()),
            (_REL, seconds_ms_format()),
        ),
    )


class InvadaStereoCompressorPanel(InvadaCompressorPanel):
    SPEC = CompressorSpec(
        thr_sym=_THR,
        rat_sym=_RAT,
        mak_sym=_MAK,
        kn_sym=None,
        att_sym=_ATT,
        rel_sym=_REL,
        law=DecibelKneeLaw(_THR, _RAT, _MAK, None),
        # Stereo variant shares control symbols; tap the left channel only.
        in_audio_sym="inL",
        out_audio_sym="outL",
        extras=(Symbol("rms"), Symbol("noClip")),
        formatters=(
            (_THR, db_format()),
            (_RAT, ratio_format()),
            (_MAK, db_format(plus_strip=True)),
            (_ATT, seconds_ms_format()),
            (_REL, seconds_ms_format()),
        ),
    )

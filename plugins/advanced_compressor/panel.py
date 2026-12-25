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
from plugins.layouts.compressor_spec import CompressorSpec, db_format, ms_format, ratio_format
from plugins.layouts.compressor_laws import DecibelKneeLaw

_THR = Symbol("THRES")
_RAT = Symbol("RATIO")
_MAK = Symbol("MAKEUP")
_KN = Symbol("KNEE")
_ATT = Symbol("ATTACK")
_REL = Symbol("RELEASE")


class AdvancedCompressorPanel(CompressorPanel):
    SPEC = CompressorSpec(
        thr_sym=_THR,
        rat_sym=_RAT,
        mak_sym=_MAK,
        kn_sym=_KN,
        att_sym=_ATT,
        rel_sym=_REL,
        law=DecibelKneeLaw(_THR, _RAT, _MAK, _KN, knee_above=True),
        in_audio_sym="Input_L",
        out_audio_sym="Output_L",
        formatters=(
            (_THR, db_format()),
            (_KN, db_format()),
            (_RAT, ratio_format()),
            (_MAK, db_format(plus_strip=True)),
            (_ATT, ms_format()),
            (_REL, ms_format()),
        ),
    )

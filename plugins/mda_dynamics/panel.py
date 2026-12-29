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
    adaptive_ms_format,
    db_format,
    mda_gate_thr_format,
    mda_ratio_format,
)
from plugins.layouts.compressor_laws import MdaDynamicsLaw

_THR = Symbol("thresh")
_RAT = Symbol("ratio")
_MAK = Symbol("output")
_ATT = Symbol("attack")
_REL = Symbol("release")
_LIM = Symbol("limiter")
_MIX = Symbol("mix")


class MdaDynamicsPanel(CompressorPanel):
    SPEC = CompressorSpec(
        thr_sym=_THR,
        rat_sym=_RAT,
        mak_sym=_MAK,
        kn_sym=None,
        att_sym=_ATT,
        rel_sym=_REL,
        law=MdaDynamicsLaw(_THR, _RAT, _MAK, _LIM, _MIX, inverted=frozenset({_RAT})),
        in_audio_sym="left_in",
        out_audio_sym="left_out",
        extras=(_LIM, Symbol("gate_thr"), Symbol("gate_att"), Symbol("gate_rel"), _MIX),
        formatters=(
            (_THR, db_format()),
            (_RAT, mda_ratio_format()),
            (_MAK, db_format(plus_strip=True)),
            (_ATT, adaptive_ms_format()),
            (_REL, adaptive_ms_format()),
            (_LIM, db_format()),
            (Symbol("gate_thr"), mda_gate_thr_format()),
            (Symbol("gate_att"), adaptive_ms_format()),
            (Symbol("gate_rel"), adaptive_ms_format()),
        ),
    )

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

_SYMS = {
    "thr": Symbol("thr"),
    "rat": Symbol("rat"),
    "kn": Symbol("kn"),
    "mak": Symbol("mak"),
    "att": Symbol("att"),
    "rel": Symbol("rel"),
    "sidech": Symbol("sidech"),
}


class AcompPanel(CompressorPanel):
    SPEC = CompressorSpec(
        thr_sym=_SYMS["thr"],
        rat_sym=_SYMS["rat"],
        mak_sym=_SYMS["mak"],
        kn_sym=_SYMS["kn"],
        att_sym=_SYMS["att"],
        rel_sym=_SYMS["rel"],
        law=DecibelKneeLaw(_SYMS["thr"], _SYMS["rat"], _SYMS["mak"], _SYMS["kn"]),
        extras=(_SYMS["sidech"],),
        formatters=(
            (_SYMS["thr"], db_format()),
            (_SYMS["kn"], db_format()),
            (_SYMS["rat"], ratio_format()),
            (_SYMS["mak"], db_format(plus_strip=True)),
            (_SYMS["att"], ms_format()),
            (_SYMS["rel"], ms_format()),
        ),
    )

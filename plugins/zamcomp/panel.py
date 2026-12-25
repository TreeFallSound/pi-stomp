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


class ZamCompPanel(CompressorPanel):
    SPEC = CompressorSpec(
        thr_sym=Symbol("thr"),
        rat_sym=Symbol("rat"),
        mak_sym=Symbol("mak"),
        kn_sym=Symbol("kn"),
        att_sym=Symbol("att"),
        rel_sym=Symbol("rel"),
        law=DecibelKneeLaw(Symbol("thr"), Symbol("rat"), Symbol("mak"), Symbol("kn")),
        extras=(Symbol("slew"), Symbol("sidech")),
        formatters=(
            (Symbol("thr"), db_format()),
            (Symbol("kn"), db_format()),
            (Symbol("rat"), ratio_format()),
            (Symbol("mak"), db_format(plus_strip=True)),
            (Symbol("att"), ms_format()),
            (Symbol("rel"), ms_format()),
        ),
    )

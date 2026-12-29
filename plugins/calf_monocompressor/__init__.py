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

"""Calf Mono Compressor: full-screen panel with live GR meter."""

from __future__ import annotations

from plugins.calf_monocompressor.panel import CalfCompressorPanel, CalfMonoCompressorPanel
from plugins.customization import PluginCustomization, register

CALF_MONOCOMPRESSOR_URI = "http://calf.sourceforge.net/plugins/MonoCompressor"
CALF_COMPRESSOR_URI = "http://calf.sourceforge.net/plugins/Compressor"

register(
    CALF_MONOCOMPRESSOR_URI,
    customization=PluginCustomization(
        panel_cls=CalfMonoCompressorPanel,
        display_name="Calf Mono Compressor",
    ),
)
register(
    CALF_COMPRESSOR_URI,
    customization=PluginCustomization(
        panel_cls=CalfCompressorPanel,
        display_name="Calf Compressor",
    ),
)

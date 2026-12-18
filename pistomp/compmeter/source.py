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

"""Audio sources for the compressor GR-meter tap.

A source hands each period's paired (input, output) buffers — the compressor's
dry input and processed output — to a callback, normally ``TapWriter.write``.
``DualJackSource`` taps two JACK ports; ``pistomp.compmeter.tone`` synthesises a
known pair for headless tests.
"""

from __future__ import annotations

from typing import Any, Callable, Protocol

from pistomp.compmeter.ring import AudioBuffer

# on_period(in_buf, out_buf, frames): raw float32 bytes of equal length.
PeriodCallback = Callable[[AudioBuffer, AudioBuffer, int], Any]


class PairedAudioSource(Protocol):
    def start(self, on_period: PeriodCallback) -> None: ...
    def stop(self) -> None: ...


class DualJackSource:
    """Taps the compressor's input and output audio from two JACK ports."""

    def __init__(
        self,
        in_port: str,
        out_port: str,
        *,
        name: str = "pistomp-compmeter",
    ) -> None:
        self._in_port = in_port
        self._out_port = out_port
        self._client_name = name
        self._client = None
        self._on_period: PeriodCallback | None = None

    def start(self, on_period: PeriodCallback) -> None:
        import jack  # type: ignore[import-untyped]

        self._on_period = on_period
        self._client = jack.Client(self._client_name, no_start_server=True)

        p_in = self._client.inports.register("comp_in")
        p_out = self._client.inports.register("comp_out")

        @self._client.set_process_callback
        def process(frames: int) -> None:
            cb = self._on_period
            if cb is not None:
                cb(p_in.get_buffer(), p_out.get_buffer(), frames)  # pyright: ignore[reportAttributeAccessIssue]

        self._client.activate()
        self._client.connect(self._resolve_source(self._in_port), p_in)
        self._client.connect(self._resolve_source(self._out_port), p_out)

    def stop(self) -> None:
        if self._client is not None:
            self._on_period = None  # silence callback before teardown (JACK deadlock guard)
            try:
                self._client.deactivate()
                self._client.close()
            except Exception:
                pass
            self._client = None
    def _resolve_source(self, port_name: str) -> str:
        """JACK connections only run output→input. ``port_name`` (e.g. a plugin's
        own audio-in port) may itself be an input, so tap whatever feeds it instead.
        """
        assert self._client is not None
        port = self._client.get_port_by_name(port_name)
        if port.is_input:
            # Not our own port, so OwnPort.connections isn't available —
            # get_all_connections works for any port, foreign or not.
            upstream = self._client.get_all_connections(port)
            if upstream:
                return upstream[0].name
        return port_name


def build_source(
    spec: str,
    in_port: str,
    out_port: str,
    *,
    name: str = "pistomp-compmeter",
) -> PairedAudioSource:
    """Parse a source spec. ``jack`` taps the ports; ``tone[:gain_db]`` synthesises."""
    if spec == "jack":
        return DualJackSource(in_port, out_port, name=name)
    if spec.startswith("tone"):
        # Deferred: the tone source needs numpy, which the JACK tap must not load.
        from pistomp.compmeter.tone import PairedToneSource

        _, _, rest = spec.partition(":")
        gain_db = float(rest) if rest else -6.0
        return PairedToneSource(out_gain_db=gain_db)
    raise ValueError(f"Unknown compmeter source spec: {spec!r}")

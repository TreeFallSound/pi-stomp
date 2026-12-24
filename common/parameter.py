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

from collections import deque
from collections.abc import Callable, Mapping
from enum import Enum
from typing import NewType, NotRequired, TypedDict, TYPE_CHECKING
import math
import time
import common.util as util

if TYPE_CHECKING:
    from common.param_source import ParamSink

# strings as they appear in TTL files
TTL_ENUMERATION = "enumeration"
TTL_INTEGER = "integer"
TTL_LOGARITHMIC = "logarithmic"
TTL_TAPTEMPO = "tapTempo"
TTL_TOGGLED = "toggled"

# Identifies a Parameter: the key of plugin.parameters, ParamEffect.symbol,
# edit_symbol(). Usually an LV2 port symbol (":bypass", "gain"); also an ALSA
# mixer control ("MASTER") or a synthesized id ("external_1_7"). Never a
# shortName — that's free text, and the two coincide often enough to hide it.
# Cast with Symbol(...) only at ingress (raw JSON, WS parse, synthesized ids).
Symbol = NewType("Symbol", str)

BYPASS_SYMBOL = Symbol(":bypass")


class Ranges(TypedDict):
    minimum: NotRequired[float]
    maximum: NotRequired[float]
    default: NotRequired[float]


class Units(TypedDict):
    symbol: NotRequired[str]
    label: NotRequired[str]


class ScalePoint(TypedDict):
    label: str
    value: float


class MidiCC(TypedDict):
    """A port's MIDI-CC addressing, as mod-ui's pedalboard JSON and the
    midi_map WS message report it. channel -1 is the "unmapped" sentinel;
    hasRanges guards minimum/maximum for old bundles that predate the range
    fields (utils.py PedalboardMidiControl)."""

    channel: int
    control: int
    hasRanges: NotRequired[bool]
    minimum: NotRequired[float]
    maximum: NotRequired[float]


class PortInfo(TypedDict):
    """One row of an LV2 plugin's control-input ports, as mod-ui reports it."""

    symbol: str
    name: NotRequired[str]
    shortName: NotRequired[str]
    designation: NotRequired[str]
    ranges: NotRequired[Ranges]
    units: NotRequired[Units]
    properties: NotRequired[list[str]]
    scalePoints: NotRequired[list[ScalePoint]]


# mod-ui calls these "badports" and excludes them from its own GUI (mod/host.py),
# keeping their values in `valports`. We hide them the same way, for the same reason.
# The `enabled` port especially: mod-host writes the *inverse* of the bypass value
# into it (effects.c), so it isn't merely redundant with :bypass — it IS :bypass, and
# exposing it hands the user a knob that silently desyncs bypass.
HIDDEN_DESIGNATIONS = frozenset(
    {
        "http://lv2plug.in/ns/lv2core#enabled",
        "http://lv2plug.in/ns/lv2core#freeWheeling",
        "http://ardour.org/lv2/processing#enable",
        "http://lv2plug.in/ns/ext/time#beatsPerBar",
        "http://lv2plug.in/ns/ext/time#beatsPerMinute",
        "http://lv2plug.in/ns/ext/time#speed",
    }
)


def is_hidden_port(plugin_info: PortInfo) -> bool:
    """A port the plugin exposes but no UI should paint."""
    if "notOnGUI" in (plugin_info.get("properties") or []):
        return True
    return plugin_info.get("designation", "") in HIDDEN_DESIGNATIONS


class Type(Enum):
    DEFAULT = 0  # No explicitly defined type (eg. linear float)
    ENUMERATION = 1
    INTEGER = 2
    LOGARITHMIC = 3
    TAPTEMPO = 4
    TOGGLED = 5


class Parameter:
    def __init__(
        self,
        plugin_info: PortInfo,
        value: float,
        binding: str | None,
        instance_id: str | None = None,
        binding_range: tuple[float, float] | None = None,
        value_names: Mapping[int, str] | None = None,
    ):
        symbol = plugin_info.get("symbol")
        if not symbol:
            raise ValueError(f"LV2 port has no symbol: {plugin_info!r}")
        self.symbol: Symbol = Symbol(symbol)
        self.name: str = plugin_info.get("shortName") or plugin_info.get("name") or symbol
        self.hidden: bool = is_hidden_port(plugin_info)

        ranges = plugin_info.get("ranges") or Ranges()
        self.declared_minimum: float = float(ranges.get("minimum", 0.0))
        self.declared_maximum: float = float(ranges.get("maximum", 1.0))
        # minimum/maximum are the *effective* extents: the plugin's declared LV2
        # range, unless a MIDI-CC binding carries a custom sub-range
        self.minimum: float
        self.maximum: float
        self.minimum, self.maximum = binding_range or (self.declared_minimum, self.declared_maximum)
        # mod-ui normalises the TTL and always emits all three ranges; the
        # fallbacks only serve the params we synthesise (bypass, volume, VU).
        self.default: float = float(ranges.get("default", self.declared_minimum))

        # Reactive value. Writes go through reconcile/preview/commit, never a raw
        # setter — the verb names the provenance (see those methods). _confirmed
        # is the last value the single writer (mod-ui) accepted — echoed, or sent
        # by a commit that left — and the value a failed commit rolls back to.
        self._observers: list[Callable[[Parameter], None]] = []
        self._committed_observers: list[Callable[[Parameter], None]] = []
        self._value: float = float(value)
        self._confirmed: float = float(value)
        # Each local value change starts a generation. Echo-producing transports
        # record the value they sent; an echo of an older generation is an
        # acknowledgement of work already superseded, not a new state.
        self._generation: int = 0
        self._pending_echoes: deque[tuple[float, int, float]] = deque(maxlen=128)
        self.binding: str | None = binding
        # mod-ui's "channel:controller" mapping, whether or not a control of ours
        # owns it; binding is only the owned subset.
        self.midi_address: str | None = binding
        self.instance_id: str | None = instance_id.lstrip("/") if instance_id else instance_id
        self.type = Type.DEFAULT
        self.enum_values: list[ScalePoint] = []
        # Labels for the LCD only. Unlike enum_values, they don't limit or order
        # the values, and may have gaps.
        self.value_names: Mapping[int, str] = value_names or {}
        # Logarithmic taper is independent of the discrete type: an integer
        # port can also be logarithmic (Degrade's Rate, Post Filter). The type
        # still drives step resolution (one notch per integer), but the graph
        # curve and the step taper follow the log flag.
        self.is_logarithmic: bool = False

        units_info = plugin_info.get("units") or Units()
        self.unit_symbol: str | None = units_info.get("symbol")

        properties = plugin_info.get("properties") or []
        self.is_trigger = "trigger" in properties
        if len(properties) > 0:
            if TTL_LOGARITHMIC in properties:
                self.is_logarithmic = True
            if TTL_ENUMERATION in properties:
                self.enum_values = plugin_info.get("scalePoints") or []
                self.type = Type.ENUMERATION
            elif TTL_TOGGLED in properties:
                self.type = Type.TOGGLED
            elif TTL_INTEGER in properties:
                self.type = Type.INTEGER
            elif TTL_LOGARITHMIC in properties:
                self.type = Type.LOGARITHMIC
            elif TTL_TAPTEMPO in properties:
                self.type = Type.TAPTEMPO

    @property
    def declared_extents(self) -> tuple[float, float]:
        return self.declared_minimum, self.declared_maximum

    @property
    def value(self) -> float:
        return self._value

    def reconcile(self, value: float) -> None:
        """Adopt the single writer's value: repaint, mark confirmed, commit,
        publish nothing. The commit fires even at an unchanged value — a mod-ui
        echo confirming what we optimistically previewed still has to refresh a
        keycap the preview left alone. An echo matching an older local send is
        stale and only consumed; an unmatched value is another writer and starts
        a new generation, invalidating delayed echoes of ours."""
        echo_generation = self._consume_own_echo(value)
        if echo_generation is not None:
            if echo_generation != self._generation:
                return
        else:
            self._generation += 1
        self._confirmed = value
        self._set(value)
        self._notify_committed()

    def preview(self, value: float) -> None:
        """An optimistic local move not yet committed — a knob mid-turn whose CC
        emit is the real send, a footswitch keycap already toggled by the press.
        Repaints live observers; does not settle; publishes nothing."""
        if self._set(value):
            self._generation += 1

    def commit(self, value: float, sink: ParamSink | None) -> bool:
        """A finished local edit: repaint, publish through *sink*, then commit.
        Returns False and rolls back to the last confirmed value, without
        committing observers, if the send never leaves — otherwise the LCD would
        show a number mod-ui never applied."""
        if self._set(value):
            self._generation += 1
        if sink is not None and not sink(self):
            if self._set(self._confirmed):
                self._generation += 1
            return False
        self._confirmed = value
        self._notify_committed()
        return True

    @property
    def has_pending_echoes(self) -> bool:
        return bool(self._pending_echoes)

    def expect_echo(self, value: float) -> None:
        """Record a value an echo-producing transport just sent for this edit."""
        # Value-only matching must not reserve a CC value indefinitely.
        self._pending_echoes.append((time.monotonic() + 0.25, self._generation, value))

    def _consume_own_echo(self, value: float) -> int | None:
        if not self._pending_echoes:
            return None
        now = time.monotonic()
        while self._pending_echoes and self._pending_echoes[0][0] <= now:
            self._pending_echoes.popleft()
        for i, (_, generation, expected) in enumerate(self._pending_echoes):
            if math.isclose(expected, value, rel_tol=1e-5, abs_tol=1e-4):
                for _ in range(i + 1):
                    self._pending_echoes.popleft()
                return generation
        return None

    def _set(self, value: float) -> bool:
        if value == self._value:
            return False
        self._value = value
        for observe in self._observers:
            observe(self)
        return True

    def _notify_committed(self) -> None:
        for observe in self._committed_observers:
            observe(self)

    def set_binding_range(self, binding_range: tuple[float, float]) -> None:
        """Set the physical-control extents without changing the port value."""
        if (self.minimum, self.maximum) != binding_range:
            self.minimum, self.maximum = binding_range

    def clear_binding_range(self) -> None:
        """Restore physical-control extents to the declared LV2 range."""
        declared = (self.declared_minimum, self.declared_maximum)
        if (self.minimum, self.maximum) != declared:
            self.minimum, self.maximum = declared

    def subscribe(self, cb: Callable[[Parameter], None]) -> Callable[[], None]:
        """Register *cb* to fire on every changed-value write. Returns its own
        unsubscriber. An unchanged write (v == current) does not notify."""
        self._observers.append(cb)

        def _unsub() -> None:
            try:
                self._observers.remove(cb)
            except ValueError:
                pass

        return _unsub

    def on_commit(self, cb: Callable[[Parameter], None]) -> Callable[[], None]:
        """Register *cb* for committed values only — a reconcile or a committed
        edit, never a bare preview — fired unconditionally, even when the value
        is unchanged. Stateful presentation (a footswitch keycap) uses this so it
        tracks confirmed state, not a mid-scrub. Returns its own unsubscriber."""
        self._committed_observers.append(cb)

        def _unsub() -> None:
            try:
                self._committed_observers.remove(cb)
            except ValueError:
                pass

        return _unsub

    def get_enum_value_list(self) -> list[tuple[str, float]]:
        return [(v["label"], v["value"]) for v in self.enum_values]

    @property
    def has_choices(self) -> bool:
        """The player picks from a list, rather than sweeping a range."""
        return self.type in (Type.ENUMERATION, Type.TOGGLED) or bool(self.value_names)

    def choices(self) -> list[tuple[str, float]]:
        if self.type is Type.TOGGLED:
            return [("On", 1), ("Off", 0)]
        if self.type is Type.ENUMERATION:
            return self.get_enum_value_list()
        return [
            (f"{v} {self.value_names.get(v, '')}".rstrip(), v)
            for v in range(round(self.minimum), round(self.maximum) + 1)
        ]

    def is_ordered_enum(self) -> bool:
        """An enumeration that reads as a magnitude rather than a categorical
        pick: its scale points are a contiguous ascending integer ramp (Filter
        Order 1/2/3, Compressor Mode Light/Mild/Heavy). Only these map cleanly
        onto an arc ring — and ParameterSteps' even spacing across [min,max]
        assumes exactly this shape."""
        if self.type != Type.ENUMERATION or len(self.enum_values) < 2:
            return False
        return all(v["value"] == self.minimum + i for i, v in enumerate(self.enum_values))

    def format_value(self, value) -> str:
        """The numeric text alone. Callers that lay value and unit out
        separately (arc dials) need them unglued."""
        if self.type == Type.INTEGER or self.type == Type.TOGGLED or self.type == Type.ENUMERATION:
            return "%d" % round(float(value))
        return util.format_float(value)

    def format(self, value):
        text = self.format_value(value)
        if self.unit_symbol:
            text = f"{text} {self.unit_symbol}"
        return text

    def name_of(self, value: float) -> str | None:
        return self.value_names.get(round(value))

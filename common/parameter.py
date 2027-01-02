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

import math
from collections.abc import Callable
from enum import Enum
from typing import NewType, NotRequired, TypedDict, TYPE_CHECKING, cast
import common.util as util

if TYPE_CHECKING:
    from common.param_source import ParamSink

# strings as they appear in TTL files
TTL_ENUMERATION = "enumeration"
TTL_INTEGER = "integer"
TTL_LOGARITHMIC = "logarithmic"
TTL_SAMPLERATE = "sampleRate"
TTL_TAPTEMPO = "tapTempo"
TTL_TOGGLED = "toggled"

# Steps for a continuous parameter. Matches the 0-127 MIDI CC range, so a full
# sweep of a CC-bound encoder emits every distinct MIDI value.
CONTINUOUS_STEPS = 128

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


def resolve_port_info(plugin_info: PortInfo, sample_rate: float) -> PortInfo:
    """Make LV2 sample-rate-relative bounds absolute; defaults are already absolute."""
    if TTL_SAMPLERATE not in (plugin_info.get("properties") or []):
        return plugin_info
    ranges = plugin_info.get("ranges") or {}
    resolved = dict(plugin_info)
    resolved["ranges"] = {
        **ranges,
        "minimum": float(ranges.get("minimum", 0.0)) * sample_rate,
        "maximum": float(ranges.get("maximum", 1.0)) * sample_rate,
    }
    return cast(PortInfo, resolved)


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
        # mod-ui's "channel:controller" mapping, whether or not a control of ours sends it.
        self.binding: str | None = binding
        self.instance_id: str | None = instance_id.lstrip("/") if instance_id else instance_id
        self.type = Type.DEFAULT
        self.enum_values: list[ScalePoint] = []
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
        keycap the preview left alone."""
        self._confirmed = value
        self._set(value)
        self._notify_committed()

    def preview(self, value: float) -> None:
        """An optimistic local move not yet committed — a knob mid-turn whose CC
        emit is the real send, a footswitch keycap already toggled by the press.
        Repaints live observers; does not settle; publishes nothing."""
        self._set(value)

    def commit(self, value: float, sink: ParamSink | None) -> bool:
        """A finished local edit: repaint, publish through *sink*, then commit.
        Returns False and rolls back to the last confirmed value, without
        committing observers, if the send never leaves — otherwise the LCD would
        show a number mod-ui never applied."""
        self._set(value)
        if sink is not None and not sink(self):
            self._set(self._confirmed)
            return False
        self._confirmed = value
        self._notify_committed()
        return True

    def _set(self, value: float) -> None:
        if value == self._value:
            return
        self._value = value
        for observe in self._observers:
            observe(self)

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
        return self.type in (Type.ENUMERATION, Type.TOGGLED)

    def choices(self) -> list[tuple[str, float]]:
        if self.type is Type.TOGGLED:
            return [("On", 1), ("Off", 0)]
        return self.get_enum_value_list()

    def is_ordered_enum(self) -> bool:
        """Contiguous integer scale points spanning the declared linear dial grid."""
        count = len(self.enum_values)
        if self.type != Type.ENUMERATION or count < 2 or self.is_logarithmic:
            return False
        lo, hi = self.declared_extents
        return lo.is_integer() and hi == lo + count - 1 and all(
            point["value"] == lo + i for i, point in enumerate(self.enum_values)
        )

    def _detent(self, value: float, extents: tuple[float, float]) -> float:
        """How far one detent moves a continuous parameter that is at ``value``."""
        lo, hi = extents
        if self.is_logarithmic and 0.0 < lo < hi:
            return value * math.log(hi / lo) / (CONTINUOUS_STEPS - 1)
        return (hi - lo) / (CONTINUOUS_STEPS - 1)

    def format_value(self, value: float, extents: tuple[float, float] | None = None) -> str:
        """The numeric text alone. Callers that lay value and unit out
        separately (arc dials) need them unglued. ``extents``: the range the
        control covers, if not all of it."""
        if self.type == Type.INTEGER or self.type == Type.TOGGLED or self.type == Type.ENUMERATION:
            return "%d" % round(float(value))
        return util.format_float(value, self._detent(value, extents or self.declared_extents))

    def format(self, value: float, extents: tuple[float, float] | None = None) -> str:
        text = self.format_value(value, extents)
        if self.unit_symbol:
            text = f"{text} {self.unit_symbol}"
        return text

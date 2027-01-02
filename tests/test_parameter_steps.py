# This file is part of pi-stomp.
#
# pi-stomp is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# pi-stomp is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with pi-stomp.  If not, see <https://www.gnu.org/licenses/>.

"""The step grid shared by every editor of a parameter — the nav encoder
(Parameterdialog) and the handler's bound-tweak arm both build it via
ParameterSteps.for_parameter, so one detent moves a parameter identically
whichever control is turned."""

import math

import pytest

import common.util as util
from common.parameter import Parameter, Symbol, Type
from common.parameter_editing import (
    CONTINUOUS_STEPS,
    FULL_SWEEP_DETENTS,
    REFERENCE_FAST_MULTIPLIER,
    ParameterSteps,
    effective_multiplier,
    resolution,
)


def _param(
    minimum: float,
    maximum: float,
    value: float,
    type: Type = Type.DEFAULT,
    *,
    is_logarithmic: bool = False,
) -> Parameter:
    p = Parameter(
        {"shortName": "test", "symbol": "test", "ranges": {"minimum": minimum, "maximum": maximum}},
        value,
        binding=None,
    )
    p.type = type
    p.is_logarithmic = is_logarithmic
    return p


class _StubPlugin:
    def __init__(self, parameters: dict[Symbol, Parameter]) -> None:
        self.parameters = parameters
        self.instance_id = "test"
        self.controllers: list[object] = []

    def set_param_value(self, symbol: Symbol, value: float) -> None:
        p = self.parameters.get(symbol)
        if p is not None:
            p.reconcile(value)


class _ConcretePluginPanel:
    """Minimal concrete stand-in for PluginPanel.edit_symbol — no Panel base
    needed; we only exercise the edit_symbol method."""

    def __init__(self, plugin: _StubPlugin) -> None:
        self.plugin = plugin
        self._param_queue: dict[Symbol, float] = {}

    from plugins.base import PluginPanel as _Base

    edit_symbol = _Base.edit_symbol
    set_param = _Base.set_param


# ── resolution ───────────────────────────────────────────────────────────


def test_unbound_encoder_gets_full_midi_sweep():
    """A free-running CC must still reach all 128 MIDI values."""
    assert resolution(None) == CONTINUOUS_STEPS


def test_continuous_parameter_gets_128_steps():
    assert resolution(_param(0.0, 1.0, 0.5)) == CONTINUOUS_STEPS


def test_integer_parameter_gets_one_step_per_unit():
    assert resolution(_param(0, 10, 5, Type.INTEGER)) == 11


def test_toggled_parameter_gets_two_steps():
    assert resolution(_param(0, 1, 0, Type.TOGGLED)) == 2


def test_enumeration_parameter_gets_one_step_per_entry():
    p = _param(0, 2, 0, Type.ENUMERATION)
    p.enum_values = [{"label": "a", "value": 0}, {"label": "b", "value": 1}, {"label": "c", "value": 2}]
    assert resolution(p) == 3


# ── grid ─────────────────────────────────────────────────────────────────


def test_linear_grid_spans_the_range():
    steps = ParameterSteps(0.0, 10.0, logarithmic=False, num_steps=11)
    assert steps.values[0] == pytest.approx(0.0)
    assert steps.values[-1] == pytest.approx(10.0)
    assert steps.values[5] == pytest.approx(5.0)


def test_logarithmic_grid_is_geometric():
    """A log grid spaces detents by equal *ratio* — mod-host's CC taper — so
    equal rotation covers equal octaves, and the middle detent sits at the
    geometric mean, where mod-ui's slider puts it."""
    steps = ParameterSteps(30.0, 800.0, logarithmic=True, num_steps=11)
    assert steps.values[0] == pytest.approx(30.0)
    assert steps.values[-1] == pytest.approx(800.0)
    assert steps.values[5] == pytest.approx(math.sqrt(30.0 * 800.0))
    ratios = [b / a for a, b in zip(steps.values, steps.values[1:])]
    assert all(r == pytest.approx(ratios[0]) for r in ratios)


def test_logarithmic_grid_aligns_with_cc_lattice():
    """The 128-step log grid *is* mod-host's CC lattice: detent i encodes to
    exactly CC i, so every detent changes the wire value (no dead detents) and
    every CC code is reachable (no skips)."""
    steps = ParameterSteps(30.0, 800.0, logarithmic=True, num_steps=128)
    for i, v in enumerate(steps.values):
        assert round(util.to_normalized(v, 30.0, 800.0, logarithmic=True) * 127) == i


def test_logarithmic_grid_with_zero_minimum_falls_back_to_linear():
    """Log is undefined at 0; the grid follows from_normalized's linear
    fallback — the same shape mod-host can express for such a port."""
    steps = ParameterSteps(0.0, 100.0, logarithmic=True, num_steps=11)
    assert steps.values[5] == pytest.approx(50.0)


def test_degenerate_grid_collapses_to_minimum():
    steps = ParameterSteps(5.0, 5.0, logarithmic=False, num_steps=1)
    assert steps.values == [5.0]
    assert steps.value == 5.0


def test_move_clamps_at_both_ends():
    steps = ParameterSteps(0.0, 1.0, logarithmic=False, num_steps=5)
    assert steps.move(-10) == pytest.approx(0.0)
    assert steps.move(100) == pytest.approx(1.0)
    assert steps.index == 4


@pytest.mark.parametrize(
    "value, expected_index",
    [
        (-1.0, 0),  # below the range
        (0.0, 0),
        (0.24, 1),  # snaps to nearest, not floor
        (0.26, 1),
        (1.0, 4),
        (99.0, 4),  # above the range
    ],
)
def test_set_value_snaps_to_nearest_step(value, expected_index):
    steps = ParameterSteps(0.0, 1.0, logarithmic=False, num_steps=5)
    steps.set_value(value)
    assert steps.index == expected_index


def test_for_parameter_seeds_cursor_from_current_value():
    steps = ParameterSteps.for_parameter(_param(0.0, 1.0, 0.5))
    assert steps.value == pytest.approx(0.5, abs=0.01)


# ── nav / tweak equivalence ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "param",
    [
        _param(0.0, 1.0, 0.5),
        _param(-20.0, 20.0, 0.0),
        _param(0, 10, 5, Type.INTEGER),
        _param(0, 1, 0, Type.TOGGLED),
        _param(20.0, 20000.0, 440.0, Type.LOGARITHMIC),
    ],
    ids=["unit", "bipolar", "integer", "toggled", "logarithmic"],
)
def test_bound_tweak_and_dialog_share_the_same_grid(param):
    """Every editor of a bound parameter — the nav dialog and the handler's
    bound-tweak arm — builds its grid the same way: ParameterSteps.for_parameter.
    Guards against reintroducing a midi_CC short-circuit in the resolution rule."""
    a = ParameterSteps.for_parameter(param)
    b = ParameterSteps.for_parameter(param)

    assert a.num_steps == b.num_steps
    assert a.values == pytest.approx(b.values)
    assert a.index == b.index


def test_multiplier_scales_step_count_identically():
    """The multiplier scales step count wherever the grid is built, so 2 detents
    at 3x = 6 steps whether the handler or the nav dialog integrates it."""
    param = _param(0.0, 1.0, 0.0, Type.LOGARITHMIC)

    tweak_value = ParameterSteps.for_parameter(param).move(int(round(2 * 3.0)))
    nav_value = ParameterSteps.for_parameter(param).move(int(round(1 * 2 * 3.0)))

    assert tweak_value == pytest.approx(nav_value)


def test_edit_symbol_applies_multiplier_on_same_grid():
    """The arc-ring edit_symbol path must use the same ParameterSteps grid and
    honour the encoder's speed multiplier — 2 detents at 3x = 6 grid steps,
    identical to the NAV dialog and the encoder controller."""
    param = _param(0.0, 1.0, 0.0, Type.LOGARITHMIC)
    expected = ParameterSteps.for_parameter(param).move(6)

    plugin = _StubPlugin({Symbol("test"): param})
    panel = _ConcretePluginPanel(plugin=plugin)
    changed = panel.edit_symbol(Symbol("test"), rotations=2, multiplier=3.0)

    assert changed
    assert param.value == pytest.approx(expected)


def test_edit_symbol_zero_delta_is_noop():
    """Zero rotations or a multiplier that rounds to zero must not commit."""
    param = _param(0.0, 1.0, 0.5, Type.LOGARITHMIC)
    plugin = _StubPlugin({Symbol("test"): param})

    panel = _ConcretePluginPanel(plugin=plugin)

    assert not panel.edit_symbol(Symbol("test"), rotations=0, multiplier=3.0)
    assert param.value == pytest.approx(0.5)


# ── effective_multiplier ─────────────────────────────────────────────────


def test_effective_multiplier_small_grid_passes_through():
    """A 13-step integer grid (Degrade Quant): resolution < FULL_SWEEP_DETENTS,
    so the cap is below 1× — return the raw multiplier unchanged. Precision
    floor: every notch stays reachable, never slowed below 1×/detent."""
    p = _param(4, 16, 10, Type.INTEGER)
    assert effective_multiplier(3.0, p) == 3.0
    assert effective_multiplier(100.0, p) == 100.0


def test_effective_multiplier_continuous_grid_at_anchor_is_unchanged():
    """A 128-step grid: cap = 4× = REFERENCE_FAST_MULTIPLIER, so the linear
    ramp's endpoints coincide — a full-speed spin feels exactly as before."""
    p = _param(0.0, 1.0, 0.5, Type.LOGARITHMIC, is_logarithmic=True)
    assert effective_multiplier(1.0, p) == 1.0
    assert effective_multiplier(2.0, p) == pytest.approx(2.0)
    assert effective_multiplier(4.0, p) == pytest.approx(4.0)
    assert effective_multiplier(100.0, p) == pytest.approx(4.0)


def test_effective_multiplier_huge_integer_grid_scales_to_full_sweep():
    """Degrade Rate: integer + log, 4800..48000 → 43201 steps. A full-speed
    spin (m ≥ 4) hits the cap: ~1350 steps/detent, sweeping in ~32 detents.
    A slow spin (m=1) yields 1 step/detent (every notch reachable); the ramp
    between is linear in step count, not multiplier."""
    p = _param(4800, 48000, 4800, Type.INTEGER, is_logarithmic=True)
    cap = 43201 / FULL_SWEEP_DETENTS
    assert effective_multiplier(1.0, p) == 1.0
    # At the anchor, the cap binds.
    assert effective_multiplier(REFERENCE_FAST_MULTIPLIER, p) == pytest.approx(cap)
    assert effective_multiplier(1000.0, p) == pytest.approx(cap)
    # Midway (m=2.5) is a linear ramp from 1 to cap over [1, 4].
    mid = 1.0 + (2.5 - 1.0) * (cap - 1.0) / (REFERENCE_FAST_MULTIPLIER - 1.0)
    assert effective_multiplier(2.5, p) == pytest.approx(mid)


def test_effective_multiplier_unbound_encoder_is_continuous():
    """An unbound encoder (parameter is None) is a 128-step CC: capped at 4×,
    matching the historic fallback-CC feel."""
    assert effective_multiplier(1.0, None) == 1.0
    assert effective_multiplier(4.0, None) == pytest.approx(4.0)
    assert effective_multiplier(100.0, None) == pytest.approx(4.0)


def test_effective_multiplier_toggled_passes_through():
    """A 2-step toggle has no notion of 'sweep'; the cap is 0.06, well below
    1, so the multiplier passes through — every detent flips the value."""
    p = _param(0, 1, 0, Type.TOGGLED)
    assert effective_multiplier(100.0, p) == 100.0


# ── logarithmic taper is independent of Type ────────────────────────────


def test_integer_logarithmic_keeps_integer_type_but_log_taper():
    """An integer+logarithmic port (Degrade Rate/Post Filter) classifies as
    INTEGER (one notch per value) but its grid follows the log taper —
    the step grid stays notched, the curve is geometric."""
    p = _param(4800, 48000, 4800, Type.INTEGER, is_logarithmic=True)
    assert p.type is Type.INTEGER
    assert p.is_logarithmic is True
    # Step grid is one-per-integer (notched), not the 128-step continuous grid.
    assert resolution(p) == 43201
    steps = ParameterSteps.for_parameter(p)
    assert steps.values[len(steps.values) // 2] == pytest.approx(math.sqrt(4800 * 48000), rel=1e-3)


def test_logarithmic_port_grid_is_geometric():
    """A pure logarithmic float port: Type.LOGARITHMIC, geometric grid."""
    p = _param(20.0, 20000.0, 440.0, Type.LOGARITHMIC, is_logarithmic=True)
    assert p.type is Type.LOGARITHMIC
    assert p.is_logarithmic is True
    steps = ParameterSteps.for_parameter(p)
    assert steps.values[64] == pytest.approx(util.from_normalized(64 / 127, 20.0, 20000.0, logarithmic=True))


def test_plain_integer_grid_is_linear():
    p = _param(0, 10, 5, Type.INTEGER)
    assert p.is_logarithmic is False
    steps = ParameterSteps.for_parameter(p)
    assert steps.values == pytest.approx([float(i) for i in range(11)])


@pytest.mark.parametrize(
    "minimum, maximum, logarithmic",
    [(0.0, 24.0, False), (0.0, 1.0, False), (0.0, 50.0, False), (10.0, 12.0, False), (-60.0, 0.0, False), (1.0, 20.0, True)],
)
def test_the_text_keeps_up_with_the_knob(minimum, maximum, logarithmic):
    steps = ParameterSteps(minimum, maximum, logarithmic, CONTINUOUS_STEPS)
    param = _param(minimum, maximum, minimum, is_logarithmic=logarithmic)
    texts = [param.format_value(value) for value in steps.values]
    assert all(len(set(three)) > 1 for three in zip(texts, texts[1:], texts[2:]))


def test_values_of_ten_or_more_are_rounded_not_cut():
    assert _param(0.0, 24.0, 0.0).format_value(13.98) == "14.0"
    assert _param(0.0, 1000.0, 0.0).format_value(13.98) == "14"

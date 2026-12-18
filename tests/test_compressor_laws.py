"""Unit tests for compressor transfer laws and their inversions."""

from __future__ import annotations

import math

import numpy as np
import pytest

from common.parameter import Symbol
from plugins.layouts.compressor_laws import (
    CalfCompressorLaw,
    CalfMonoCompressorLaw,
    CapsCompressLaw,
    DecibelKneeLaw,
    MdaDynamicsLaw,
    comp_output_db,
    mda_ratio_label,
)


def _db(x: float) -> float:
    return 20.0 * math.log10(x)


def test_decibel_law_matches_comp_output_db():
    xs = np.linspace(-60.0, 0.0, 61)
    expected = comp_output_db(xs, -24.0, 4.0, 6.0, 3.0)
    law = DecibelKneeLaw(Symbol("thr"), Symbol("rat"), Symbol("mak"), Symbol("kn"))
    curve = law.curve(
        {Symbol("thr"): -24.0, Symbol("rat"): 4.0, Symbol("kn"): 6.0, Symbol("mak"): 3.0}
    )
    got = curve.out_db(xs)
    assert isinstance(got, np.ndarray)
    np.testing.assert_allclose(got, expected, atol=1e-9)
    scalar = curve.out_db(-12.0)
    assert isinstance(scalar, float)
    assert scalar == pytest.approx(float(comp_output_db(np.array([-12.0]), -24.0, 4.0, 6.0, 3.0)[0]))
    assert curve.knee_span == pytest.approx((-27.0, -21.0))
    assert curve.threshold_db == -24.0
    assert curve.makeup_db == 3.0


def test_decibel_law_hard_knee():
    law = DecibelKneeLaw(Symbol("thr"), Symbol("rat"), Symbol("mak"), None)
    curve = law.curve({Symbol("thr"): -20.0, Symbol("rat"): 4.0, Symbol("mak"): 2.0})
    assert curve.knee_span is None
    assert curve.out_db(-30.0) == pytest.approx(-28.0)
    assert curve.out_db(-20.0) == pytest.approx(-18.0)
    assert curve.out_db(-4.0) == pytest.approx(-20.0 + 16.0 / 4.0 + 2.0)


def test_advanced_knee_is_one_sided():
    law = DecibelKneeLaw(Symbol("thr"), Symbol("rat"), Symbol("mak"), Symbol("kn"), knee_above=True)
    curve = law.curve({Symbol("thr"): -24.0, Symbol("rat"): 4.0, Symbol("kn"): 8.0, Symbol("mak"): 0.0})
    assert curve.knee_span == pytest.approx((-24.0, -16.0))
    assert curve.out_db(-24.0) == pytest.approx(-24.0)
    # Just below the threshold is still linear; inside the knee it bends.
    assert curve.out_db(-25.0) == pytest.approx(-25.0)
    assert curve.out_db(-20.0) < -20.0
    # Above the knee the slope is 1/ratio; continuity at the knee edge.
    y_hi = curve.out_db(-16.0)
    assert curve.out_db(-8.0) == pytest.approx(y_hi + 8.0 / 4.0)


def test_calf_compressor_conversions_and_mix():
    law = CalfCompressorLaw(
        Symbol("threshold"), Symbol("ratio"), Symbol("makeup"), Symbol("knee"), Symbol("mix")
    )
    values = {
        Symbol("threshold"): 0.125,
        Symbol("ratio"): 4.0,
        Symbol("makeup"): 2.0,
        Symbol("knee"): 2.828427125,
        Symbol("mix"): 1.0,
    }
    curve = law.curve(values)
    assert curve.threshold_db == pytest.approx(-18.0618, abs=1e-3)
    assert curve.knee_span is not None
    lo, hi = curve.knee_span
    assert hi - lo == pytest.approx(20.0 * math.log10(2.828427125), abs=1e-4)
    assert (lo + hi) / 2.0 == pytest.approx(curve.threshold_db, abs=1e-9)
    assert curve.makeup_db == pytest.approx(_db(2.0))
    # Low input sees makeup only, so GR is zero.
    assert curve.gr_db(-60.0) == pytest.approx(0.0, abs=1e-6)

    mixed = law.curve({**values, Symbol("mix"): 0.5})
    assert mixed.makeup_db == pytest.approx(_db(0.5 * 2.0 + 0.5), abs=1e-5)
    assert mixed.gr_db(-60.0) == pytest.approx(0.0, abs=1e-6)


def test_calf_mono_uses_its_own_quadratic_knee_width():
    law = CalfMonoCompressorLaw(
        Symbol("threshold"), Symbol("ratio"), Symbol("makeup"), Symbol("knee"), Symbol("mix")
    )
    curve = law.curve(
        {
            Symbol("threshold"): 0.125,
            Symbol("ratio"): 4.0,
            Symbol("makeup"): 1.0,
            Symbol("knee"): 2.828427125,
            Symbol("mix"): 1.0,
        }
    )
    assert curve.knee_span is not None
    lo, hi = curve.knee_span
    assert hi - lo == pytest.approx(8.0 * (2.828427125 - 0.99), abs=1e-6)


def test_caps_conversions_and_saturation():
    law = CapsCompressLaw(Symbol("threshold"), Symbol("strength"), Symbol("gain"))
    curve = law.curve(
        {Symbol("threshold"): 0.5, Symbol("strength"): 0.5, Symbol("gain"): 0.0}
    )
    assert curve.threshold_db == pytest.approx(64.0 * math.log10(0.5), abs=1e-6)
    assert curve.threshold_db == pytest.approx(-19.27, abs=0.01)
    theta = 0.5**3.2
    below_db = 20.0 * math.log10(theta * 0.9)
    assert curve.gr_db(below_db) == pytest.approx(0.0, abs=1e-9)
    # A small threshold and maximum input lets the term approach its floor.
    sat = law.curve({Symbol("threshold"): 0.0, Symbol("strength"): 1.0, Symbol("gain"): 0.0})
    assert sat.gr_db(0.0) == pytest.approx(24.082, abs=0.01)
    s = 0.5**1.4
    mid = law.curve({Symbol("threshold"): 0.0, Symbol("strength"): 0.5, Symbol("gain"): 0.0})
    assert mid.gr_db(0.0) == pytest.approx(24.082 * s, abs=0.01)


def test_mda_ratio_display_table():
    assert mda_ratio_label(-10.0) == "Limit"
    assert mda_ratio_label(0.5) == "0.5:1"
    assert mda_ratio_label(-17.0) == "-17.0:1"
    assert mda_ratio_label(-12.0).startswith("-") and mda_ratio_label(-12.0).endswith(":1")
    assert mda_ratio_label(-6.0).endswith(":1")
    assert not mda_ratio_label(-6.0).startswith("-")


def test_mda_overcompression_keeps_unity_below_threshold():
    law = MdaDynamicsLaw(
        Symbol("thresh"), Symbol("ratio"), Symbol("output"), Symbol("limiter"), Symbol("mix")
    )
    # Port -12 is in the overcompression region (internal ra > 1): above the
    # threshold output falls as input rises, but below it the plugin still
    # applies only makeup.
    curve = law.curve(
        {
            Symbol("thresh"): -16.0,
            Symbol("ratio"): -12.0,
            Symbol("output"): 4.0,
            Symbol("limiter"): 10.0,
            Symbol("mix"): 100.0,
        }
    )
    for in_db in (-40.0, -30.0, -25.0, -20.0):
        assert curve.out_db(in_db) == pytest.approx(in_db + 4.0, abs=1e-6)
        assert curve.gr_db(in_db) == pytest.approx(0.0, abs=1e-6)
    assert curve.out_db(-10.0) < curve.out_db(-14.0)


def test_mda_law_threshold_and_mix():
    law = MdaDynamicsLaw(
        Symbol("thresh"), Symbol("ratio"), Symbol("output"), Symbol("limiter"), Symbol("mix")
    )
    assert law.inverted == frozenset()
    mda = MdaDynamicsLaw(
        Symbol("thresh"),
        Symbol("ratio"),
        Symbol("output"),
        Symbol("limiter"),
        Symbol("mix"),
        inverted=frozenset({Symbol("ratio")}),
    )
    assert mda.inverted == frozenset({Symbol("ratio")})
    values = {
        Symbol("thresh"): -12.0,
        Symbol("ratio"): -10.0,
        Symbol("output"): 6.0,
        Symbol("limiter"): 10.0,
        Symbol("mix"): 100.0,
    }
    curve = mda.curve(values)
    assert curve.threshold_db == -12.0
    assert curve.makeup_db == pytest.approx(6.0, abs=1e-6)
    assert curve.gr_db(-40.0) == pytest.approx(0.0, abs=1e-6)
    assert curve.gr_db(-2.0) > 0.0
    mixed = mda.curve({**values, Symbol("mix"): 50.0})
    assert mixed.makeup_db == pytest.approx(_db(0.5 * 10.0 ** (6.0 / 20.0) + 0.5), abs=1e-5)
    assert mixed.gr_db(-40.0) == pytest.approx(0.0, abs=1e-6)


def _all_laws():
    return [
        (
            DecibelKneeLaw(Symbol("thr"), Symbol("rat"), Symbol("mak"), Symbol("kn")),
            {Symbol("thr"): -24.0, Symbol("rat"): 4.0, Symbol("kn"): 6.0, Symbol("mak"): 3.0},
        ),
        (
            DecibelKneeLaw(Symbol("thr"), Symbol("rat"), Symbol("mak"), Symbol("kn"), knee_above=True),
            {Symbol("thr"): -24.0, Symbol("rat"): 4.0, Symbol("kn"): 8.0, Symbol("mak"): 3.0},
        ),
        (
            CalfCompressorLaw(
                Symbol("threshold"), Symbol("ratio"), Symbol("makeup"), Symbol("knee"), Symbol("mix")
            ),
            {
                Symbol("threshold"): 0.125,
                Symbol("ratio"): 4.0,
                Symbol("makeup"): 1.5,
                Symbol("knee"): 2.0,
                Symbol("mix"): 1.0,
            },
        ),
        (
            CalfMonoCompressorLaw(
                Symbol("threshold"), Symbol("ratio"), Symbol("makeup"), Symbol("knee"), Symbol("mix")
            ),
            {
                Symbol("threshold"): 0.125,
                Symbol("ratio"): 4.0,
                Symbol("makeup"): 1.5,
                Symbol("knee"): 2.0,
                Symbol("mix"): 1.0,
            },
        ),
        (
            CapsCompressLaw(Symbol("threshold"), Symbol("strength"), Symbol("gain")),
            {Symbol("threshold"): 0.25, Symbol("strength"): 0.6, Symbol("gain"): 2.0},
        ),
        (
            MdaDynamicsLaw(
                Symbol("thresh"), Symbol("ratio"), Symbol("output"), Symbol("limiter"), Symbol("mix")
            ),
            {
                Symbol("thresh"): -16.0,
                Symbol("ratio"): -8.0,
                Symbol("output"): 4.0,
                Symbol("limiter"): 10.0,
                Symbol("mix"): 100.0,
            },
        ),
    ]


@pytest.mark.parametrize("law,values", _all_laws())
def test_inverse_lands_on_curve_within_half_pixel(law, values):
    curve = law.curve(values)
    for in_db in (-50.0, -40.0, -30.0, -20.0, -12.0, -6.0):
        gr = float(curve.gr_db(in_db))
        if gr < 0.1:
            continue
        inv = curve.inverse_gr(gr, in_db)
        assert abs(float(curve.gr_db(inv)) - gr) < 0.05
        # Graph is 172 px over 60 dB: half a pixel is ~0.175 dB.
        assert abs(inv - in_db) < 0.2

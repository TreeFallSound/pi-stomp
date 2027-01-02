import numpy as np
import pygame
import pytest

from common.parameter import Symbol
from plugins.eq.curve import BandParams, EqState
from plugins.eq.parametric import _W, _ZERO_DB_Y, GRAPH_H, GRAPH_Y0, GraphWidget
from plugins.fil4.band_spec import BAND_SPECS
from plugins.layouts.compressor_laws import TransferCurve
from plugins.layouts.transfer_graph import GRAPH_SIDE, TransferGraphWidget
from uilib.box import Box
from uilib.config import Config
from uilib.container import ContainerWidget
from uilib.glyphs.curve import CURVE_THICKNESS, paint_curve, paint_curve_smear
from uilib.paint import PaintContext

W, H = 80, 60


def _surface() -> pygame.Surface:
    return pygame.Surface((W, H), depth=32, masks=(0xFF0000, 0xFF00, 0xFF, 0))


def _paint(surface: pygame.Surface, clip: Box, ys: np.ndarray) -> None:
    ctx = PaintContext(surface, clip, frame=Box(0, 0, W, H))
    paint_curve_smear(ctx, ys, 30.0, 20.0, np.full((W, 3), 200.0), np.full(W, 0.6))
    paint_curve(ctx, ys, (220, 220, 220))


def _light(ys: np.ndarray) -> np.ndarray:
    """Per-column light of a white line on black, in fully lit pixels."""
    surface = _surface()
    paint_curve(PaintContext(surface, Box(0, 0, W, H), frame=Box(0, 0, W, H)), ys, (255, 255, 255))
    return ((pygame.surfarray.array3d(surface)[:, :, 0] / 255.0) ** 2).sum(axis=1)


def test_flat_curve_is_centred_on_its_row():
    surface = _surface()
    _paint(surface, Box(0, 0, W, H), np.full(W, 30.0))
    column = pygame.surfarray.array3d(surface)[W // 2, :, 0]
    assert column[30] == 220
    assert column[29] == column[31] > 0
    assert np.count_nonzero(column) == 3


@pytest.mark.parametrize("slope", [0.0, 0.05, 0.5, 1.0, 3.0])
def test_line_weight_does_not_depend_on_slope_or_position(slope: float):
    ys = 30.3 + slope * (np.arange(W) - W / 2)
    lit = _light(ys)[(ys > 4) & (ys < H - 5)][2:-2]
    expected = CURVE_THICKNESS * np.hypot(1.0, slope)
    assert lit.mean() == pytest.approx(expected, rel=0.03)


def test_tiles_match_a_full_paint():
    ys = 30 + 28 * np.sin(np.arange(W) * 0.45) * np.linspace(0, 1, W)
    full, tiled = _surface(), _surface()
    _paint(full, Box(0, 0, W, H), ys)
    for x in range(0, W, 7):
        for y in range(0, H, 11):
            _paint(tiled, Box(x, y, x + 7, y + 11).intersection(Box(0, 0, W, H)), ys)
    np.testing.assert_array_equal(pygame.surfarray.array3d(tiled), pygame.surfarray.array3d(full))


def test_eq_edits_leave_no_stale_pixels():
    parent = ContainerWidget(box=Box(0, 0, 320, 240))
    bands = BAND_SPECS
    graph = GraphWidget(Box.xywh(0, GRAPH_Y0, _W, GRAPH_H), bands, parent=parent)
    assert parent.surface is not None
    rng = np.random.default_rng(1)
    params = {b.name: BandParams(True, 1000.0, 1.0, 0.0) for b in bands}
    output_gain = 0.0
    graph.set_state(EqState(True, output_gain, dict(params)))
    graph.refresh()

    for step in range(150):
        name = bands[int(rng.integers(len(bands)))].name
        old = params[name]
        scale = 1.0 if step % 5 == 0 else 0.03
        params[name] = BandParams(
            enabled=bool(rng.random() > 0.15),
            freq=float(np.clip(old.freq * np.exp(rng.normal(0, 2 * scale)), 20, 20000)),
            q=float(np.clip(old.q * np.exp(rng.normal(0, scale)), 0.1, 8)),
            gain_db=float(np.clip(old.gain_db + rng.normal(0, 12 * scale), -18, 18)),
        )
        if step % 3 == 0:
            output_gain = float(np.clip(output_gain + rng.normal(0, 12 * scale), -40, 20))
        graph.set_state(EqState(True, output_gain, dict(params)))
        if step % 7 == 0:
            graph.set_selected(name)
        if step % 11 == 0:
            graph.set_gain_selected(step % 2 == 0)
        partial = pygame.surfarray.array3d(parent.surface)
        graph.refresh()
        np.testing.assert_array_equal(partial, pygame.surfarray.array3d(parent.surface), err_msg=f"step {step}")


@pytest.mark.parametrize("knob", ["freq", "q", "gain_db"])
def test_eq_sweep_stays_close_to_the_exact_curve(knob: str):
    def graph_on_black() -> tuple[ContainerWidget, GraphWidget]:
        parent = ContainerWidget(box=Box(0, 0, 320, 240))
        return parent, GraphWidget(Box.xywh(0, GRAPH_Y0, _W, GRAPH_H), BAND_SPECS, parent=parent)

    band = next(b.name for b in BAND_SPECS if b.kind == "peak")
    swept_parent, swept = graph_on_black()
    for step in range(120):
        t = np.sin(step / 20)
        params = BandParams(
            enabled=True,
            freq=1000.0 * 2 ** (2 * t) if knob == "freq" else 1000.0,
            q=2 ** (1.5 * t) if knob == "q" else 1.0,
            gain_db=6.0 + 6.0 * t if knob == "gain_db" else 6.0,
        )
        state = EqState(True, 0.0, {band: params})
        swept.set_state(state)
        if step == 0:
            swept.refresh()
        exact_parent, exact = graph_on_black()
        exact.set_state(state)
        exact.refresh()
        assert swept_parent.surface is not None and exact_parent.surface is not None
        shown = pygame.surfarray.array3d(swept_parent.surface).astype(int)
        error = np.abs(shown - pygame.surfarray.array3d(exact_parent.surface)).max()
        assert error <= 35, f"step {step}"


def test_flat_eq_sits_on_the_zero_db_line():
    parent = ContainerWidget(box=Box(0, 0, 320, 240))
    graph = GraphWidget(Box.xywh(0, GRAPH_Y0, _W, GRAPH_H), BAND_SPECS, parent=parent)
    graph.set_state(EqState(True, 0.0, {}))
    graph.refresh()
    assert parent.surface is not None
    column = pygame.surfarray.array3d(parent.surface)[100, :, 0]
    assert column[_ZERO_DB_Y] == 220
    assert column[_ZERO_DB_Y - 1] == column[_ZERO_DB_Y + 1]


def test_compressor_metering_leaves_no_stale_pixels():
    parent = ContainerWidget(box=Box(0, 0, 320, 240))
    graph = TransferGraphWidget(
        box=Box.xywh(5, 24, GRAPH_SIDE, GRAPH_SIDE),
        font=Config().get_font("tiny"),
        thr_sym=Symbol("thr"),
        rat_sym=Symbol("rat"),
        mak_sym=Symbol("mak"),
        kn_sym=None,
        parent=parent,
    )
    assert parent.surface is not None
    graph.set_curve(
        TransferCurve(
            lambda x: np.where(x < -24.0, x, -24.0 + (x + 24.0) / 4.0) + 6.0,
            threshold_db=-24.0,
            knee_span=None,
            makeup_db=6.0,
            inverted=frozenset(),
        )
    )
    for gr in (0.0, 2.0, 9.0, 14.0, 5.0, 0.0):
        graph.set_gr(gr, -20.0, True)
        partial = pygame.surfarray.array3d(parent.surface)
        graph.refresh()
        np.testing.assert_array_equal(partial, pygame.surfarray.array3d(parent.surface), err_msg=f"GR {gr}")

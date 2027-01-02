import numpy as np
import pygame
import pytest

from uilib.box import Box
from uilib.panel import Panel, PanelStack
from uilib.ruler import Ruler, ruler_marks
from uilib.bar_graph import BAR_W, BARS, GRAPH_H, GRAPH_W, STOPS, UNLIT, BarGraph

LOG_RATIO = 1000.0


@pytest.fixture(params=[None, LOG_RATIO], ids=["linear", "log"])
def graph(request, fake_lcd) -> BarGraph:
    panel = Panel(box=Box.xywh(0, 0, 320, 240))
    graph = BarGraph(x=20, y=30, log_ratio=request.param, parent=panel)
    PanelStack(fake_lcd).push_panel(panel)
    return graph


def _pixels(graph: BarGraph) -> np.ndarray:
    assert graph.parent is not None and isinstance(graph.parent, Panel) and graph.parent.surface is not None
    return pygame.surfarray.array3d(graph.parent.surface)[20 : 20 + GRAPH_W, 30 : 30 + GRAPH_H].astype(int)


def test_every_detent_of_a_128_step_knob_moves_the_graph(graph: BarGraph):
    graph.set_position(0.0)
    before = _pixels(graph)
    for step in range(1, 128):
        graph.set_position(step / 127)
        after = _pixels(graph)
        assert (before != after).any(), step
        before = after


def test_a_turn_matches_a_full_redraw(graph: BarGraph):
    for stop in (*range(STOPS + 1), 7, 90, 89, 0, STOPS, 1):
        graph.set_position(stop / STOPS)
        turned = _pixels(graph)
        graph.refresh()
        assert (_pixels(graph) == turned).all(), stop


def test_bar_tops_rise_evenly_and_give_off_equal_light(graph: BarGraph):
    graph.set_position(0.0)
    middles = BAR_W * np.arange(1, BARS) + 1
    light = (_pixels(graph)[middles, : GRAPH_H - 1, 2] / UNLIT[2]) ** 2

    total = light.sum(axis=1)
    assert total == pytest.approx(1.0, abs=0.02)
    tops = light @ np.arange(light.shape[1]) / total
    assert np.all(np.diff(tops) < 0.01)


@pytest.mark.parametrize(
    "minimum, maximum, logarithmic, whole, majors",
    [
        (0.0, 1.0, False, False, [0, 0.25, 0.5, 0.75, 1]),
        (1.0, 11.0, False, True, list(range(1, 12))),
        (1.0, 16.0, False, True, [5, 10, 15]),
        (20.0, 20000.0, True, True, [100, 1000, 10000]),
        (200.0, 900.0, True, False, []),
        (5.0, 5.0, False, False, []),
    ],
)
def test_ruler_marks_round_values(minimum: float, maximum: float, logarithmic: bool, whole: bool, majors: list[float]):
    marks = ruler_marks(minimum, maximum, logarithmic, whole)
    assert [value for value, major in marks if major] == majors
    assert len(marks) <= 33
    assert all(minimum <= value <= maximum for value, _ in marks)


@pytest.mark.parametrize(
    "minimum, maximum, logarithmic, labels",
    [
        (20.0, 20000.0, True, ["20", "100", "1k", "20k"]),
        (-19.75, 12.0, False, ["-19.75", "-10", "-5", "0", "+5", "+12"]),
        (0.0, 127.0, False, ["0", "25", "50", "75", "100", "127"]),
        (1000.0, 2000.0, False, ["1k", "1.25k", "1.5k", "1.75k", "2k"]),
        (10.0, 11.0, False, ["10", "10.25", "10.5", "10.75", "11"]),
        (1234.0, 5678.0, False, ["1.2k", "2k", "3k", "4k", "5k", "5.7k"]),
        (1050.0, 1100.0, False, ["1.05k", "1.07k", "1.08k", "1.09k", "1.1k"]),
        (200.0, 800.0, True, ["200", "500", "800"]),
        (30.0, 800.0, True, ["30", "100", "200", "800"]),
        (0.1, 10.0, True, ["0.1", "0.2", "0.5", "1", "2", "5", "10"]),
    ],
)
def test_ruler_labels_both_ends_and_what_fits_between(
    fake_lcd, minimum: float, maximum: float, logarithmic: bool, labels: list[str]
):
    panel = Panel(box=Box.xywh(0, 0, 320, 240))
    ruler = Ruler(x=0, y=0, width=GRAPH_W, minimum=minimum, maximum=maximum, logarithmic=logarithmic, parent=panel)
    assert [text for _, text in sorted(ruler._labels)] == labels


@pytest.mark.parametrize("logarithmic", [False, True])
@pytest.mark.parametrize("minimum", [0.01, 0.1, 1.0, 9.9, 10.0, 50.0, 999.0, 1000.0, 1050.0, 20000.0])
@pytest.mark.parametrize("ratio", [1.01, 1.05, 1.5, 2.0, 7.0, 40.0, 1000.0])
def test_ruler_labels_tell_the_truth_and_never_repeat(fake_lcd, minimum: float, ratio: float, logarithmic: bool):
    maximum = minimum * ratio
    panel = Panel(box=Box.xywh(0, 0, 320, 240))
    ruler = Ruler(x=0, y=0, width=GRAPH_W, minimum=minimum, maximum=maximum, logarithmic=logarithmic, parent=panel)
    texts = [text for _, text in sorted(ruler._labels)]
    values = [float(text.rstrip("k")) * (1000 if text.endswith("k") else 1) for text in texts]
    assert values == sorted(set(values))
    assert values[0] == pytest.approx(minimum, rel=0.05) and values[-1] == pytest.approx(maximum, rel=0.05)
    marks = [value for value, _ in ruler_marks(minimum, maximum, logarithmic)]
    assert all(any(value == pytest.approx(mark, rel=1e-6) for mark in marks) for value in values[1:-1])

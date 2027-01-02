import numpy as np
import pygame
import pytest

from uilib.box import Box
from uilib.panel import Panel, PanelStack
from uilib.ruler import Ruler, ruler_marks
from uilib.tube_graph import GRAPH_H, GRAPH_W, PITCH, STOPS, TUBE_W, TUBES, UNLIT, TubeGraph

LOG_RATIO = 1000.0


@pytest.fixture(params=[None, LOG_RATIO], ids=["linear", "log"])
def graph(request, fake_lcd) -> TubeGraph:
    panel = Panel(box=Box.xywh(0, 0, 320, 240))
    graph = TubeGraph(x=20, y=30, log_ratio=request.param, parent=panel)
    PanelStack(fake_lcd).push_panel(panel)
    return graph


def _pixels(graph: TubeGraph) -> np.ndarray:
    assert graph.parent is not None and isinstance(graph.parent, Panel) and graph.parent.surface is not None
    return pygame.surfarray.array3d(graph.parent.surface)[20 : 20 + GRAPH_W, 30 : 30 + GRAPH_H].astype(int)


def test_every_detent_of_a_128_step_knob_moves_the_graph(graph: TubeGraph):
    graph.set_position(0.0)
    before = _pixels(graph)
    for step in range(1, 128):
        graph.set_position(step / 127)
        after = _pixels(graph)
        assert (before != after).any(), step
        before = after


def test_a_turn_matches_a_full_redraw(graph: TubeGraph):
    for stop in (*range(STOPS + 1), 7, 90, 89, 0, STOPS, 1):
        graph.set_position(stop / STOPS)
        turned = _pixels(graph)
        graph.refresh()
        assert (_pixels(graph) == turned).all(), stop


def test_every_tube_is_five_pixels_with_a_black_pixel_between(graph: TubeGraph):
    for position in (0.0, 0.5, 1.0):
        graph.set_position(position)
        bottom = _pixels(graph)[:, GRAPH_H - 1].any(axis=1)
        assert bottom.tolist() == [x % PITCH < TUBE_W for x in range(GRAPH_W)]


def test_tube_tops_rise_evenly_and_give_off_equal_light(graph: TubeGraph):
    graph.set_position(0.0)
    middles = PITCH * np.arange(1, TUBES) + TUBE_W // 2
    light = (_pixels(graph)[middles, : GRAPH_H - 1, 2] / UNLIT[2]) ** 2

    total = light.sum(axis=1)
    assert total == pytest.approx(1.0, abs=0.02)
    tops = light @ np.arange(light.shape[1]) / total
    assert np.all(np.diff(tops) < 0.01)


@pytest.mark.parametrize(
    "minimum, maximum, logarithmic, whole, majors",
    [
        (-40.0, 14.0, False, False, [-40, -30, -20, -10, 0, 10]),
        (0.0, 1.0, False, False, [0, 0.25, 0.5, 0.75, 1]),
        (1.0, 11.0, False, True, list(range(1, 12))),
        (1.0, 16.0, False, True, [5, 10, 15]),
        (20.0, 20000.0, True, True, [100, 1000, 10000]),
        (200.0, 900.0, True, False, []),
        (5.0, 5.0, False, False, []),
    ],
)
def test_ruler_marks_round_values(
    minimum: float, maximum: float, logarithmic: bool, whole: bool, majors: list[float]
):
    marks = ruler_marks(minimum, maximum, logarithmic, whole)
    assert [value for value, major in marks if major] == majors
    assert len(marks) <= 33
    assert all(minimum <= value <= maximum for value, _ in marks)


@pytest.mark.parametrize(
    "minimum, maximum, logarithmic, labels",
    [
        (20.0, 20000.0, True, ["20", "100", "1k", "20k"]),
        (-19.75, 12.0, False, ["-19.8", "-10", "-5", "0", "+5", "+12"]),
        (0.0, 127.0, False, ["0", "25", "50", "75", "100", "127"]),
    ],
)
def test_ruler_labels_both_ends_and_what_fits_between(
    fake_lcd, minimum: float, maximum: float, logarithmic: bool, labels: list[str]
):
    panel = Panel(box=Box.xywh(0, 0, 320, 240))
    ruler = Ruler(
        x=0, y=0, width=GRAPH_W, minimum=minimum, maximum=maximum, logarithmic=logarithmic, parent=panel
    )
    assert [text for _, text in sorted(ruler._labels)] == labels

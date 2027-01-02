import numpy as np
import pygame
import pytest

from common.parameter import Parameter
from common.parameter_editing import EditContext
from uilib.bar_graph import GRAPH_W, LIT
from uilib.box import Box
from uilib.panel import Panel, PanelStack
from uilib.parameterdialog import _HEADER_Y, _PAD, Parameterdialog


def _open(fake_lcd, name: str, value: str) -> Parameterdialog:
    stack = PanelStack(fake_lcd)
    stack.push_panel(Panel(box=Box.xywh(0, 0, 320, 240)))
    param = Parameter({"shortName": name, "symbol": "x", "ranges": {"minimum": 0.0, "maximum": 1.0}}, 0.5, None, "x")
    dialog = Parameterdialog(stack, EditContext(param, lambda _p, _v: None, format_value=lambda _: value))
    stack.push_panel(dialog)
    return dialog


def _ink(dialog: Parameterdialog, color: tuple[int, int, int]) -> np.ndarray:
    """Columns of the header's first line with ink at least a third as light as ``color``."""
    assert dialog.surface is not None
    line = pygame.surfarray.array3d(dialog.surface)[6:-6, _HEADER_Y : _HEADER_Y + 19].astype(int)
    lit = (line[..., 0] > 145) & ((line[..., 2] > 145) == (color[2] > 145))
    return np.flatnonzero(lit.any(axis=1)) + 6


@pytest.mark.parametrize("name", ["Gain", "open", "Decay", "Tempo", "Sidechain", "HP", "level", "Attack", "Voices"])
@pytest.mark.parametrize("value", ["0.50", "7.0 dB", "121 BPM", "155 Hz", "42 %", "4.0:1", "2800 ms"])
def test_name_and_value_reach_equally_far_past_the_graph(fake_lcd, name: str, value: str):
    dialog = _open(fake_lcd, name, value)
    left = _PAD - _ink(dialog, (255, 255, 255)).min()
    right = _ink(dialog, LIT).max() - (_PAD + GRAPH_W - 1)
    assert left == pytest.approx(3, abs=1) and right == pytest.approx(3, abs=1)
    assert abs(left - right) <= 1


def test_a_changing_number_does_not_shake(fake_lcd):
    starts = {int(_ink(_open(fake_lcd, "Gain", f"0.5{digit}"), LIT).min()) for digit in range(10)}
    assert len(starts) == 1

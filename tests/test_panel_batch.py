"""PanelStack.batch() sends one LCD update however many batches run inside it."""

from __future__ import annotations

from uilib.box import Box
from uilib.panel import LcdBase, Panel, PanelStack
from uilib.spi_timing import PUSH_PROFILE
from uilib.text import TextWidget


class _CountingLcd(LcdBase):
    def __init__(self) -> None:
        self.updates: list[Box | None] = []

    def dimensions(self) -> tuple[int, int]:
        return (320, 240)

    def default_format(self) -> str:
        return "RGB"

    def update(self, image, box=None) -> None:
        self.updates.append(box)


def _mount() -> tuple[_CountingLcd, PanelStack, list[TextWidget]]:
    lcd = _CountingLcd()
    stack = PanelStack(lcd, use_dimming=False)
    panel = Panel(box=Box.xywh(0, 0, 320, 240))
    stack.push_panel(panel)
    widgets = [TextWidget(box=Box.xywh(0, 40 * i, 100, 30), text=str(i), parent=panel) for i in range(3)]
    lcd.updates.clear()
    return lcd, stack, widgets


def test_selecting_inside_a_batch_does_not_end_it():
    lcd, stack, (first, second, last) = _mount()
    panel = stack.current
    assert panel is not None
    with stack.batch():
        first.set_text("a")
        panel.add_sel_widget(second)  # selects it, in a batch of its own
        last.set_text("b")
        assert lcd.updates == []
    assert len(lcd.updates) == 1
    box = lcd.updates[0]
    assert box is not None and all(w.box is not None and box.contains(w.box) for w in (first, second, last))


def test_a_batch_composes_once(monkeypatch):
    _, stack, widgets = _mount()
    composed: list[Box] = []
    compose = stack._compose
    monkeypatch.setattr(stack, "_compose", lambda clip: (composed.append(clip), compose(clip)))
    with stack.batch():
        for widget in widgets:
            widget.refresh()
        assert composed == []
    assert len(composed) == 1


def test_updates_go_straight_out_after_a_batch():
    lcd, stack, (first, *_) = _mount()
    with stack.batch(), stack.batch():
        pass
    assert lcd.updates == []
    first.refresh()
    assert lcd.updates


class _Pi3Lcd(_CountingLcd):
    def transfer_ms(self, box: Box | None = None) -> float:
        profile = PUSH_PROFILE["brcm,bcm2837"]
        pixels = 320 * 240 if box is None else box.width * box.height
        return profile.fixed_ms + pixels * (profile.pipeline_ms_per_px + profile.bits_per_pixel / 66_666)


def test_a_batch_leaves_out_what_lies_between_distant_changes():
    lcd = _Pi3Lcd()
    stack = PanelStack(lcd, use_dimming=False)
    panel = Panel(box=Box.xywh(0, 0, 320, 240))
    stack.push_panel(panel)
    top, below, bottom = (
        TextWidget(box=Box.xywh(0, y, 100, 30), text="x", parent=panel) for y in (0, 30, 210)
    )
    for pair, pushes in (((top, bottom), 2), ((top, below), 1)):
        lcd.updates.clear()
        with stack.batch():
            for widget in pair:
                widget.refresh()
        assert len(lcd.updates) == pushes

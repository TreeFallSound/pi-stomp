"""Where a centred Dialog lands on the 240px screen as its body grows."""

from uilib.dialog import Dialog, DialogDecorator
from uilib.panel import PanelStack


def test_taller_dialogs_never_start_lower(fake_lcd):
    stack = PanelStack(fake_lcd)

    def margins(height: int) -> tuple[int, int]:
        dialog = Dialog(width=304, height=height, title="Title", auto_destroy=True)
        stack.push_panel(dialog)
        card = dialog.decorator
        assert isinstance(card, DialogDecorator) and card.box is not None
        result = (card.box.y0, 240 - card.box.y1)
        stack.pop_panel(dialog)
        return result

    # Centring moves a whole pixel per 2px of height.
    placed = [margins(height) for height in range(100, 209, 2)]
    for (top, bottom), (next_top, next_bottom) in zip(placed, placed[1:]):
        assert next_top <= top and next_bottom <= bottom
    assert min(min(pair) for pair in placed) >= 0

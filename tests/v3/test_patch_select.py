"""An encoder that picks patches on an external MIDI device."""

import shutil
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from pistomp.encoder_controller import EncoderController
from tests.types import SystemFixture
from uilib.misc import InputEvent
from uilib.parameterdialog import Parameterdialog
from uilib.value_menu import ValueMenu

PORT = "Source Audio C4 Synth"
NAMES = Path(__file__).parents[1] / "fixtures" / "c4.reabank"


@pytest.fixture
def load_board(v3_system: SystemFixture, tmp_path: Path):
    """Load a pedalboard whose config.yml adds *extra* to encoder 1. Returns the
    encoder and the list that collects the CC values the device receives."""
    handler, hw = v3_system.handler, v3_system.hw
    names_dir = tmp_path / "data" / "patch-names"
    names_dir.mkdir(parents=True)
    shutil.copy(NAMES, names_dir)

    sent: list[int] = []

    def send_raw(port: str, message: list[int]) -> bool:
        assert port == PORT
        assert message[:2] == [0xB0, 104]
        sent.append(message[2])
        return True

    external = MagicMock()
    external.send_raw.side_effect = send_raw
    handler.external_midi = external
    hw.external_midi = external

    def load(extra: str = "") -> tuple[EncoderController, list[int]]:
        bundle = tmp_path / "rig.pedalboard"
        bundle.mkdir(exist_ok=True)
        entry = f"{{id: 1, midi_CC: 104, midi_port: {PORT}, midi_channel: 0{extra}}}"
        (bundle / "config.yml").write_text(f"hardware:\n  encoders:\n    - {entry}\n")
        board = handler.pedalboards["/path/to/rig.pedalboard"]
        board.bundle = str(bundle)
        handler.set_current_pedalboard(board)
        sent.clear()
        return next(e for e in hw.encoders if e.id == 1), sent

    return load


def _turn(enc: EncoderController, detents: int) -> None:
    for _ in range(abs(detents)):
        enc._last_detent_time = None  # a slow turn: one step per detent
        enc.refresh(1 if detents > 0 else -1)


@pytest.mark.parametrize("low,high", [(0, 28), (64, 100), (3, 4), (0, 127)])
def test_range_limits_the_knob_without_stretching_it(load_board, low, high):
    enc, sent = load_board(f", midi_range: [{low}, {high}]")
    assert enc.parameter is not None and enc.parameter.value == low

    _turn(enc, high - low)
    assert sent == list(range(low + 1, high + 1))

    _turn(enc, 5)
    assert set(sent[high - low :]) <= {high}

    sent.clear()
    _turn(enc, low - high)
    assert sent == list(range(high - 1, low - 1, -1))


def test_without_a_range_the_knob_is_unchanged(load_board):
    enc, sent = load_board()
    _turn(enc, 2)
    _turn(enc, -3)
    assert sent == [65, 66, 65, 64, 63]


@pytest.mark.parametrize("patch_name", ["c4.reabank", "missing.reabank"])
def test_names_never_change_what_is_sent(load_board, patch_name):
    enc, sent = load_board(f", midi_range: [64, 100], patch_name: {patch_name}")
    _turn(enc, 36)
    _turn(enc, -36)
    assert sent == [*range(65, 101), *range(99, 63, -1)]


def test_next_board_does_not_keep_the_range(load_board):
    load_board(", midi_range: [0, 28], patch_name: c4.reabank")
    enc, _ = load_board()
    assert enc.parameter is not None
    assert (enc.parameter.minimum, enc.parameter.maximum) == (0, 127)
    assert not enc.parameter.value_names


def _top(v3_system: SystemFixture):
    return v3_system.handler.lcd.pstack.current


def _menu(v3_system: SystemFixture) -> ValueMenu:
    menu = _top(v3_system)
    assert isinstance(menu, ValueMenu)
    return menu


def test_turning_the_knob_opens_the_list(v3_system, load_board, snapshot):
    enc, _ = load_board(", midi_range: [0, 28], patch_name: c4.reabank")
    _turn(enc, 1)
    snapshot("opened")
    _turn(enc, 19)
    snapshot("long-name")
    _turn(enc, 8)
    snapshot("last")
    menu = _menu(v3_system)
    assert len(menu.sel_list) == 29


def test_all_128_values_are_reachable(v3_system, load_board, snapshot):
    enc, sent = load_board(", midi_range: [0, 127], patch_name: c4.reabank")
    for expected in range(1, 128):
        _turn(enc, 1)
        menu = _menu(v3_system)
        label = menu.selected_label()
        assert label is not None and label.split()[0] == str(expected)
    assert sent == list(range(1, 128))
    snapshot()


def test_knob_stops_at_the_ends(v3_system, load_board):
    enc, sent = load_board(", midi_range: [0, 2], patch_name: c4.reabank")
    _turn(enc, 5)
    _turn(enc, -5)
    assert list(dict.fromkeys(sent)) == [1, 2, 0]
    assert _menu(v3_system).selected_label() == "0 [EXP] Surge XT E-Bass"


def test_nav_loads_a_patch_only_on_a_click(v3_system, load_board):
    enc, sent = load_board(", midi_range: [0, 28], patch_name: c4.reabank")
    _turn(enc, 1)
    menu = _menu(v3_system)
    sent.clear()

    menu.input_step(1, 3)
    assert sent == []
    menu.input_event(InputEvent.CLICK)
    assert sent == [4]
    assert _top(v3_system) is not menu


@pytest.mark.parametrize("extra", ["", ", patch_name: c4.reabank"])
def test_midi_learn_keeps_the_position(v3_system, load_board, extra):
    enc, sent = load_board(", midi_range: [0, 28]" + extra)
    _turn(enc, 5)
    v3_system.handler._rebind_pedalboard()  # what a mapping learned in mod-ui does
    _turn(enc, 1)
    assert sent == [1, 2, 3, 4, 5, 6]


def test_click_closes_the_list_without_sending(v3_system, load_board):
    enc, sent = load_board(", midi_range: [0, 28], patch_name: c4.reabank")
    _turn(enc, 1)
    menu = _menu(v3_system)
    sent.clear()

    menu.input_event(InputEvent.CLICK)

    assert _top(v3_system) is not menu
    assert sent == []
    assert enc.parameter is not None and enc.parameter._observers == []

    _turn(enc, 1)
    assert sent == [2]
    assert isinstance(_top(v3_system), ValueMenu)


@pytest.mark.parametrize("extra", ["", ", patch_name: missing.reabank"])
def test_without_names_the_bar_opens(v3_system, load_board, extra):
    enc, _ = load_board(", midi_range: [0, 28]" + extra)
    _turn(enc, 1)
    assert isinstance(_top(v3_system), Parameterdialog)

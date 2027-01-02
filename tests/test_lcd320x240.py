"""
Snapshot tests for lcd320x240.Lcd.
Run with --snapshot-update to accept new baselines.
"""

from unittest.mock import patch, MagicMock

import pygame
import pytest

from tests.conftest import PROJECT_ROOT
from tests import pedalboard_fixtures
from common.contexts import (
    BindingDecl,
    ContextKind,
    ContextLayer,
    ContextRef,
    ContextStack,
    ControlClass,
    ControlRef,
    EventKind,
    MidiCcEffect,
    ParamEffect,
    ShadowState,
)
from common.parameter import BYPASS_SYMBOL, Parameter, PortInfo, Symbol
from common.parameter_editing import EditContext
from modalapi.external_midi import EXTERNAL_INSTANCE_ID
from pistomp.encoder_controller import EncoderController
from pistomp.footswitch import Footswitch
from pistomp.lcd320x240 import Lcd, _TWEAK_BADGES
from pistomp.taptempo import TapTempo
import common.token as Token
from common.color import accent_color_for
from pistomp.controller import ControlType
from uilib.misc import InputEvent
from modalapi.connections import Connection, Endpoint, EndpointKind
from modalapi.pedalboard import Pedalboard
from modalapi.plugin import Plugin
from modalapi.edited_state import EditedFlags
from pistomp.current import Current


def _make_plugin(
    instance_id: str,
    uri: str | None = None,
    category: str | None = None,
    bypassed: bool = False,
    parameters: dict[Symbol, Parameter] | None = None,
) -> Plugin:
    bypass_info: PortInfo = {"shortName": "bypass", "symbol": BYPASS_SYMBOL, "ranges": {"minimum": 0, "maximum": 1}}
    all_params: dict[Symbol, Parameter] = dict(parameters or {})
    all_params[BYPASS_SYMBOL] = Parameter(bypass_info, 1.0 if bypassed else 0.0, None, instance_id)
    plugin = Plugin(instance_id, all_params, {}, category, uri=uri)
    return plugin


def _make_pedalboard(title: str, plugins: list[Plugin], connections: list[Connection]) -> Pedalboard:
    pedalboard = Pedalboard(title, bundle="")
    pedalboard.plugins = plugins
    pedalboard.connections = connections
    return pedalboard


def _make_footswitch(id: int, toggled: bool = False, display_label: str = "", taptempo=None) -> Footswitch:
    fs = Footswitch(
        id=id,
        led_pin=None,
        pixel=None,
        midi_CC=1,
        midi_channel=0,
        refresh_callback=lambda *a, **k: None,
        taptempo=taptempo,
    )
    fs.toggled = toggled
    fs.display_label = display_label
    return fs


def _real_param(
    name: str = "Gain",
    symbol: str = "gain",
    instance_id: str = "delay",
    value: float = 0.5,
    minimum: float = 0.0,
    maximum: float = 1.0,
) -> Parameter:
    """A real Parameter with the same defaults as the old _mock_param helper,
    so the dialog tests exercise the reactive property path."""
    info: PortInfo = {
        "shortName": name,
        "symbol": symbol,
        "ranges": {"minimum": minimum, "maximum": maximum},
    }
    return Parameter(info, value, None, instance_id)


@pytest.fixture
def mock_handler():
    handler = MagicMock()
    handler.get_banks.return_value = {}
    handler.get_bank.return_value = None
    handler.get_num_footswitches.return_value = 4
    handler.hardware.version = 3
    handler.software_version = "1.0.0"
    handler.get_software_version.return_value = "1.0.0"
    handler.build_version = "20231027"
    handler.SystemState = "Running"
    handler.temperature = "45C"
    handler.throttled = "None"
    handler.wifi_status = {}
    handler.wifi_ip = None
    handler.ethernet_ip = None
    # MagicMock would auto-truthify `ethernet_manager.carrier_up` and surface
    # the Wired Connection row in every wifi-menu snapshot. Pin it off here;
    # tests that exercise the ethernet flow can override per-test.
    handler.ethernet_manager = None
    handler.bluetooth_manager = None
    handler.bluetooth_status = {}
    handler.audiocard.NAME = "IQaudIO Codec"
    handler.audiocard.SHORT_NAME = "IQaudIO"
    handler.displayed_usb_drives.return_value = []
    handler.recovery_available = True
    return handler


@pytest.fixture
def lcd(fake_lcd, mock_handler):
    with patch("pistomp.lcd320x240.LcdIli9341", return_value=fake_lcd):
        instance = Lcd(cwd=str(PROJECT_ROOT), handler=mock_handler)
    fake_lcd.flush_callback = instance.pstack.poll_updates
    return instance, fake_lcd


def _enc_step(instance, d, multiplier=1.0):
    """Step the top panel's nav selector, as the retired lcd.enc_step did."""
    if d == 0:
        return
    instance.pstack.current.input_step(1 if d > 0 else -1, abs(d), multiplier)


def setup_main_ui(instance):
    mock_gain = _real_param(name="Gain", symbol="gain", instance_id="distortion", value=0.5)
    mock_time = _real_param(name="Time", symbol="time", instance_id="delay", value=0.3)
    mock_mix = _real_param(name="Mix", symbol="mix", instance_id="reverb", value=0.4)
    plugins = [
        _make_plugin(
            "distortion",
            uri="mock://distortion",
            category="Distortion",
            parameters={Symbol("gain"): mock_gain},
        ),
        _make_plugin(
            "delay",
            uri="mock://delay",
            category="Delay",
            parameters={Symbol("time"): mock_time},
        ),
        _make_plugin(
            "reverb",
            uri="mock://reverb",
            category="Reverb",
            bypassed=True,
            parameters={Symbol("mix"): mock_mix},
        ),
        _make_plugin("chorus", uri="mock://chorus", category="Modulator"),
    ]
    ids = [p.instance_id for p in plugins]
    connections = [
        Connection(
            src=Endpoint(kind=EndpointKind.PLUGIN, id=ids[i], port_symbol="", port_idx=0),
            dst=Endpoint(kind=EndpointKind.PLUGIN, id=ids[i + 1], port_symbol="", port_idx=0),
        )
        for i in range(len(ids) - 1)
    ]
    mock_pedalboard = _make_pedalboard("Rock Rig", plugins, connections)
    mock_current = Current(
        pedalboard=mock_pedalboard,
        presets={0: "Clean", 1: "Lead"},
        preset_index=0,
        analog_controllers={
            "exp:pedal": {Token.ID: 0, Token.TYPE: ControlType.EXPRESSION},
        },
    )
    mock_footswitches = [_make_footswitch(i) for i in range(4)]
    instance.link_data(pedalboards=[mock_pedalboard], current=mock_current, footswitches=mock_footswitches)
    instance.draw_main_panel()


def test_final_message_survives_teardown(lcd, snapshot):
    """The notice is the last frame: the menu that launched it is still on the
    stack, and destroying it moves the selection, which would otherwise flush."""
    instance, fake = lcd
    setup_main_ui(instance)
    instance.draw_selection_menu([("System shutdown", None, None)], "System Menu")
    instance.draw_final_message("Shutting down...")
    snapshot("please_wait")
    instance.cleanup()
    fake.flush()
    assert instance.pstack.stack == []
    snapshot("please_wait")


def test_main_panel_snapshot(lcd, snapshot):
    instance, _ = lcd
    setup_main_ui(instance)
    snapshot()


def test_edited_mark(lcd, snapshot):
    instance, _ = lcd
    setup_main_ui(instance)
    panel = instance.main_panel
    mark = instance.w_edited
    assert mark is not None
    assert mark not in panel.sel_children()

    instance.draw_edited(EditedFlags(pedalboard=True))
    assert mark.describe() == "Pedalboard changed"
    snapshot("board")
    instance.draw_edited(EditedFlags(pedalboard=True, snapshot=True))
    assert mark.describe() == "Snapshot changed"
    snapshot("snapshot")

    flat = panel.sel_children()
    assert flat.index(instance.w_wifi) == flat.index(mark) + 1
    panel.sel_widget(mark)
    snapshot("selected")

    panel.sel_widget(instance.w_preset)
    instance._poll_updates()
    snapshot("subtitle_beside_mark")
    instance.draw_edited_menu(None, None)
    snapshot("menu")
    instance.pstack.pop_panel(instance.pstack.current)

    panel.sel_widget(mark)
    instance.draw_edited(EditedFlags())
    assert panel.sel_ref is instance.w_wifi
    assert mark not in panel.sel_children()
    instance._poll_updates()
    snapshot("clean")


def test_choice_dialog_grows_with_its_text(lcd, snapshot):
    instance, _ = lcd
    setup_main_ui(instance)
    names = "Ambient Shimmer Wash For Sunday Morning Service and its snapshot Second Verse Swell Into Chorus"
    for name, message in (("grown", f"{names} have unsaved edits."), ("shortened", " ".join([names] * 4))):
        instance.draw_choice_dialog(message, [("Back", None), ("Save", None), ("Discard", None)])
        snapshot(name)
        instance.pstack.pop_panel(instance.pstack.current)


def test_a_long_title_stays_on_screen(lcd):
    instance, _ = lcd
    instance.draw_message_dialog("Hi", title="A very long title " * 5)
    box = instance.pstack.current.decorator.box
    assert box.x0 >= 0 and box.x1 <= 320


def test_the_mark_leaves_the_subtitle_alone(lcd):
    instance, fake_lcd = lcd
    setup_main_ui(instance)
    subtitle = instance.w_subtitle
    assert subtitle is not None
    subtitle.set_description("NAM: Neural Amp Modeler")

    def label() -> bytes:
        fake_lcd.flush()
        return pygame.image.tobytes(fake_lcd.frames[-1].subsurface((0, 0, 206, 20)), "RGB")

    before = label()
    instance.draw_edited(EditedFlags(pedalboard=True))
    assert label() == before


def test_analog_assignments_snapshot(lcd, snapshot):
    instance, _ = lcd
    mock_pedalboard = _make_pedalboard("Analog Test", [], [])
    mock_current = Current(
        pedalboard=mock_pedalboard,
        presets={0: "Clean"},
        preset_index=0,
        analog_controllers={
            "exp:pedal": {Token.ID: 0, Token.TYPE: ControlType.EXPRESSION},
            "gain:knob": {Token.ID: 1, Token.TYPE: ControlType.KNOB},
            "vol:knob": {Token.ID: 2, Token.TYPE: ControlType.VOLUME},
        },
    )
    instance.link_data(pedalboards=[mock_pedalboard], current=mock_current, footswitches=[])
    instance.draw_main_panel()
    snapshot()


def test_wifi_menu_snapshot(lcd, snapshot):
    instance, _ = lcd
    instance.handler.wifi_status = {"hotspot_active": False}
    setup_main_ui(instance)
    instance.wifi_menu.open(None, None)
    snapshot("wifi_menu")


def test_system_menu_snapshot(lcd, snapshot):
    instance, _ = lcd
    setup_main_ui(instance)
    instance.draw_system_menu(None, None)
    snapshot()


def test_about_without_network(lcd, snapshot):
    instance, _ = lcd
    instance.handler.wifi_ip = None
    instance.handler.ethernet_ip = None
    setup_main_ui(instance)
    instance.draw_about_dialog(None)
    snapshot()


def test_about_fits_the_longest_facts(lcd, snapshot):
    instance, _ = lcd
    handler = instance.handler
    handler.get_software_version.return_value = "3.4.3-1~pre1+snap202612141532*"
    handler.build_version = "release/3.4.2-rc1-49-g2b1aef31*-2026-12-22"
    handler.SystemState = "initializing"
    handler.throttled = "0xd0008"
    handler.wifi_ip = "192.168.100.200"
    handler.ethernet_ip = "192.168.100.201"
    setup_main_ui(instance)
    instance.draw_about_dialog(None)
    snapshot()


def test_parameter_dialog_snapshot(lcd, snapshot):
    instance, _ = lcd
    setup_main_ui(instance)
    mock_param = _real_param(name="Gain", instance_id="delay", value=0.5)
    instance.open_parameter_editor(
        EditContext(mock_param, instance.handler.parameter_ui_value_commit), show_source=False
    )
    snapshot()


def test_parameter_dialog_cache_separates_parameter_instances(lcd):
    instance, _ = lcd
    setup_main_ui(instance)
    first = _real_param(instance_id="amp_1")
    second = _real_param(instance_id="amp_2")
    first_dialog = instance.open_parameter_editor(
        EditContext(first, instance.handler.parameter_ui_value_commit), show_source=False
    )
    second_dialog = instance.open_parameter_editor(
        EditContext(second, instance.handler.parameter_ui_value_commit), show_source=False
    )
    assert first_dialog is not second_dialog


def test_parameter_dialog_uses_context_range_and_title(lcd):
    instance, _ = lcd
    setup_main_ui(instance)
    info: PortInfo = {
        "shortName": "Gain",
        "symbol": "gain",
        "ranges": {"minimum": 0.0, "maximum": 1.0},
    }
    param = Parameter(info, 0.5, "0:70", None, binding_range=(0.25, 0.75))
    ui_dialog = instance.open_parameter_editor(
        EditContext(param, instance.handler.parameter_ui_value_commit), show_source=False
    )
    assert (ui_dialog.minimum, ui_dialog.maximum) == (0.0, 1.0)
    assert ui_dialog.header.name == "Gain"
    ui_dialog.pop()

    physical_context = EditContext(
        param,
        instance.handler.parameter_value_commit,
        grid_range=(param.minimum, param.maximum),
    )
    instance.display_parameter_value(physical_context, param.value, show_source=True)
    physical_dialog = instance.w_parameter_dialogs[physical_context.cache_key]
    assert (physical_dialog.minimum, physical_dialog.maximum) == (0.25, 0.75)


def test_parameter_dialog_shows_its_plugin(lcd, snapshot):
    instance, _ = lcd
    setup_main_ui(instance)
    plugin = instance.current.pedalboard.plugins[1]
    param = _real_param(
        name="Sidechain High Pass Frequency", instance_id=plugin.instance_id, value=-2.0, minimum=-40.0, maximum=14.0
    )
    param.unit_symbol = "dB"
    context = EditContext(param, instance.handler.parameter_ui_value_commit)
    dialog = instance.open_parameter_editor(context, show_source=True)
    assert dialog.outline_color == accent_color_for(plugin.category)
    instance.poll_updates()
    snapshot("long_name")

    # A turn repaints only part of the graph, which shares its box with the plugin's name.
    for value in (14.0, -40.0, 7.0):
        dialog.parameter.preview(value)
        instance.poll_updates()
        turned = pygame.image.tobytes(instance.pstack.surface, "RGB")
        dialog.refresh()
        instance.poll_updates()
        assert pygame.image.tobytes(instance.pstack.surface, "RGB") == turned
    snapshot("shorter_value")


def test_parameter_dialog_wraps_a_long_name_without_a_source(lcd, snapshot):
    instance, _ = lcd
    setup_main_ui(instance)
    param = _real_param(name="Sidechain High Pass Frequency", value=1.0, minimum=0.0, maximum=10.0)
    context = EditContext(param, lambda p, v: None, format_value=lambda v: "-1234.5 dB" if v == 5 else f"{v:g} dB")
    dialog = instance.open_parameter_editor(context, show_source=False)
    instance.poll_updates()
    snapshot("two_lines")

    dialog.set_tweak_badge(1, _TWEAK_BADGES[1])
    instance.poll_updates()
    snapshot("badge_after_last_line")
    dialog.set_tweak_badge(None, None)
    instance.poll_updates()
    snapshot("two_lines")

    # A wider value than either end leaves less room, so the words move down.
    param.preview(5.0)
    instance.poll_updates()
    snapshot("wider_value")


def test_parameter_dialog_batches_detents(lcd):
    """A tick's worth of detents advances the value once, in a single render.

    On v2 the nav encoder is the only way into this dialog, so a per-detent
    render would put a fast spin over the 10ms tick budget.
    """
    instance, _ = lcd
    setup_main_ui(instance)
    mock_param = _real_param(name="Gain", instance_id="delay", value=0.5)
    dialog = instance.open_parameter_editor(
        EditContext(mock_param, instance.handler.parameter_ui_value_commit), show_source=False
    )

    renders = 0
    original = dialog._show_value

    def counting_show_value():
        nonlocal renders
        renders += 1
        original()

    dialog._show_value = counting_show_value
    _enc_step(instance, 3)

    # 0.5 sits on step 63 of the 128-step grid; 3 detents → step 66.
    assert dialog.parameter.value == pytest.approx(dialog.steps.values[66])
    assert renders == 1


def test_parameter_dialog_applies_encoder_multiplier(lcd):
    """The nav encoder's speed factor scales the step; menus ignore it."""
    instance, _ = lcd
    setup_main_ui(instance)
    mock_param = _real_param(name="Gain", instance_id="delay", value=0.0)
    dialog = instance.open_parameter_editor(
        EditContext(mock_param, instance.handler.parameter_ui_value_commit), show_source=False
    )

    # 2 detents at 3x = 6 grid steps from the bottom.
    _enc_step(instance, 2, multiplier=3.0)
    assert dialog.parameter.value == pytest.approx(dialog.steps.values[6])


def test_menu_ignores_encoder_multiplier(lcd):
    """Selection is discrete: a fast spin must not skip extra widgets."""
    instance, _ = lcd
    setup_main_ui(instance)
    panel = instance.pstack.current

    _enc_step(instance, 2, multiplier=4.0)
    accelerated = panel.sel_ref

    _enc_step(instance, -2, multiplier=4.0)
    _enc_step(instance, 2)

    assert panel.sel_ref is accelerated


def test_menu_batches_detents_into_one_selection_move(lcd):
    """A batch of detents lands on the same widget as the same number of singles."""
    instance, _ = lcd
    setup_main_ui(instance)
    panel = instance.pstack.current

    _enc_step(instance, 3)
    batched = panel.sel_ref

    _enc_step(instance, -3)
    for _ in range(3):
        _enc_step(instance, 1)

    assert panel.sel_ref is batched


def _mock_param(**overrides):
    return _real_param(**overrides)


def test_tweak_dialog_has_no_timeout_and_shows_close_button(lcd):
    """Tweak-encoder edits (display_parameter_value) must stay open with a Close button."""
    instance, _ = lcd
    setup_main_ui(instance)
    d = instance.open_parameter_editor(
        EditContext(_mock_param(), instance.handler.parameter_ui_value_commit), show_source=False
    )
    assert d.timeout is None
    assert any(getattr(w, "text", None) == "Close" for w in d.children)


def test_tweak_dialog_never_autocloses(lcd):
    instance, _ = lcd
    setup_main_ui(instance)
    d = instance.open_parameter_editor(
        EditContext(_mock_param(), instance.handler.parameter_ui_value_commit), show_source=False
    )
    d.parameter_value_change(1)  # simulate a tweak; reset_timeout() is a no-op when timeout is None
    assert d.expiry_time is None
    d.tick()
    assert d.parent is not None  # still open


def test_tweak_button_click_closes_parameter_dialog(lcd):
    """A tweak/volume encoder button press confirms & closes an open param dialog
    (the NAV button isn't the only way to dismiss it)."""
    from pistomp.controller import Controller
    from pistomp.input.event import SwitchEvent, SwitchEventKind

    instance, _ = lcd
    setup_main_ui(instance)
    d = instance.open_parameter_editor(
        EditContext(_mock_param(), instance.handler.parameter_value_commit), show_source=False
    )
    assert d.parent is not None  # open

    knob = Controller(midi_channel=0, midi_CC=None)
    knob.type = ControlType.KNOB
    knob.id = 1
    instance.handle(SwitchEvent(controller=knob, kind=SwitchEventKind.PRESS, timestamp=0.0))
    assert d.parent is None  # closed by the tweak-button click


def test_volume_dialog_autocloses_and_has_no_close_button(lcd):
    """The Volume/audio-card dialog must autoclose and never show a Close button."""
    instance, _ = lcd
    setup_main_ui(instance)
    d = instance.open_audio_parameter_dialog(EditContext(_mock_param(name="Volume"), lambda *_: None))
    assert d.timeout is not None
    assert not any(getattr(w, "text", None) == "Close" for w in d.children)


def test_volume_dialog_autocloses_after_timeout(lcd):
    instance, _ = lcd
    setup_main_ui(instance)
    d = instance.open_audio_parameter_dialog(EditContext(_mock_param(name="Volume"), lambda *_: None))
    d.expiry_time = 1  # force expiry without sleeping
    d.tick()
    assert d.parent is None  # popped


def test_volume_dialog_still_autocloses_after_being_updated_again(lcd):
    """Regression: turning the volume encoder again (update_value) must keep autoclose armed."""
    instance, _ = lcd
    setup_main_ui(instance)
    d = instance.open_audio_parameter_dialog(EditContext(_mock_param(name="Volume"), lambda *_: None))
    d.update_value(0.7)
    assert d.timeout is not None
    d.expiry_time = 1
    d.tick()
    assert d.parent is None


def test_plugin_longpress_opens_parameter_menu(lcd, snapshot):
    """Long-click on a selected plugin widget opens the parameter menu."""
    instance, _ = lcd
    setup_main_ui(instance)
    # Select the first plugin widget (distortion)
    instance.main_panel.sel_widget(instance.w_plugins[0])
    # Simulate the long-press event that travels through the panel stack
    instance.main_panel.input_event(InputEvent.LONG_CLICK)
    snapshot()


def _footswitch_row(plugin, symbol, control_id, shadow_state=ShadowState.ACTIVE):
    return BindingDecl(
        control=ControlRef(cls=ControlClass.FOOTSWITCH, id=control_id),
        event_kind=EventKind.PRESS,
        effects=(ParamEffect(plugin=plugin, symbol=symbol),),
        context=ContextRef(kind=ContextKind.PEDALBOARD),
        shadow_state=shadow_state,
    )


def test_footswitch_badge_letter_from_effective_table(lcd):
    """(A)-(D): footswitch_badge_letter reads the effective binding table and
    resolves the physical footswitch's slot letter, not the CC identity."""
    instance, _ = lcd
    setup_main_ui(instance)
    distortion = instance.current.pedalboard.plugins[0]
    gain_param = distortion.parameters[Symbol("gain")]

    fs = Footswitch(id=2, led_pin=None, pixel=None, midi_CC=10, midi_channel=0, refresh_callback=MagicMock())
    instance.handler.hardware.controllers = {"0:10": fs}
    instance.handler.effective_table = ContextStack(
        layers=[
            ContextLayer(
                ref=ContextRef(kind=ContextKind.PEDALBOARD),
                rows={
                    (ControlClass.FOOTSWITCH, EventKind.PRESS): [_footswitch_row(distortion, gain_param.symbol, "0:10")]
                },
            )
        ]
    )

    assert instance.footswitch_badge_letter(distortion, gain_param) == "C"


def test_footswitch_badge_letter_none_when_shadowed(lcd):
    """Badge honesty (requirement 5): a SHADOWED row must not surface a badge."""
    instance, _ = lcd
    setup_main_ui(instance)
    distortion = instance.current.pedalboard.plugins[0]
    gain_param = distortion.parameters[Symbol("gain")]

    fs = Footswitch(id=0, led_pin=None, pixel=None, midi_CC=10, midi_channel=0, refresh_callback=MagicMock())
    instance.handler.hardware.controllers = {"0:10": fs}
    row = _footswitch_row(distortion, "gain", "0:10", shadow_state=ShadowState.SHADOWED)
    instance.handler.effective_table = ContextStack(
        layers=[
            ContextLayer(
                ref=ContextRef(kind=ContextKind.PEDALBOARD), rows={(ControlClass.FOOTSWITCH, EventKind.PRESS): [row]}
            )
        ]
    )

    assert instance.footswitch_badge_letter(distortion, gain_param) is None


def _analog_row(plugin, symbol, control_id, shadow_state=ShadowState.ACTIVE):
    return BindingDecl(
        control=ControlRef(cls=ControlClass.ANALOG, id=control_id),
        event_kind=EventKind.ROTATE,
        effects=(ParamEffect(plugin=plugin, symbol=symbol),),
        context=ContextRef(kind=ContextKind.PEDALBOARD),
        shadow_state=shadow_state,
    )


def test_tweak_badge_number_from_effective_table(lcd):
    """1/2/3: tweak_badge_number reads the effective table's legacy
    ANALOG-class binding — the TTL/config-bound tweak encoder, independent of
    any open custom panel (TWEAK rows themselves are always panel-scoped)."""
    instance, _ = lcd
    setup_main_ui(instance)
    distortion = instance.current.pedalboard.plugins[0]
    gain_param = distortion.parameters[Symbol("gain")]

    enc = EncoderController(d_pin=None, clk_pin=None, type=None, id=2)
    instance.handler.hardware.controllers = {"encoder2": enc}
    instance.handler.effective_table = ContextStack(
        layers=[
            ContextLayer(
                ref=ContextRef(kind=ContextKind.PEDALBOARD),
                rows={
                    (ControlClass.ANALOG, EventKind.ROTATE): [_analog_row(distortion, gain_param.symbol, "encoder2")]
                },
            )
        ]
    )

    assert instance.tweak_badge_number(distortion, gain_param) == 2


def test_tweak_badge_number_none_when_shadowed(lcd):
    """Badge honesty: a SHADOWED analog row must not surface a tweak badge."""
    instance, _ = lcd
    setup_main_ui(instance)
    distortion = instance.current.pedalboard.plugins[0]
    gain_param = distortion.parameters[Symbol("gain")]

    enc = EncoderController(d_pin=None, clk_pin=None, type=None, id=2)
    instance.handler.hardware.controllers = {"encoder2": enc}
    row = _analog_row(distortion, gain_param.symbol, "encoder2", shadow_state=ShadowState.SHADOWED)
    instance.handler.effective_table = ContextStack(
        layers=[
            ContextLayer(
                ref=ContextRef(kind=ContextKind.PEDALBOARD), rows={(ControlClass.ANALOG, EventKind.ROTATE): [row]}
            )
        ]
    )

    assert instance.tweak_badge_number(distortion, gain_param) is None


def test_parameter_menu_shows_tweak_badge(lcd, snapshot):
    """The parameter window shows badge on list rows for tweak-bound params."""
    instance, _ = lcd
    setup_main_ui(instance)
    distortion = instance.current.pedalboard.plugins[0]
    gain_param = distortion.parameters[Symbol("gain")]

    enc = EncoderController(d_pin=None, clk_pin=None, type=None, id=3)
    instance.handler.hardware.controllers = {"encoder3": enc}
    instance.handler.effective_table = ContextStack(
        layers=[
            ContextLayer(
                ref=ContextRef(kind=ContextKind.PEDALBOARD),
                rows={
                    (ControlClass.ANALOG, EventKind.ROTATE): [_analog_row(distortion, gain_param.symbol, "encoder3")]
                },
            )
        ]
    )

    # Long-press opens ParameterWindow
    instance.main_panel.sel_widget(instance.w_plugins[0])
    instance.main_panel.input_event(InputEvent.LONG_CLICK)
    snapshot()


def test_parameter_dialog_shows_tweak_badge_snapshot(lcd, snapshot):
    """Parameterdialog badges itself ② when opened for a parameter that's
    TTL/config-bound to a physical tweak encoder."""
    instance, _ = lcd
    setup_main_ui(instance)
    distortion = instance.current.pedalboard.plugins[0]
    gain_param = distortion.parameters[Symbol("gain")]

    enc = EncoderController(d_pin=None, clk_pin=None, type=None, id=2)
    instance.handler.hardware.controllers = {"encoder2": enc}
    instance.handler.effective_table = ContextStack(
        layers=[
            ContextLayer(
                ref=ContextRef(kind=ContextKind.PEDALBOARD),
                rows={
                    (ControlClass.ANALOG, EventKind.ROTATE): [_analog_row(distortion, gain_param.symbol, "encoder2")]
                },
            )
        ]
    )

    instance.open_parameter_editor(
        EditContext(gain_param, instance.handler.parameter_ui_value_commit), show_source=False
    )
    snapshot()


def test_parameter_dialog_shows_tweak_badge_for_external_param(lcd):
    """External MIDI-CC controllers get a MidiCcEffect row in the pedalboard
    layer (controller_manager._bind_external_controllers). The badge comes
    from that row via the effective table, not a direct controller lookup."""
    instance, _ = lcd
    setup_main_ui(instance)

    ext_info: PortInfo = {
        "shortName": "external_71",
        "symbol": Symbol("external_71"),
        "ranges": {"minimum": 0, "maximum": 127},
    }
    ext_param = Parameter(ext_info, 0, "0:71", EXTERNAL_INSTANCE_ID)

    enc = EncoderController(d_pin=None, clk_pin=None, type=ControlType.KNOB, id=2, midi_channel=0, midi_CC=71)
    enc.bind_to_parameter(ext_param)
    instance.handler.hardware.controllers = {"0:71": enc}
    instance.handler.effective_table = ContextStack(
        layers=[
            ContextLayer(
                ref=ContextRef(kind=ContextKind.PEDALBOARD),
                rows={
                    (ControlClass.ANALOG, EventKind.ROTATE): [
                        BindingDecl(
                            control=ControlRef(cls=ControlClass.ANALOG, id="0:71"),
                            event_kind=EventKind.ROTATE,
                            effects=(MidiCcEffect(cc_ref="0:71"),),
                            context=ContextRef(kind=ContextKind.PEDALBOARD),
                        )
                    ]
                },
            )
        ]
    )

    d = instance.open_parameter_editor(
        EditContext(ext_param, instance.handler.parameter_ui_value_commit), show_source=False
    )
    assert d.header._badge is not None


def test_parameter_menu_shows_footswitch_badge(lcd, snapshot):
    """The parameter window shows badge on list rows for footswitch-bound params."""
    instance, _ = lcd
    setup_main_ui(instance)
    distortion = instance.current.pedalboard.plugins[0]
    gain_param = distortion.parameters[Symbol("gain")]

    fs = Footswitch(id=0, led_pin=None, pixel=None, midi_CC=10, midi_channel=0, refresh_callback=MagicMock())
    instance.handler.hardware.controllers = {"0:10": fs}
    instance.handler.effective_table = ContextStack(
        layers=[
            ContextLayer(
                ref=ContextRef(kind=ContextKind.PEDALBOARD),
                rows={
                    (ControlClass.FOOTSWITCH, EventKind.PRESS): [_footswitch_row(distortion, gain_param.symbol, "0:10")]
                },
            )
        ]
    )

    # Long-press opens ParameterWindow
    instance.main_panel.sel_widget(instance.w_plugins[0])
    instance.main_panel.input_event(InputEvent.LONG_CLICK)
    snapshot()


@pytest.mark.parametrize(
    "status,expected",
    [
        ({"wifi_connected": False, "hotspot_active": True}, "wifi_orange.png"),
        ({"wifi_connected": True, "hotspot_active": False}, "wifi_silver.png"),
        ({"wifi_connected": False, "hotspot_active": False}, "wifi_gray.png"),
    ],
)
def test_update_wifi_idle_icon_selection(lcd, mock_handler, status, expected):
    """When no ops pending, icon resolves to hotspot/connected/disconnected."""
    instance, _ = lcd
    mock_handler.wifi_manager.queue.pending_op_count.return_value = 0
    instance.draw_tools()  # creates w_wifi
    with patch.object(instance.w_wifi, "replace_img") as mock_replace:
        instance.update_wifi(status)
    mock_replace.assert_called_once()
    assert mock_replace.call_args[0][0].endswith(expected)


@pytest.mark.parametrize(
    "status",
    [
        {"wifi_connected": True, "hotspot_active": False},
        {"wifi_connected": False, "hotspot_active": True},
        {"wifi_connected": False, "hotspot_active": False},
    ],
)
def test_update_wifi_pending_shows_frame(lcd, mock_handler, status):
    """When ops are pending, the widget shows a preloaded animation frame."""
    instance, _ = lcd
    mock_handler.wifi_manager.queue.pending_op_count.return_value = 1
    instance.draw_tools()
    with patch.object(instance.w_wifi, "replace_img") as mock_replace:
        instance.update_wifi(status)
    mock_replace.assert_called_once()
    # Argument must be one of the preloaded PIL.Image frames, not a path.
    assert mock_replace.call_args[0][0] in instance._wifi_frames


def test_wifi_frames_are_preloaded(lcd):
    """Frames are decoded once at draw_tools time, not opened on every update."""
    import pygame

    instance, _ = lcd
    instance.draw_tools()
    assert len(instance._wifi_frames) == 3
    for f in instance._wifi_frames:
        assert isinstance(f, pygame.Surface)
        assert f.get_width() > 0 and f.get_height() > 0


def test_update_wifi_noop_when_path_unchanged(lcd, mock_handler):
    """Repeated update_wifi calls with same status don't re-blit the icon."""
    instance, _ = lcd
    mock_handler.wifi_manager.queue.pending_op_count.return_value = 0
    instance.draw_tools()
    status = {"wifi_connected": True, "hotspot_active": False}
    instance.update_wifi(status)  # first call sets path
    with patch.object(instance.w_wifi, "refresh") as mock_refresh:
        instance.update_wifi(status)
        instance.update_wifi(status)
    mock_refresh.assert_not_called()


def test_tap_tempo_snapshot(lcd, snapshot):
    instance, _ = lcd
    tt = TapTempo()
    tt.enable(True)
    tt.set_bpm(120.0)
    mock_fs = _make_footswitch(2, toggled=True, taptempo=tt)
    mock_current = Current(
        pedalboard=_make_pedalboard("BPM Test", [], []),
        presets={0: "Clean"},
        preset_index=0,
        analog_controllers={},
    )
    instance.link_data(pedalboards=[], current=mock_current, footswitches=[mock_fs])
    instance.draw_main_panel()
    instance.update_footswitch(mock_fs)
    snapshot()


def test_tap_tempo_disable_clears_label(lcd, snapshot):
    instance, _ = lcd
    tt = TapTempo()
    tt.enable(True)
    tt.set_bpm(120.0)
    mock_fs = _make_footswitch(2, toggled=True, taptempo=tt)
    mock_current = Current(
        pedalboard=_make_pedalboard("BPM Test", [], []),
        presets={0: "Clean"},
        preset_index=0,
        analog_controllers={},
    )
    instance.link_data(pedalboards=[], current=mock_current, footswitches=[mock_fs])
    instance.draw_main_panel()
    instance.update_footswitch(mock_fs)
    snapshot("tap_tempo_enabled")

    tt.enable(False)
    mock_fs.toggled = False
    instance.update_footswitch(mock_fs)
    snapshot("tap_tempo_disabled")


def test_update_footswitch_clears_label_when_empty(lcd):
    instance, _ = lcd
    mock_fs = _make_footswitch(2, toggled=True, display_label="120")
    mock_current = Current(
        pedalboard=_make_pedalboard("BPM Test", [], []),
        presets={0: "Clean"},
        preset_index=0,
        analog_controllers={},
    )
    instance.link_data(pedalboards=[], current=mock_current, footswitches=[mock_fs])
    instance.draw_main_panel()
    instance.update_footswitch(mock_fs)

    wfs = instance.w_footswitches[0]
    assert wfs.label == "120"

    mock_fs.display_label = ""
    mock_fs.toggled = False
    instance.update_footswitch(mock_fs)

    assert wfs.label == "", f"Expected empty label after tap tempo disabled, got: {wfs.label!r}"


def _setup_pedalboard(instance, pb):
    mock_current = Current(
        pedalboard=pb,
        presets={0: "Clean"},
        preset_index=0,
        analog_controllers={},
    )
    mock_footswitches = [_make_footswitch(i) for i in range(4)]
    instance.link_data(pedalboards=[pb], current=mock_current, footswitches=mock_footswitches)
    instance.draw_main_panel()


@pytest.mark.parametrize("topology", ["blank", "linear", "parallel", "tall_parallel", "stereo_chain", "split_merge"])
def test_routing_snapshot(lcd, snapshot, topology):
    instance, _ = lcd
    _setup_pedalboard(instance, pedalboard_fixtures.REGISTRY[topology]())
    snapshot(topology)


def test_tall_parallel_scrolled_to_last(lcd, snapshot):
    """Selecting the last plugin in col 0 must scroll it clear of the footswitch bar."""
    instance, _ = lcd
    pb = pedalboard_fixtures.tall_parallel()
    _setup_pedalboard(instance, pb)
    snapshot("initial")
    tiles = instance.grid_panel.tile_order
    col0_x = tiles[0].box.x0
    col0_count = sum(1 for t in tiles if t.box.x0 == col0_x)
    for _ in range(col0_count - 1 + 3):
        instance.main_panel.sel_next()
    snapshot("scrolled_to_last")


@pytest.fixture
def long_title_lcd(lcd, fake_clock):
    instance, fake = lcd
    pb = _make_pedalboard("The Extremely Long Pedalboard Name That Will Not Fit", [], [])
    _setup_pedalboard(instance, pb)
    instance.main_panel.sel_widget(instance.w_wrench)
    for _ in range(20):
        fake_clock.advance(0.08)
        instance._poll_updates()
    fake.frames.clear()
    return instance, fake


def test_long_title_stays_still_until_selected(long_title_lcd, fake_clock):
    instance, fake = long_title_lcd
    title = instance.w_pedalboard
    assert title is not None and title._should_scroll()

    for _ in range(100):
        fake_clock.advance(0.08)
        instance._poll_updates()
    assert fake.frames == []
    assert title.scroll_offset == 0


def test_long_title_scrolls_only_while_selected(long_title_lcd, fake_clock):
    instance, fake = long_title_lcd
    title = instance.w_pedalboard
    assert title is not None

    def settle():
        for _ in range(20):
            fake_clock.advance(0.08)
            instance._poll_updates()
        fake.frames.clear()

    for _ in range(25):
        fake_clock.advance(0.08)
        instance._poll_updates()
    assert title.scroll_offset == 0
    assert fake.frames == []

    instance.main_panel.input_step(1, 1, 1.0)
    assert instance.main_panel.sel_ref is title
    assert title.selected
    settle()

    for _ in range(35):
        fake_clock.advance(0.08)
        instance._poll_updates()
    assert title.scroll_offset > 0
    assert len(fake.frames) > 0

    instance.main_panel.input_step(1, 1, 1.0)
    assert not title.selected
    assert title.scroll_offset == 0
    settle()
    for _ in range(50):
        fake_clock.advance(0.08)
        instance._poll_updates()
    assert fake.frames == []
    assert title.scroll_offset == 0
    fake.frames.clear()


def test_title_does_not_tick_off_main_panel(long_title_lcd, fake_clock):
    instance, fake = long_title_lcd
    title = instance.w_pedalboard
    assert title is not None
    instance.main_panel.sel_widget(title)
    for _ in range(35):
        fake_clock.advance(0.08)
        instance._poll_updates()
    assert title.scroll_offset > 0
    fake.frames.clear()

    instance.pstack.current = None
    offset = title.scroll_offset
    for _ in range(50):
        fake_clock.advance(0.08)
        instance._poll_updates()
    assert title.scroll_offset == offset
    assert fake.frames == []


def test_at_most_one_title_scrolls(long_title_lcd, fake_clock):
    instance, _ = long_title_lcd
    instance.draw_preset("An Equally Long Snapshot Name That Overflows")
    pb_title = instance.w_pedalboard
    preset_title = instance.w_preset
    assert pb_title is not None and preset_title is not None
    assert pb_title._should_scroll() and preset_title._should_scroll()

    def moving():
        return [w for w in (pb_title, preset_title) if w.scroll_offset != 0]

    instance.main_panel.sel_widget(instance.w_wrench)
    for _ in range(100):
        fake_clock.advance(0.08)
        instance._poll_updates()
    assert moving() == []

    instance.main_panel.sel_widget(pb_title)
    for _ in range(120):
        fake_clock.advance(0.08)
        instance._poll_updates()
        assert len(moving()) <= 1
        assert preset_title.scroll_offset == 0
    assert pb_title.scroll_offset > 0

    instance.main_panel.sel_widget(preset_title)
    assert pb_title.scroll_offset == 0
    for _ in range(120):
        fake_clock.advance(0.08)
        instance._poll_updates()
        assert len(moving()) <= 1
        assert pb_title.scroll_offset == 0
    assert preset_title.scroll_offset > 0

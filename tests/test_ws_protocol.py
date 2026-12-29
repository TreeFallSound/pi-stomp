"""Unit tests for ws_protocol.parse_message."""

from modalapi.ws_protocol import (
    PatchSetMessage,
    AddHwPortMessage,
    AddPluginMessage,
    coalesce_param_sets,
    ConnectMessage,
    DisconnectMessage,
    LoadingEndMessage,
    LoadingStartMessage,
    MidiMapMessage,
    PedalSnapshotMessage,
    ParamSetMessage,
    PluginBypassMessage,
    RemoveHwPortMessage,
    RemovePluginMessage,
    SizeMessage,
    RecordingStateMessage,
    RecordingErrorMessage,
    TransportMessage,
    TrueBypassMessage,
    UnknownMessage,
    parse_message,
)
from common.parameter import Symbol


# ---------------------------------------------------------------------------
# loading_start
# ---------------------------------------------------------------------------


def test_loading_start_true():
    assert parse_message("loading_start 1") == LoadingStartMessage(is_default=True)


def test_loading_start_false():
    assert parse_message("loading_start 0") == LoadingStartMessage(is_default=False)


def test_loading_start_no_flag():
    assert parse_message("loading_start") == LoadingStartMessage(is_default=False)


# ---------------------------------------------------------------------------
# loading_end
# ---------------------------------------------------------------------------


def test_loading_end_with_id():
    assert parse_message("loading_end 3") == LoadingEndMessage(snapshot_id=3)


def test_loading_end_no_id():
    assert parse_message("loading_end") == LoadingEndMessage(snapshot_id=0)


def test_loading_end_negative_id():
    assert parse_message("loading_end -1") == LoadingEndMessage(snapshot_id=-1)


# ---------------------------------------------------------------------------
# pedal_snapshot
# ---------------------------------------------------------------------------


def test_pedal_snapshot_with_name():
    assert parse_message("pedal_snapshot 1 Lead") == PedalSnapshotMessage(snapshot_id=1, snapshot_name="Lead")


def test_pedal_snapshot_name_with_spaces():
    # split(" ", 2) means the name part is everything after the second token
    assert parse_message("pedal_snapshot 2 Clean Boost") == PedalSnapshotMessage(
        snapshot_id=2, snapshot_name="Clean Boost"
    )


def test_pedal_snapshot_no_name():
    assert parse_message("pedal_snapshot 0") == PedalSnapshotMessage(snapshot_id=0, snapshot_name="")


def test_pedal_snapshot_bare():
    assert parse_message("pedal_snapshot") == PedalSnapshotMessage(snapshot_id=0, snapshot_name="")


# ---------------------------------------------------------------------------
# size
# ---------------------------------------------------------------------------


def test_size_full():
    assert parse_message("size 1920 1080") == SizeMessage(width=1920, height=1080)


def test_size_width_only():
    assert parse_message("size 800") == SizeMessage(width=800, height=0)


def test_size_bare():
    assert parse_message("size") == SizeMessage(width=0, height=0)


# ---------------------------------------------------------------------------
# add_hw_port
# ---------------------------------------------------------------------------


def test_add_hw_port_full():
    msg = parse_message("add_hw_port /graph/capture_1 audio 0 Capture 1")
    assert msg == AddHwPortMessage(
        port_name="/graph/capture_1",
        port_type="audio",
        is_output=False,
        title="Capture",
        index=1,
    )


def test_add_hw_port_no_index():
    msg = parse_message("add_hw_port /graph/capture_1 audio 1 Playback")
    assert msg == AddHwPortMessage(
        port_name="/graph/capture_1",
        port_type="audio",
        is_output=True,
        title="Playback",
        index=0,
    )


def test_add_hw_port_type_and_direction_only():
    msg = parse_message("add_hw_port /graph/midi_in midi 0")
    assert msg == AddHwPortMessage(
        port_name="/graph/midi_in",
        port_type="midi",
        is_output=False,
        title="",
        index=0,
    )


def test_add_hw_port_name_only():
    msg = parse_message("add_hw_port /graph/capture_1")
    assert msg == AddHwPortMessage(
        port_name="/graph/capture_1",
        port_type="",
        is_output=False,
        title="",
        index=0,
    )


# ---------------------------------------------------------------------------
# remove_hw_port
# ---------------------------------------------------------------------------


def test_remove_hw_port():
    assert parse_message("remove_hw_port /graph/capture_1") == RemoveHwPortMessage(port_name="/graph/capture_1")


def test_remove_hw_port_bare():
    assert parse_message("remove_hw_port") == RemoveHwPortMessage(port_name="")


# ---------------------------------------------------------------------------
# truebypass
# ---------------------------------------------------------------------------


def test_truebypass_both():
    assert parse_message("truebypass 1 0") == TrueBypassMessage(left=1, right=0)


def test_truebypass_left_only():
    assert parse_message("truebypass 1") == TrueBypassMessage(left=1, right=0)


def test_truebypass_bare():
    assert parse_message("truebypass") == TrueBypassMessage(left=0, right=0)


# ---------------------------------------------------------------------------
# plugin bypass (param_set ... :bypass ...)
# ---------------------------------------------------------------------------


def test_plugin_bypass_on():
    msg = parse_message("param_set /graph/CollisionDrive :bypass 1.0")
    assert msg == PluginBypassMessage(instance="CollisionDrive", bypassed=True)


def test_plugin_bypass_off():
    msg = parse_message("param_set /graph/CollisionDrive :bypass 0.0")
    assert msg == PluginBypassMessage(instance="CollisionDrive", bypassed=False)


def test_plugin_bypass_nested_instance():
    msg = parse_message("param_set /graph/xfade :bypass 1.0")
    assert msg == PluginBypassMessage(instance="xfade", bypassed=True)


# ---------------------------------------------------------------------------
# midi_map (midi_map /graph/{instance} {symbol} {channel} {controller} {min} {max})
# ---------------------------------------------------------------------------


def test_midi_map_bypass():
    msg = parse_message("midi_map /graph/CollisionDrive :bypass 0 60 0.0 1.0")
    assert msg == MidiMapMessage(
        instance="CollisionDrive", symbol=Symbol(":bypass"), channel=0, controller=60, minimum=0.0, maximum=1.0
    )


def test_midi_map_control_port():
    msg = parse_message("midi_map /graph/HotBox gain 13 70 0.0 1.0")
    assert msg == MidiMapMessage(
        instance="HotBox", symbol=Symbol("gain"), channel=13, controller=70, minimum=0.0, maximum=1.0
    )


def test_midi_map_carries_custom_sub_range():
    msg = parse_message("midi_map /graph/HotBox gain 13 70 0.0 0.5")
    assert isinstance(msg, MidiMapMessage)
    assert (msg.minimum, msg.maximum) == (0.0, 0.5)
    assert msg.binding_range == (0.0, 0.5)


def test_midi_map_malformed_is_unknown():
    assert parse_message("midi_map /graph/HotBox gain notanint 70 0.0 1.0") == UnknownMessage(
        raw="midi_map /graph/HotBox gain notanint 70 0.0 1.0"
    )


# ---------------------------------------------------------------------------
# transport (transport {rolling} {beatsPerBar} {bpm} {syncMode})
# ---------------------------------------------------------------------------


def test_transport_rolling():
    assert parse_message("transport 1 4.0 120.0 none") == TransportMessage(rolling=True, bpm=120.0, sync_mode="none")


def test_transport_stopped():
    assert parse_message("transport 0 4.0 90.5 none") == TransportMessage(rolling=False, bpm=90.5, sync_mode="none")


def test_transport_link_sync_mode():
    assert parse_message("transport 1 4.0 110.0 link") == TransportMessage(rolling=True, bpm=110.0, sync_mode="link")


def test_transport_midi_clock_slave_sync_mode():
    assert parse_message("transport 0 4.0 88.0 midi_clock_slave") == TransportMessage(
        rolling=False, bpm=88.0, sync_mode="midi_clock_slave"
    )


def test_transport_legacy_omits_sync_mode():
    # Older mod-ui installs shipped no syncMode token — default to internal.
    assert parse_message("transport 1 4.0 120.0") == TransportMessage(rolling=True, bpm=120.0, sync_mode="none")


def test_transport_malformed_bpm_is_unknown():
    assert parse_message("transport 1 4.0 notanumber Internal") == UnknownMessage(
        raw="transport 1 4.0 notanumber Internal"
    )


def test_plugin_bypass_nonzero_is_true():
    msg = parse_message("param_set /graph/Reverb :bypass 0.5")
    assert msg == PluginBypassMessage(instance="Reverb", bypassed=True)


def test_param_set_generic_control_port():
    # Inbound (space) form for a non-bypass control port.
    msg = parse_message("param_set /graph/Delay gain 0.75")
    assert msg == ParamSetMessage(instance="Delay", symbol=Symbol("gain"), value=0.75)


def test_param_set_bypass_precedes_generic_arm():
    # The :bypass arm must match before the generic param_set arm.
    msg = parse_message("param_set /graph/Delay :bypass 1.0")
    assert msg == PluginBypassMessage(instance="Delay", bypassed=True)


def test_param_set_missing_value_is_unknown():
    msg = parse_message("param_set /graph/Delay gain")
    assert isinstance(msg, UnknownMessage)


# ---------------------------------------------------------------------------
# add (connect/load dump) — bypass rides in field 4, the only place it appears
# ---------------------------------------------------------------------------


def test_add_plugin_bypassed():
    # add {instance} {uri} {x} {y} {bypassed} {sversion} {buildEnv}
    msg = parse_message("add CollisionDrive http://moddevices.com/caps 419.0 198.0 1 2 1")
    assert msg == AddPluginMessage(
        instance="CollisionDrive", uri="http://moddevices.com/caps", x=419.0, y=198.0, bypassed=True
    )


def test_add_plugin_active():
    msg = parse_message("add fuzz http://uri 0.0 0.0 0 1 1")
    assert msg == AddPluginMessage(instance="fuzz", uri="http://uri", x=0.0, y=0.0, bypassed=False)


def test_add_plugin_strips_graph_prefix():
    msg = parse_message("add /graph/fuzz http://uri 0.0 0.0 1 1 1")
    assert msg == AddPluginMessage(instance="fuzz", uri="http://uri", x=0.0, y=0.0, bypassed=True)


def test_add_plugin_nonzero_bypass_is_true():
    msg = parse_message("add Reverb http://uri 0.0 0.0 2 1 1")
    assert msg == AddPluginMessage(instance="Reverb", uri="http://uri", x=0.0, y=0.0, bypassed=True)


def test_add_plugin_live_instance_number_with_empty_label():
    # Current mod-ui format: label is empty (double space) before perf fields and live id.
    msg = parse_message("add /graph/Comp http://uri 1.0 2.0 0 0_0_0 1  perfindex 1 7")
    assert msg == AddPluginMessage(
        instance="Comp", uri="http://uri", x=1.0, y=2.0, bypassed=False, instance_number=7
    )


def test_add_plugin_missing_bypass_field_is_unknown():
    # Fewer than 4 trailing fields → cannot locate bypass → unknown, not a crash.
    msg = parse_message("add fuzz http://uri 0.0")
    assert isinstance(msg, UnknownMessage)


def test_add_plugin_non_int_bypass_is_unknown():
    msg = parse_message("add fuzz http://uri 0.0 0.0 notanint 1 1")
    assert isinstance(msg, UnknownMessage)


# ---------------------------------------------------------------------------
# remove
# ---------------------------------------------------------------------------


def test_remove_plugin():
    msg = parse_message("remove /graph/CollisionDrive")
    assert msg == RemovePluginMessage(instance="CollisionDrive")


def test_remove_plugin_no_graph_prefix():
    msg = parse_message("remove MyPlugin")
    assert msg == RemovePluginMessage(instance="MyPlugin")


# ---------------------------------------------------------------------------
# connect / disconnect
# ---------------------------------------------------------------------------


def test_connect():
    msg = parse_message("connect /graph/PluginA/out_L /graph/PluginB/in_L")
    assert msg == ConnectMessage(port_from="/graph/PluginA/out_L", port_to="/graph/PluginB/in_L")


def test_connect_from_capture():
    msg = parse_message("connect /graph/capture_1 /graph/Fuzz/in")
    assert msg == ConnectMessage(port_from="/graph/capture_1", port_to="/graph/Fuzz/in")


def test_disconnect():
    msg = parse_message("disconnect /graph/PluginA/out_L /graph/PluginB/in_L")
    assert msg == DisconnectMessage(port_from="/graph/PluginA/out_L", port_to="/graph/PluginB/in_L")


# ---------------------------------------------------------------------------
# Unknown / malformed
# ---------------------------------------------------------------------------


def test_completely_unknown_message():
    msg = parse_message("some_future_message 1 2 3")
    assert isinstance(msg, UnknownMessage)
    assert msg.raw == "some_future_message 1 2 3"


def test_malformed_loading_end_non_int():
    msg = parse_message("loading_end notanint")
    assert isinstance(msg, UnknownMessage)


def test_malformed_pedal_snapshot_non_int():
    msg = parse_message("pedal_snapshot notanint Name")
    assert isinstance(msg, UnknownMessage)


def test_empty_string():
    msg = parse_message("")
    assert isinstance(msg, UnknownMessage)


# ---------------------------------------------------------------------------
# patch_set — writable plugin properties (frames captured off a live device)
# ---------------------------------------------------------------------------


def test_patch_set_string_value():
    msg = parse_message("patch_set /graph/notes 1 http://open-music-kontrollers.ch/lv2/notes#text s Abc123")
    assert msg == PatchSetMessage(
        instance="notes",
        param_uri="http://open-music-kontrollers.ch/lv2/notes#text",
        value_type="s",
        value="Abc123",
    )


def test_patch_set_path_value_keeps_spaces():
    msg = parse_message(
        "patch_set /graph/neural_amp_modeler_lv2_1 1 "
        "http://github.com/mikeoliphant/neural-amp-modeler-lv2#model p "
        "/home/pistomp/data/user-files/NAM Models/Clean (G1 L0 B1 T1).nam"
    )
    assert msg == PatchSetMessage(
        instance="neural_amp_modeler_lv2_1",
        param_uri="http://github.com/mikeoliphant/neural-amp-modeler-lv2#model",
        value_type="p",
        value="/home/pistomp/data/user-files/NAM Models/Clean (G1 L0 B1 T1).nam",
    )


def test_patch_set_empty_value():
    msg = parse_message("patch_set /graph/nam 1 http://uri#model p ")
    assert msg == PatchSetMessage(instance="nam", param_uri="http://uri#model", value_type="p", value="")


def test_patch_set_truncated_is_unknown():
    assert isinstance(parse_message("patch_set /graph/nam 1 http://uri#model"), UnknownMessage)


# ---------------------------------------------------------------------------
# coalesce_param_sets — collapse a drain's param_set flood to the last per key
# ---------------------------------------------------------------------------


def test_coalesce_keeps_last_param_set_per_instance_and_symbol():
    msgs = [
        parse_message("param_set /graph/amp gain 1.0"),
        parse_message("param_set /graph/amp gain 2.0"),
        parse_message("param_set /graph/amp tone 0.5"),
    ]
    out = coalesce_param_sets(msgs)
    assert out == [
        msgs[1],  # amp/gain's last occurrence, at its original position
        msgs[2],
    ]


def test_coalesce_preserves_order_of_other_messages():
    """Non-param_set messages keep their slots; a param_set keeps its own last
    position, so ordering against loading markers is unchanged."""
    msgs = [
        parse_message("loading_start 0"),
        parse_message("param_set /graph/amp gain 1.0"),
        parse_message("loading_end 0"),
        parse_message("param_set /graph/amp gain 3.0"),
        parse_message("pedal_snapshot 2 Lead"),
    ]
    out = coalesce_param_sets(msgs)
    assert out == [msgs[0], msgs[2], msgs[3], msgs[4]]


def test_coalesce_empty_and_single():
    assert coalesce_param_sets([]) == []
    one = [parse_message("param_set /graph/amp gain 7.0")]
    assert coalesce_param_sets(one) == one


def test_coalesce_never_touches_non_param_sets():
    """A drain with no ParamSetMessage — or one carrying other types — passes
    through unchanged; the bypass echo rides param_set on the wire but parses
    to PluginBypassMessage, which is not coalescable."""
    msgs = [
        parse_message("param_set /graph/amp :bypass 1.0"),
        parse_message("param_set /graph/amp :bypass 0.0"),
    ]
    assert coalesce_param_sets(msgs) == msgs


# ---------------------------------------------------------------------------
# recording state
# ---------------------------------------------------------------------------


def test_recording_start_and_stop():
    assert parse_message("recording start 2026-12-21_120000.wav") == RecordingStateMessage(
        recording=True, filename="2026-12-21_120000.wav"
    )
    assert parse_message("recording start 2026-12-21_120000.wav 12.5") == RecordingStateMessage(
        recording=True, filename="2026-12-21_120000.wav", elapsed=12.5
    )
    assert parse_message("recording stop 2026-12-21_120000.wav 12.5") == RecordingStateMessage(
        recording=False, filename="2026-12-21_120000.wav", duration=12.5
    )


def test_recording_error():
    assert parse_message("recording error not enough free disk space") == RecordingErrorMessage(
        reason="not enough free disk space"
    )
    assert parse_message("recording error") == RecordingErrorMessage()

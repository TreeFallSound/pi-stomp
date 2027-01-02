import json
import time
from pathlib import Path

import pytest

from common.contexts import ControlClass, ControlRef, EventKind
from pistomp.footswitch_chords import chord_key


@pytest.fixture
def ask(modhandler_system, tmp_path):
    handler, bridge = modhandler_system.handler, modhandler_system.ws_bridge
    bundle = tmp_path / "Rig.pedalboard"
    bundle.mkdir()
    handler.current.pedalboard.bundle = str(bundle)
    (Path(handler.data_dir) / "config").mkdir()

    def _ask(**request):
        bridge.sent.clear()
        bridge.inject(f"controls_request 7 {json.dumps({'bundle': str(bundle), **request})}")
        deadline = time.perf_counter() + 5
        while time.perf_counter() < deadline:
            handler.poll_ws_messages()
            replies = [m for m in bridge.sent if m.startswith("controls_reply 7 ")]
            if replies:
                return json.loads(replies[0].split(" ", 2)[2])
            time.sleep(0.005)
        raise AssertionError("no reply")

    return _ask


def _chord_actions(handler):
    row = handler.effective_table.resolve(
        ControlRef(cls=ControlClass.FOOTSWITCH, id=chord_key((0, 1))), EventKind.LONGPRESS
    )
    return [] if row is None else [e.name for e in row.effects]


@pytest.mark.parametrize("scope", ["device", "pedalboard"])
def test_a_saved_setting_works_at_once(modhandler_system, ask, scope):
    handler, bridge = modhandler_system.handler, modhandler_system.ws_bridge
    seen = ask(op="get", scope=scope)["revision"]
    reply = ask(op="save", scope=scope, control="A+B", gesture="hold", value="tuner", revision=seen)

    assert "error" not in reply and reply["revision"] != seen
    assert _chord_actions(handler) == ["toggle_tuner_enable"]
    changed = "device" if scope == "device" else handler.current.pedalboard.bundle
    assert bridge.sent[0] == f"controls_changed {changed}"


def test_the_loaded_board_is_known_by_another_path(modhandler_system, ask, tmp_path):
    handler = modhandler_system.handler
    (tmp_path / "link").symlink_to(tmp_path)
    alias = str(tmp_path / "link" / "Rig.pedalboard")
    ask(op="save", scope="pedalboard", bundle=alias, control="A+B", gesture="hold", value="tuner", revision="")
    assert _chord_actions(handler) == ["toggle_tuner_enable"]


def test_another_boards_setting_leaves_this_one_alone(modhandler_system, ask, tmp_path):
    handler = modhandler_system.handler
    other = tmp_path / "Other.pedalboard"
    other.mkdir()
    before = _chord_actions(handler)
    seen = ask(op="get", scope="pedalboard", bundle=str(other))["revision"]
    ask(op="save", scope="pedalboard", bundle=str(other), control="A+B", gesture="hold", value="tuner", revision=seen)
    assert (other / "pedalboard.yml").exists()
    assert _chord_actions(handler) == before


@pytest.mark.parametrize("request_", [{"op": "dance"}, {"op": "get", "scope": "pedalboard", "bundle": "/nowhere"}])
def test_a_bad_request_gets_an_error(ask, request_):
    assert ask(**request_)["error"]

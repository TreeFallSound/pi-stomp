from typing import cast
from unittest.mock import MagicMock

from tests.types import SystemFixture



def test_board_load_resumes_stored_snapshot(blend_system: SystemFixture):
    handler = blend_system.handler
    pb = handler.current.pedalboard
    settings = cast(MagicMock, handler.settings)
    settings.get_setting.return_value = {"bundle": pb.bundle, "snapshot": "Lead"}

    handler.set_current_pedalboard(pb)

    assert handler.current.preset_index == 1
    assert any("snapshot/load?id=1" in str(c) for c in blend_system.mock_get.call_args_list)
    settings.set_setting.assert_called_with("resume", None)

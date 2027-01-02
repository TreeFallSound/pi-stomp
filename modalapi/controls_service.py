# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of pi-stomp.
#
# pi-stomp is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# pi-stomp is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with pi-stomp.  If not, see <https://www.gnu.org/licenses/>.


from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any

import msgspec
from msgspec import Meta, Struct

from common.command_queue import Command, CommandQueue
from modalapi.ws_protocol import ControlsRequestMessage
from pistomp import config
from pistomp.config.describe_controls import Gesture, Model, count, describe
from pistomp.config.edit_controls import Action, EditError, revision, save_action
from pistomp.config.schema_controls import DEVICE_FILE, PEDALBOARD_FILE, Scope, check_action
from pistomp.config.schema_v1 import ConfigDocument


class Get(Struct, tag_field="op", tag="get"):
    scope: Scope
    bundle: str | None = None


class Save(Struct, tag_field="op", tag="save"):
    """A null value removes the setting."""

    scope: Scope
    control: str
    gesture: str
    revision: Annotated[str, Meta(description="From the model that the player was looking at")]
    value: Action | None = None
    bundle: str | None = None


class Summary(Struct, tag_field="op", tag="summary"):
    bundles: list[str]


Request = Get | Save | Summary


class Reply(Struct, omit_defaults=True):
    error: str | None = None
    stale: bool = False  # the file changed since; `model` is what it says now
    revision: str | None = None
    model: Model | None = None
    gear: list[str] | None = None
    text: str | None = None  # the file, as it is
    counts: dict[str, int] | None = None  # by bundle, and "device"


@dataclass(frozen=True)
class ControlsAnswer:
    request_id: str
    body: str
    changed: str | None = None  # "device" or a bundle


def _snapshot_names(bundle: str) -> list[str]:
    try:
        snapshots = json.loads((Path(bundle) / "snapshots.json").read_text())["snapshots"]
        return [s["name"] for s in snapshots]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError):
        logging.exception("controls: no snapshot names from %s", bundle)
        return []


def _gesture(model: Model, control: str, gesture: str) -> Gesture | None:
    """A chord that the model only offers to add has the same shape as the others."""
    for section in model.sections:
        for c in section.controls:
            if c.id == control:
                return next((g for g in c.gestures if g.id == gesture), None)
    return None


class _Answer(Command[ControlsAnswer]):
    def __init__(self, service: "ControlsService", request: ControlsRequestMessage) -> None:
        self._service = service
        self._request = request

    def key(self) -> str:
        return self._request.request_id

    def run(self, ctx: Any, /) -> ControlsAnswer:
        changed: str | None = None
        try:
            reply, changed = self._service.answer(msgspec.json.decode(self._request.body, type=Request))
        except (EditError, ValueError) as e:  # msgspec raises ValueError
            reply = Reply(error=str(e))
        except Exception:
            logging.exception("controls: request failed")
            reply = Reply(error="pi-Stomp could not do that. Its log says why")
        return ControlsAnswer(self._request.request_id, msgspec.json.encode(reply).decode(), changed)


class ControlsService:
    """Answers MOD-UI's Controls page. Files are read and written on a worker thread."""

    def __init__(self, directory: Path, gear: Callable[[], list[str]], default: Callable[[], ConfigDocument]) -> None:
        self._directory = directory
        self._gear = gear
        self._default = default
        self._queue = CommandQueue(self)

    def request_refresh(self) -> None:
        pass

    def submit(self, request: ControlsRequestMessage, on_answer: Callable[[ControlsAnswer], None]) -> None:
        self._queue.submit_scan(_Answer(self, request), on_answer)

    def poll(self) -> None:
        self._queue.poll()

    def shutdown(self) -> None:
        self._queue.shutdown()

    def answer(self, request: Request) -> tuple[Reply, str | None]:
        """The reply, and what it changed."""
        match request:
            case Summary(bundles=bundles):
                return self._summary(bundles), None
            case Get(scope=scope, bundle=bundle):
                return self._model(scope, self._board(scope, bundle)), None
            case Save():
                return self._save(request)

    @staticmethod
    def _board(scope: Scope, bundle: str | None) -> str | None:
        if scope == "device":
            return None
        if bundle is None or not Path(bundle).is_dir():
            raise ValueError("That pedalboard has no folder yet")
        return bundle

    def _path(self, bundle: str | None) -> Path:
        return self._directory / DEVICE_FILE if bundle is None else Path(bundle) / PEDALBOARD_FILE

    def _summary(self, bundles: list[str]) -> Reply:
        default = self._default()
        counts = {"device": count(config.layers(default, None, self._directory).device_controls)}
        for bundle in bundles:
            counts[bundle] = count(config.board_controls(bundle))
        return Reply(counts=counts)

    def _describe(self, scope: Scope, bundle: str | None) -> Model:
        names = _snapshot_names(bundle) if bundle is not None else []
        return describe(config.layers(self._default(), bundle, self._directory), scope, names)

    def _model(self, scope: Scope, bundle: str | None) -> Reply:
        path = self._path(bundle)
        # Before the model: a change in between makes the next save stale, not lost.
        seen = revision(path)
        return Reply(
            revision=seen,
            model=self._describe(scope, bundle),
            gear=self._gear(),
            text=path.read_text(errors="replace") if seen else "",
        )

    def _save(self, request: Save) -> tuple[Reply, str | None]:
        bundle = self._board(request.scope, request.bundle)
        path = self._path(bundle)
        if revision(path) != request.revision:
            reply = self._model(request.scope, bundle)
            reply.stale = True
            return reply, None

        model = self._describe(request.scope, bundle)
        gesture = _gesture(model, request.control, request.gesture)
        addable = any(request.control in s.addable for s in model.sections)
        if gesture is None and not addable:
            raise ValueError(f"This pedal has no {request.control} {request.gesture}")

        action = request.value
        if action is not None:
            check_action(request.control, request.gesture, action, request.scope)
            if gesture is not None:
                if gesture.choices == "turn_pot" and action == "volume":
                    raise ValueError(f"{request.control} cannot be the volume knob")
                if action == gesture.inherited.value:
                    action = None
        if action is not None or (gesture is not None and gesture.is_set):
            save_action(path, request.control, request.gesture, action)
            return self._model(request.scope, bundle), bundle or "device"
        return self._model(request.scope, bundle), None

"""Pure parts of user_files: plugin metadata, saved state, and mod-ui's listing."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from modalapi.user_files import FileProperty, UserFileLister, file_properties, read_saved_paths

PATH = "http://lv2plug.in/ns/ext/atom#Path"
URI = "urn:amp#model"


def _param(uri: str = URI, **overrides) -> dict:
    return {"uri": uri, "label": "Model", "writable": True, "type": PATH, "fileTypes": ["nammodel"], **overrides}


def test_every_writable_path_with_file_types_is_a_file_property() -> None:
    info = {
        "parameters": [
            _param(fileTypes=["nam", "nammodel"]),
            _param("urn:amp#ir", label="Cab", fileTypes=["cabsim"]),
            _param("urn:amp#out", writable=False),
            _param("urn:amp#text", type="http://lv2plug.in/ns/ext/atom#String"),
            _param("urn:amp#other", fileTypes=[]),
        ]
    }
    # Declared types pass through untouched, even ones mod-ui will ignore.
    assert file_properties(info) == (
        FileProperty(URI, "Model", ("nam", "nammodel")),
        FileProperty("urn:amp#ir", "Cab", ("cabsim",)),
    )
    assert file_properties(None) == ()
    assert file_properties({}) == ()


@pytest.mark.parametrize(("types", "expected"), [(("nammodel",), True), (("cabsim", "ir"), True), (("sf2",), False)])
def test_soundfonts_do_not_load_on_turn(types: tuple[str, ...], expected: bool) -> None:
    assert FileProperty(URI, "x", types).loads_on_turn is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("file:///m/Amp%20%231.nam", "/m/Amp #1.nam"),
        ("file:///m/a%3Fb.nam", "/m/a?b.nam"),
        ("file:///m/100%2520.nam", "/m/100%20.nam"),
    ],
)
def test_saved_file_uris_decode_exactly_once(tmp_path: Path, raw: str, expected: str) -> None:
    effect = tmp_path / "effect-3"
    effect.mkdir()
    (effect / "effect.ttl").write_text(f"<> state:state [ <{URI}> <{raw}> ] .")
    assert read_saved_paths({"parameters": [_param()]}, str(tmp_path), 3) == {URI: expected}


def test_saved_relative_path_resolves_to_the_users_file(tmp_path: Path) -> None:
    library = tmp_path / "My #1 (amp).nam"
    library.write_text("x")
    effect = tmp_path / "effect-3"
    effect.mkdir()
    (effect / library.name).symlink_to(library)
    (effect / "effect.ttl").write_text(f"<{URI}>\n\t<My%20%231%20(amp).nam>")
    assert read_saved_paths({"parameters": [_param()]}, str(tmp_path), 3) == {URI: str(library.resolve())}
    assert read_saved_paths({"parameters": [_param()]}, str(tmp_path), 4) == {}


def _entry(base: str, dirname: str, name: str) -> dict:
    return {
        "fullname": "/".join(p for p in (base, dirname, name) if p),
        "dirname": dirname,
        "basename": name,
        "basepath": base,
        "filetype": "x",
    }


def _fetch(response: MagicMock):
    results = []
    lister = UserFileLister("http://localhost:80/")
    with patch("pistomp.httpclient.get", return_value=response) as get:
        lister._run(("nam", "nammodel"), results.append)
    assert results == []  # only poll() may call back
    lister.poll()
    return get.call_args.args[0], results[0]


def test_listing_asks_mod_ui_by_type_and_groups_by_folder() -> None:
    files = [
        _entry("/u/Aida DSP Models", "", "z.json"),
        _entry("/u/NAM Models", "b", "two.nam"),
        _entry("/u/NAM Models", "b", "One.nam"),
        _entry("/u/NAM Models", "", "root.nam"),
    ]
    url, folders = _fetch(MagicMock(status_code=200, text=json.dumps({"ok": True, "files": files})))
    assert url == "http://localhost:80/files/list?types=nam%2Cnammodel"
    assert [(f.label, [u.name for u in f.files]) for f in folders] == [
        ("Aida DSP Models", ["z"]),
        ("NAM Models", ["root"]),
        ("b", ["One", "two"]),
    ]


@pytest.mark.parametrize("response", [MagicMock(status_code=500, text=""), MagicMock(status_code=200, text="nope")])
def test_failed_listing_is_distinct_from_an_empty_one(response: MagicMock) -> None:
    assert _fetch(response)[1] is None
    assert _fetch(MagicMock(status_code=200, text='{"files": []}'))[1] == ()

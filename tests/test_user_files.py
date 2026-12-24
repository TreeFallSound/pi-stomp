from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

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


def test_saved_paths_decode_once_and_resolve_to_the_users_file(tmp_path: Path) -> None:
    library = tmp_path / "My #1 (amp).nam"
    library.write_text("x")
    effect = tmp_path / "effect-3"
    effect.mkdir()
    (effect / library.name).symlink_to(library)
    (effect / "effect.ttl").write_text(f"<{URI}>\n\t<My%20%231%20(amp).nam> ; <urn:ir> <file:///m/a%3F%20100%2520.wav>")
    info = {"parameters": [_param(), _param("urn:ir"), _param("urn:unset")]}
    assert read_saved_paths(info, str(tmp_path), 3) == {URI: str(library.resolve()), "urn:ir": "/m/a? 100%20.wav"}
    assert read_saved_paths(info, str(tmp_path), 4) == {}


def _entry(base: str, dirname: str, name: str) -> dict:
    return {
        "fullname": "/".join(p for p in (base, dirname, name) if p),
        "dirname": dirname,
        "basename": name,
        "basepath": base,
        "filetype": "x",
    }


def test_listing_asks_mod_ui_by_type_and_groups_by_folder() -> None:
    files = [
        _entry("/u/Aida DSP Models", "", "z.json"),
        _entry("/u/NAM Models", "b", "two.nam"),
        _entry("/u/NAM Models", "b", "One.nam"),
        _entry("/u/NAM Models", "b", "Caf\udce9.nam"),  # Latin-1 on disk: can't be drawn or sent
        _entry("/u/NAM Models", "", "root.nam"),
        _entry("/u/NAM Models", "b 2", "x.nam"),
        _entry("/u/NAM Models", "b/deep/er", "y.nam"),
    ]
    response = MagicMock(status_code=200, text=json.dumps({"ok": True, "files": files}))
    results = []
    lister = UserFileLister("http://localhost:80/")
    with patch("pistomp.httpclient.get", return_value=response) as get:
        lister._run(("nam", "nammodel"), results.append)
    assert results == []  # only poll() may call back
    lister.poll()
    assert get.call_args.args[0] == "http://localhost:80/files/list?types=nam%2Cnammodel"
    assert [(f.label, [u.name for u in f.files]) for f in results[0]] == [
        ("Aida DSP Models", ["z"]),
        ("NAM Models", ["root"]),
        ("b", ["One", "two"]),
        ("b/deep", []),  # only leads to a subfolder
        ("b/deep/er", ["y"]),
        ("b 2", ["x"]),
    ]
    assert [f.parent for f in results[0]][1:4] == [None, "/u/NAM Models", "/u/NAM Models/b"]
